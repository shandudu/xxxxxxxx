-- Substitute material six permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @submat_permission_ready = 0;
SET @submat_permission_definitions = '[
 {"id":1860000000000000391,"title":"替代料查看","name":"MesSubstituteView","perms":"mes:substitute:view","sort":241},
 {"id":1860000000000000392,"title":"替代关系维护","name":"MesSubstituteCreate","perms":"mes:substitute:create","sort":242},
 {"id":1860000000000000393,"title":"替代关系审批","name":"MesSubstituteApprove","perms":"mes:substitute:approve","sort":243},
 {"id":1860000000000000394,"title":"MRP缺料替代测算","name":"MesSubstituteMrp","perms":"mes:substitute:mrp","sort":244},
 {"id":1860000000000000395,"title":"工单替代方案冻结","name":"MesSubstituteFreeze","perms":"mes:substitute:freeze","sort":245},
 {"id":1860000000000000396,"title":"替代投料追溯","name":"MesSubstituteTrace","perms":"mes:substitute:trace","sort":246}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted FROM sys_menu ORDER BY id FOR UPDATE;

SET @submat_menu_is_innodb = (
    SELECT COUNT(*) = 1 FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @submat_menu_auto_id = (
    SELECT COUNT(*) = 1 FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @submat_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'MesBom');
SET @submat_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'MesBom' AND deleted = 0 AND type = 1 AND status = 1
);
SET @submat_parent_id = (
    SELECT CASE WHEN @submat_parent_name_count = 1 AND @submat_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'MesBom'
);
SET @submat_permission_ready = (
    @submat_menu_is_innodb = 1 AND @submat_parent_name_count = 1
    AND @submat_parent_valid_count = 1 AND @submat_parent_id IS NOT NULL
);

SET @submat_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@submat_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@submat_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @submat_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @submat_permission_ready = (@submat_permission_ready = 1 AND @submat_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@submat_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'Substitute Material PRD V1.0; assign roles explicitly',
       @submat_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@submat_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @submat_permission_ready = 1 AND existing.id IS NULL;
SET @submat_permissions_inserted = ROW_COUNT();

SET @submat_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@submat_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @submat_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @submat_permission_ready = (@submat_permission_ready = 1 AND @submat_permissions_verified = 6);
SET @submat_permission_finish_sql = IF(@submat_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE submat_permission_finish FROM @submat_permission_finish_sql;
EXECUTE submat_permission_finish;
DEALLOCATE PREPARE submat_permission_finish;
SELECT IF(@submat_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @submat_permissions_inserted AS inserted_rows, @submat_permissions_verified AS verified_rows;
