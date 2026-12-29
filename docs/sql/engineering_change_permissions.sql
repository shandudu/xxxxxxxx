-- ECO seven permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Matches backend/app/admin/model/menu.py and production/sql/mysql/init*.sql.
-- Run manually in the intended schema on one dedicated connection. This file
-- is NOT executed by migrations or business acceptance fixtures.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.
-- Existing titles/status/sort are preserved when identity/parent/type match.
-- A soft-deleted duplicate, reused permission/name, wrong parent/type/path, or
-- snowflake-ID collision fails preflight; it is never silently overwritten.
-- Case-insensitive collision searches explicitly normalize collation; exact
-- identity checks are binary, so a case-only permission drift is also rejected.
--
-- Do not use mysql --force. On any error issue ROLLBACK on this connection.
-- Each INSERT is gated even if a client continues after a preflight error.
-- The final prepared statement commits only when all seven entries verify;
-- otherwise it rolls back. No stored procedure is required.
-- SERIALIZABLE plus a brief sys_menu locking read prevents parallel menu
-- edits during preflight/insert despite sys_menu.name/perms not being unique.
-- It does not lock production/stock/finance tables.

SET @eco_permission_ready = 0;
SET @eco_permission_definitions = '[
 {"id":1860000000000000351,"title":"ECO查看","name":"MesEcoView","perms":"mes:eco:view","sort":201},
 {"id":1860000000000000352,"title":"ECO创建","name":"MesEcoCreate","perms":"mes:eco:create","sort":202},
 {"id":1860000000000000353,"title":"ECO提交与取消","name":"MesEcoSubmit","perms":"mes:eco:submit","sort":203},
 {"id":1860000000000000354,"title":"ECO审批与驳回","name":"MesEcoApprove","perms":"mes:eco:approve","sort":204},
 {"id":1860000000000000355,"title":"ECO生效","name":"MesEcoApply","perms":"mes:eco:apply","sort":205},
 {"id":1860000000000000356,"title":"ECO产品管控","name":"MesEcoPolicy","perms":"mes:eco:policy","sort":206},
 {"id":1860000000000000357,"title":"ECO在制影响确认","name":"MesEcoImpact","perms":"mes:eco:impact","sort":207}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

-- Step 1: current read locks the menu rows and insertion gaps, including the
-- empty-table case. Result is deliberately visible for administrator review.
SELECT id, name, parent_id, perms, type, status, deleted
FROM sys_menu
ORDER BY id
FOR UPDATE;

SET @eco_menu_is_innodb = (
    SELECT COUNT(*) = 1
    FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @eco_menu_auto_id = (
    SELECT COUNT(*) = 1
    FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

-- Step 2: parent NAME must exist exactly once, even counting deleted rows.
-- Do not choose MIN(id)/LIMIT 1 to conceal duplicates or bind to another menu.
SET @eco_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'MesProduction');
SET @eco_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'MesProduction' AND deleted = 0 AND type = 1 AND status = 1
      AND BINARY path = BINARY '/mes/production' AND BINARY component = BINARY '/plugins/production/views/index'
      AND BINARY perms = BINARY 'mes:production:view'
);
SET @eco_parent_id = (
    SELECT CASE WHEN @eco_parent_name_count = 1 AND @eco_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'MesProduction'
);
SET @eco_permission_ready = (
    @eco_menu_is_innodb = 1 AND @eco_parent_name_count = 1
    AND @eco_parent_valid_count = 1 AND @eco_parent_id IS NOT NULL
);
SELECT @eco_parent_name_count AS parent_name_matches,
       @eco_parent_valid_count AS valid_parent_matches, @eco_parent_id AS production_menu_id;
-- Invalid JSON intentionally raises a named preflight error without any write.
SELECT JSON_EXTRACT(IF(@eco_permission_ready = 1, '{"parent":"ready"}',
    'ECO_MENU_PARENT_NOT_UNIQUE_OR_INVALID_OR_NOT_INNODB'), '$') AS parent_preflight;

-- Step 3: any name OR permission collision must identify exactly one correct
-- live button under the exact parent. In snowflake mode also check reserved ID.
SET @eco_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@eco_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE (
        SELECT COUNT(*) FROM sys_menu AS existing
        WHERE CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
              CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
           OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
              CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
           OR (@eco_menu_auto_id = 0 AND existing.id = desired.desired_id)
    ) > 1
    OR EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@eco_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @eco_parent_id
              AND existing.deleted = 0 AND existing.type = 2
              AND existing.path IS NULL AND existing.component IS NULL
          )
    )
);
SET @eco_permission_ready = (@eco_permission_ready = 1 AND @eco_permission_conflicts = 0);
SELECT @eco_permission_conflicts AS conflicting_permission_definitions;
SELECT JSON_EXTRACT(IF(@eco_permission_ready = 1, '{"permissions":"ready"}',
    'ECO_MENU_PERMISSION_NAME_PARENT_TYPE_OR_ID_COLLISION'), '$') AS permission_preflight;

-- Step 4: one atomic insert of only missing rows. NULL selects AUTO_INCREMENT;
-- reserved explicit IDs are used only in snowflake mode and checked above.
INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@eco_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'ECO PRD V1.0; assign roles explicitly',
       @eco_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@eco_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @eco_permission_ready = 1 AND existing.id IS NULL;
SET @eco_permissions_inserted = ROW_COUNT();

-- Step 5: verify all seven, then commit or safely roll back. Re-running an
-- unchanged installation inserts zero rows and preserves all existing settings.
SET @eco_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@eco_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @eco_parent_id
      AND existing.deleted = 0 AND existing.type = 2
      AND existing.path IS NULL AND existing.component IS NULL
);
SET @eco_permission_ready = (@eco_permission_ready = 1 AND @eco_permissions_verified = 7);
SET @eco_permission_finish_sql = IF(@eco_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE eco_permission_finish FROM @eco_permission_finish_sql;
EXECUTE eco_permission_finish;
DEALLOCATE PREPARE eco_permission_finish;
SELECT IF(@eco_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @eco_permissions_inserted AS inserted_rows, @eco_permissions_verified AS verified_rows,
       'No roles assigned; configure seven permissions explicitly' AS authorization_note;
