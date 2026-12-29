-- Serial WIP & keypart 1:1 genealogy five permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Run manually in the intended schema on one dedicated connection.

SET @snwip_permission_ready = 0;
SET @snwip_permission_definitions = '[
 {"id":1860000000000000451,"title":"单件在制与谱系查看","name":"MesSerialWipView","perms":"mes:serial_wip:view","sort":231},
 {"id":1860000000000000452,"title":"工单SN赋码注册","name":"MesSerialWipRegister","perms":"mes:serial_wip:register","sort":232},
 {"id":1860000000000000453,"title":"单件扫码过站防跳站","name":"MesSerialWipPass","perms":"mes:serial_wip:pass","sort":233},
 {"id":1860000000000000454,"title":"关键件装配绑定","name":"MesSerialWipBind","perms":"mes:serial_wip:bind","sort":234},
 {"id":1860000000000000455,"title":"单件返工回流与解绑换件","name":"MesSerialWipRework","perms":"mes:serial_wip:rework","sort":235}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted FROM sys_menu ORDER BY id FOR UPDATE;

SET @snwip_menu_is_innodb = (
    SELECT COUNT(*) = 1 FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @snwip_menu_auto_id = (
    SELECT COUNT(*) = 1 FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);
SET @snwip_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'MesProduction');
SET @snwip_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'MesProduction' AND deleted = 0 AND type = 1 AND status = 1
      AND BINARY path = BINARY '/mes/production' AND BINARY component = BINARY '/plugins/production/views/index'
      AND BINARY perms = BINARY 'mes:production:view'
);
SET @snwip_parent_id = (
    SELECT CASE WHEN @snwip_parent_name_count = 1 AND @snwip_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'MesProduction'
);
SET @snwip_permission_ready = (
    @snwip_menu_is_innodb = 1 AND @snwip_parent_name_count = 1
    AND @snwip_parent_valid_count = 1 AND @snwip_parent_id IS NOT NULL
);

SET @snwip_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@snwip_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@snwip_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @snwip_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @snwip_permission_ready = (@snwip_permission_ready = 1 AND @snwip_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@snwip_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'Serial WIP & Keypart Genealogy PRD V1.0; assign roles explicitly',
       @snwip_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@snwip_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @snwip_permission_ready = 1 AND existing.id IS NULL;
SET @snwip_permissions_inserted = ROW_COUNT();

SET @snwip_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@snwip_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @snwip_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @snwip_permission_ready = (@snwip_permission_ready = 1 AND @snwip_permissions_verified = 5);
SET @snwip_permission_finish_sql = IF(@snwip_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE snwip_permission_finish FROM @snwip_permission_finish_sql;
EXECUTE snwip_permission_finish;
DEALLOCATE PREPARE snwip_permission_finish;
SELECT IF(@snwip_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @snwip_permissions_inserted AS inserted_rows, @snwip_permissions_verified AS verified_rows;
