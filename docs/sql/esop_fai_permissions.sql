-- eSOP & First Article Inspection (FAI) six permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Matches backend/app/admin/model/menu.py and docs/sql/engineering_change_permissions.sql.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @esop_permission_ready = 0;
SET @esop_permission_definitions = '[
 {"id":1860000000000000361,"title":"eSOP与首件查看","name":"MesEsopView","perms":"mes:esop:view","sort":211},
 {"id":1860000000000000362,"title":"eSOP版本管理与发布","name":"MesEsopManage","perms":"mes:esop:manage","sort":212},
 {"id":1860000000000000363,"title":"eSOP操作员确认","name":"MesEsopConfirm","perms":"mes:esop:confirm","sort":213},
 {"id":1860000000000000364,"title":"首件检验提报","name":"MesEsopFaiSubmit","perms":"mes:esop:fai_submit","sort":214},
 {"id":1860000000000000365,"title":"首件检验审批与驳回","name":"MesEsopFaiApprove","perms":"mes:esop:fai_approve","sort":215},
 {"id":1860000000000000366,"title":"首件例外放行","name":"MesEsopFaiOverride","perms":"mes:esop:fai_override","sort":216}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted
FROM sys_menu
ORDER BY id
FOR UPDATE;

SET @esop_menu_is_innodb = (
    SELECT COUNT(*) = 1
    FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @esop_menu_auto_id = (
    SELECT COUNT(*) = 1
    FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @esop_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'MesProduction');
SET @esop_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'MesProduction' AND deleted = 0 AND type = 1 AND status = 1
      AND BINARY path = BINARY '/mes/production' AND BINARY component = BINARY '/plugins/production/views/index'
      AND BINARY perms = BINARY 'mes:production:view'
);
SET @esop_parent_id = (
    SELECT CASE WHEN @esop_parent_name_count = 1 AND @esop_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'MesProduction'
);
SET @esop_permission_ready = (
    @esop_menu_is_innodb = 1 AND @esop_parent_name_count = 1
    AND @esop_parent_valid_count = 1 AND @esop_parent_id IS NOT NULL
);
SELECT JSON_EXTRACT(IF(@esop_permission_ready = 1, '{"parent":"ready"}',
    'ESOP_MENU_PARENT_NOT_UNIQUE_OR_INVALID_OR_NOT_INNODB'), '$') AS parent_preflight;

SET @esop_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@esop_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE (
        SELECT COUNT(*) FROM sys_menu AS existing
        WHERE CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
              CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
           OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
              CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
           OR (@esop_menu_auto_id = 0 AND existing.id = desired.desired_id)
    ) > 1
    OR EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@esop_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @esop_parent_id
              AND existing.deleted = 0 AND existing.type = 2
              AND existing.path IS NULL AND existing.component IS NULL
          )
    )
);
SET @esop_permission_ready = (@esop_permission_ready = 1 AND @esop_permission_conflicts = 0);
SELECT JSON_EXTRACT(IF(@esop_permission_ready = 1, '{"permissions":"ready"}',
    'ESOP_MENU_PERMISSION_NAME_PARENT_TYPE_OR_ID_COLLISION'), '$') AS permission_preflight;

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@esop_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'eSOP & FAI PRD V1.0; assign roles explicitly',
       @esop_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@esop_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @esop_permission_ready = 1 AND existing.id IS NULL;
SET @esop_permissions_inserted = ROW_COUNT();

SET @esop_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@esop_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @esop_parent_id
      AND existing.deleted = 0 AND existing.type = 2
      AND existing.path IS NULL AND existing.component IS NULL
);
SET @esop_permission_ready = (@esop_permission_ready = 1 AND @esop_permissions_verified = 6);
SET @esop_permission_finish_sql = IF(@esop_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE esop_permission_finish FROM @esop_permission_finish_sql;
EXECUTE esop_permission_finish;
DEALLOCATE PREPARE esop_permission_finish;
SELECT IF(@esop_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @esop_permissions_inserted AS inserted_rows, @esop_permissions_verified AS verified_rows,
       'No roles assigned; configure six permissions explicitly' AS authorization_note;
