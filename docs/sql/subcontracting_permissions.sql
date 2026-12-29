-- Subcontracting six permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @sub_permission_ready = 0;
SET @sub_permission_definitions = '[
 {"id":1860000000000000371,"title":"委外查看","name":"ErpSubcontractView","perms":"erp:subcontract:view","sort":221},
 {"id":1860000000000000372,"title":"委外创建","name":"ErpSubcontractCreate","perms":"erp:subcontract:create","sort":222},
 {"id":1860000000000000373,"title":"委外确认与取消","name":"ErpSubcontractConfirm","perms":"erp:subcontract:confirm","sort":223},
 {"id":1860000000000000374,"title":"委外发料与退料","name":"ErpSubcontractIssue","perms":"erp:subcontract:issue","sort":224},
 {"id":1860000000000000375,"title":"委外回厂收货","name":"ErpSubcontractReceive","perms":"erp:subcontract:receive","sort":225},
 {"id":1860000000000000376,"title":"委外损耗与结案","name":"ErpSubcontractSettle","perms":"erp:subcontract:settle","sort":226}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted FROM sys_menu ORDER BY id FOR UPDATE;

SET @sub_menu_is_innodb = (
    SELECT COUNT(*) = 1 FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @sub_menu_auto_id = (
    SELECT COUNT(*) = 1 FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @sub_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'ErpPurchasing');
SET @sub_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'ErpPurchasing' AND deleted = 0 AND type = 1 AND status = 1
);
SET @sub_parent_id = (
    SELECT CASE WHEN @sub_parent_name_count = 1 AND @sub_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'ErpPurchasing'
);
SET @sub_permission_ready = (
    @sub_menu_is_innodb = 1 AND @sub_parent_name_count = 1
    AND @sub_parent_valid_count = 1 AND @sub_parent_id IS NOT NULL
);

SET @sub_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@sub_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@sub_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @sub_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @sub_permission_ready = (@sub_permission_ready = 1 AND @sub_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@sub_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'Subcontracting PRD V1.0; assign roles explicitly',
       @sub_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@sub_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @sub_permission_ready = 1 AND existing.id IS NULL;
SET @sub_permissions_inserted = ROW_COUNT();

SET @sub_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@sub_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @sub_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @sub_permission_ready = (@sub_permission_ready = 1 AND @sub_permissions_verified = 6);
SET @sub_permission_finish_sql = IF(@sub_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE sub_permission_finish FROM @sub_permission_finish_sql;
EXECUTE sub_permission_finish;
DEALLOCATE PREPARE sub_permission_finish;
SELECT IF(@sub_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @sub_permissions_inserted AS inserted_rows, @sub_permissions_verified AS verified_rows;
