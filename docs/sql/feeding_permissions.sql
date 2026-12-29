-- Shopfloor material feeding six permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Matches backend/app/admin/model/menu.py and docs/sql/esop_fai_permissions.sql.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @feed_permission_ready = 0;
SET @feed_permission_definitions = '[
 {"id":1860000000000000431,"title":"机台上料看板与流水查看","name":"MesFeedingView","perms":"mes:feeding:view","sort":221},
 {"id":1860000000000000432,"title":"工位料槽配置维护","name":"MesFeedingSlot","perms":"mes:feeding:slot","sort":222},
 {"id":1860000000000000433,"title":"扫码上料与换卷接续","name":"MesFeedingLoad","perms":"mes:feeding:load","sort":223},
 {"id":1860000000000000434,"title":"尾料卸料与跨工单转挂","name":"MesFeedingUnload","perms":"mes:feeding:unload","sort":224},
 {"id":1860000000000000435,"title":"损耗与余量人工修正","name":"MesFeedingAdjust","perms":"mes:feeding:adjust","sort":225},
 {"id":1860000000000000436,"title":"特批覆盖低料或欠料告警","name":"MesFeedingOverride","perms":"mes:feeding:override","sort":226}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted
FROM sys_menu
ORDER BY id
FOR UPDATE;

SET @feed_menu_is_innodb = (
    SELECT COUNT(*) = 1
    FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @feed_menu_auto_id = (
    SELECT COUNT(*) = 1
    FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @feed_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'MesProduction');
SET @feed_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'MesProduction' AND deleted = 0 AND type = 1 AND status = 1
      AND BINARY path = BINARY '/mes/production' AND BINARY component = BINARY '/plugins/production/views/index'
      AND BINARY perms = BINARY 'mes:production:view'
);
SET @feed_parent_id = (
    SELECT CASE WHEN @feed_parent_name_count = 1 AND @feed_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'MesProduction'
);
SET @feed_permission_ready = (
    @feed_menu_is_innodb = 1 AND @feed_parent_name_count = 1
    AND @feed_parent_valid_count = 1 AND @feed_parent_id IS NOT NULL
);

SET @feed_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@feed_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@feed_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @feed_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @feed_permission_ready = (@feed_permission_ready = 1 AND @feed_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@feed_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'Shopfloor Material Feeding PRD V1.0; assign roles explicitly',
       @feed_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@feed_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @feed_permission_ready = 1 AND existing.id IS NULL;
SET @feed_permissions_inserted = ROW_COUNT();

SET @feed_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@feed_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @feed_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @feed_permission_ready = (@feed_permission_ready = 1 AND @feed_permissions_verified = 6);
SET @feed_permission_finish_sql = IF(@feed_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE feed_permission_finish FROM @feed_permission_finish_sql;
EXECUTE feed_permission_finish;
DEALLOCATE PREPARE feed_permission_finish;
SELECT IF(@feed_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @feed_permissions_inserted AS inserted_rows, @feed_permissions_verified AS verified_rows;
