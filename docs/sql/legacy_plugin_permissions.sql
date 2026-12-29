-- Legacy plugin nine permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Covers packaging (5), workforce (2), and inventory policy/replenishment (2) routes
-- missing from plugin init.sql bootstrap scripts.
-- Run manually in the intended schema on one dedicated connection.

SET @leg_permission_ready = 0;
SET @leg_permission_definitions = '[
 {"id":1860000000000000441,"parent_name":"MesProduction","title":"包装管理查看","name":"MesPackagingView","perms":"mes:packaging:view","sort":201},
 {"id":1860000000000000442,"parent_name":"MesProduction","title":"包装规格与任务管理","name":"MesPackagingManage","perms":"mes:packaging:manage","sort":202},
 {"id":1860000000000000443,"parent_name":"MesProduction","title":"包装扫码称重封箱","name":"MesPackagingExecute","perms":"mes:packaging:execute","sort":203},
 {"id":1860000000000000444,"parent_name":"MesProduction","title":"包装质量检验","name":"MesPackagingInspect","perms":"mes:packaging:inspect","sort":204},
 {"id":1860000000000000445,"parent_name":"MesProduction","title":"包装放行入库","name":"MesPackagingRelease","perms":"mes:packaging:release","sort":205},
 {"id":1860000000000000446,"parent_name":"MesScheduling","title":"人员资质与排班查看","name":"MesWorkforceView","perms":"mes:workforce:view","sort":201},
 {"id":1860000000000000447,"parent_name":"MesScheduling","title":"人员资质与排班维护","name":"MesWorkforceManage","perms":"mes:workforce:manage","sort":202},
 {"id":1860000000000000448,"parent_name":"MesInventory","title":"安全库存策略维护","name":"MesInventoryPolicy","perms":"mes:inventory:policy","sort":201},
 {"id":1860000000000000449,"parent_name":"MesInventory","title":"补货建议计算与下达","name":"MesInventoryReplenishment","perms":"mes:inventory:replenishment","sort":202}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted
FROM sys_menu
ORDER BY id
FOR UPDATE;

SET @leg_menu_is_innodb = (
    SELECT COUNT(*) = 1
    FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @leg_menu_auto_id = (
    SELECT COUNT(*) = 1
    FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);
SET @leg_parents_ok = (
    SELECT COUNT(*) = 3
    FROM sys_menu
    WHERE BINARY name IN ('MesProduction', 'MesScheduling', 'MesInventory')
      AND deleted = 0 AND type = 1 AND status = 1
);
SET @leg_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@leg_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id',
        parent_name VARCHAR(64) PATH '$.parent_name',
        desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS parent ON BINARY parent.name = BINARY desired.parent_name AND parent.deleted = 0 AND parent.type = 1
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@leg_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> parent.id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @leg_permission_ready = (@leg_menu_is_innodb = 1 AND @leg_parents_ok = 1 AND @leg_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@leg_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'Legacy plugin RBAC backfill; assign roles explicitly',
       parent.id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@leg_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id',
    parent_name VARCHAR(64) PATH '$.parent_name',
    desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name',
    desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
JOIN sys_menu AS parent ON BINARY parent.name = BINARY desired.parent_name AND parent.deleted = 0 AND parent.type = 1
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @leg_permission_ready = 1 AND existing.id IS NULL;
SET @leg_permissions_inserted = ROW_COUNT();

SET @leg_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@leg_permission_definitions, '$[*]' COLUMNS (
        parent_name VARCHAR(64) PATH '$.parent_name',
        desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS parent ON BINARY parent.name = BINARY desired.parent_name AND parent.deleted = 0 AND parent.type = 1
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = parent.id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @leg_permission_ready = (@leg_permission_ready = 1 AND @leg_permissions_verified = 9);
SET @leg_permission_finish_sql = IF(@leg_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE leg_permission_finish FROM @leg_permission_finish_sql;
EXECUTE leg_permission_finish;
DEALLOCATE PREPARE leg_permission_finish;
SELECT IF(@leg_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @leg_permissions_inserted AS inserted_rows, @leg_permissions_verified AS verified_rows;
