-- IPQC & SPC five permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @spc_permission_ready = 0;
SET @spc_permission_definitions = '[
 {"id":1860000000000000401,"title":"SPC与巡检查看","name":"MesSpcView","perms":"mes:spc:view","sort":251},
 {"id":1860000000000000402,"title":"巡检控制计划维护","name":"MesSpcPlan","perms":"mes:spc:plan","sort":252},
 {"id":1860000000000000403,"title":"过程子组采样录入","name":"MesSpcSample","perms":"mes:spc:sample","sort":253},
 {"id":1860000000000000404,"title":"控制限与能力测算","name":"MesSpcCalculate","perms":"mes:spc:calculate","sort":254},
 {"id":1860000000000000405,"title":"SPC异常处置","name":"MesSpcAlert","perms":"mes:spc:alert","sort":255}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted FROM sys_menu ORDER BY id FOR UPDATE;

SET @spc_menu_is_innodb = (
    SELECT COUNT(*) = 1 FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @spc_menu_auto_id = (
    SELECT COUNT(*) = 1 FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @spc_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'MesQuality');
SET @spc_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'MesQuality' AND deleted = 0 AND type = 1 AND status = 1
);
SET @spc_parent_id = (
    SELECT CASE WHEN @spc_parent_name_count = 1 AND @spc_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'MesQuality'
);
SET @spc_permission_ready = (
    @spc_menu_is_innodb = 1 AND @spc_parent_name_count = 1
    AND @spc_parent_valid_count = 1 AND @spc_parent_id IS NOT NULL
);

SET @spc_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@spc_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@spc_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @spc_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @spc_permission_ready = (@spc_permission_ready = 1 AND @spc_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@spc_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'IPQC SPC PRD V1.0; assign roles explicitly',
       @spc_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@spc_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @spc_permission_ready = 1 AND existing.id IS NULL;
SET @spc_permissions_inserted = ROW_COUNT();

SET @spc_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@spc_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @spc_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @spc_permission_ready = (@spc_permission_ready = 1 AND @spc_permissions_verified = 5);
SET @spc_permission_finish_sql = IF(@spc_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE spc_permission_finish FROM @spc_permission_finish_sql;
EXECUTE spc_permission_finish;
DEALLOCATE PREPARE spc_permission_finish;
SELECT IF(@spc_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @spc_permissions_inserted AS inserted_rows, @spc_permissions_verified AS verified_rows;
