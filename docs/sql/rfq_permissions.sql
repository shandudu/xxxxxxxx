-- Purchasing RFQ six permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @rfq_permission_ready = 0;
SET @rfq_permission_definitions = '[
 {"id":1860000000000000381,"title":"询比价查看","name":"ErpRfqView","perms":"erp:rfq:view","sort":231},
 {"id":1860000000000000382,"title":"询价单创建","name":"ErpRfqCreate","perms":"erp:rfq:create","sort":232},
 {"id":1860000000000000383,"title":"询价单发布与关闭","name":"ErpRfqPublish","perms":"erp:rfq:publish","sort":233},
 {"id":1860000000000000384,"title":"供应商报价录入","name":"ErpRfqQuote","perms":"erp:rfq:quote","sort":234},
 {"id":1860000000000000385,"title":"比价定点审批","name":"ErpRfqAward","perms":"erp:rfq:award","sort":235},
 {"id":1860000000000000386,"title":"定点转采购订单","name":"ErpRfqConvert","perms":"erp:rfq:convert","sort":236}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted FROM sys_menu ORDER BY id FOR UPDATE;

SET @rfq_menu_is_innodb = (
    SELECT COUNT(*) = 1 FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @rfq_menu_auto_id = (
    SELECT COUNT(*) = 1 FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @rfq_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'ErpPurchasing');
SET @rfq_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'ErpPurchasing' AND deleted = 0 AND type = 1 AND status = 1
);
SET @rfq_parent_id = (
    SELECT CASE WHEN @rfq_parent_name_count = 1 AND @rfq_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'ErpPurchasing'
);
SET @rfq_permission_ready = (
    @rfq_menu_is_innodb = 1 AND @rfq_parent_name_count = 1
    AND @rfq_parent_valid_count = 1 AND @rfq_parent_id IS NOT NULL
);

SET @rfq_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@rfq_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@rfq_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @rfq_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @rfq_permission_ready = (@rfq_permission_ready = 1 AND @rfq_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@rfq_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'Purchasing RFQ PRD V1.0; assign roles explicitly',
       @rfq_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@rfq_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @rfq_permission_ready = 1 AND existing.id IS NULL;
SET @rfq_permissions_inserted = ROW_COUNT();

SET @rfq_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@rfq_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @rfq_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @rfq_permission_ready = (@rfq_permission_ready = 1 AND @rfq_permissions_verified = 6);
SET @rfq_permission_finish_sql = IF(@rfq_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE rfq_permission_finish FROM @rfq_permission_finish_sql;
EXECUTE rfq_permission_finish;
DEALLOCATE PREPARE rfq_permission_finish;
SELECT IF(@rfq_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @rfq_permissions_inserted AS inserted_rows, @rfq_permissions_verified AS verified_rows;
