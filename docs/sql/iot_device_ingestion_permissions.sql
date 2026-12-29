-- IoT device/scale ingestion five permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @iot_permission_ready = 0;
SET @iot_permission_definitions = '[
 {"id":1860000000000000411,"title":"设备采集与对账查看","name":"MesIotView","perms":"mes:iot:view","sort":261},
 {"id":1860000000000000412,"title":"采集点映射配置","name":"MesIotEndpoint","perms":"mes:iot:endpoint","sort":262},
 {"id":1860000000000000413,"title":"设备事件接入","name":"MesIotIngest","perms":"mes:iot:ingest","sort":263},
 {"id":1860000000000000414,"title":"原始事件重放","name":"MesIotReplay","perms":"mes:iot:replay","sort":264},
 {"id":1860000000000000415,"title":"采集与报工OEE对账","name":"MesIotReconcile","perms":"mes:iot:reconcile","sort":265}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted FROM sys_menu ORDER BY id FOR UPDATE;

SET @iot_menu_is_innodb = (
    SELECT COUNT(*) = 1 FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @iot_menu_auto_id = (
    SELECT COUNT(*) = 1 FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @iot_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'MesEquipment');
SET @iot_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'MesEquipment' AND deleted = 0 AND type = 1 AND status = 1
);
SET @iot_parent_id = (
    SELECT CASE WHEN @iot_parent_name_count = 1 AND @iot_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'MesEquipment'
);
SET @iot_permission_ready = (
    @iot_menu_is_innodb = 1 AND @iot_parent_name_count = 1
    AND @iot_parent_valid_count = 1 AND @iot_parent_id IS NOT NULL
);

SET @iot_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@iot_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@iot_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @iot_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @iot_permission_ready = (@iot_permission_ready = 1 AND @iot_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@iot_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'IoT Device Ingestion PRD V1.0; assign roles explicitly',
       @iot_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@iot_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @iot_permission_ready = 1 AND existing.id IS NULL;
SET @iot_permissions_inserted = ROW_COUNT();

SET @iot_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@iot_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @iot_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @iot_permission_ready = (@iot_permission_ready = 1 AND @iot_permissions_verified = 5);
SET @iot_permission_finish_sql = IF(@iot_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE iot_permission_finish FROM @iot_permission_finish_sql;
EXECUTE iot_permission_finish;
DEALLOCATE PREPARE iot_permission_finish;
SELECT IF(@iot_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @iot_permissions_inserted AS inserted_rows, @iot_permissions_verified AS verified_rows;
