-- Manufacturing quotation five permission buttons for MySQL 8.0+, UTF-8, InnoDB.
-- Run manually in the intended schema on one dedicated connection.
-- No role grants, existing-menu UPDATEs, DELETEs, or persistent helper objects.

SET @mq_permission_ready = 0;
SET @mq_permission_definitions = '[
 {"id":1860000000000000421,"title":"制造报价查看","name":"ErpQuotationView","perms":"erp:quotation:view","sort":271},
 {"id":1860000000000000422,"title":"制造报价维护","name":"ErpQuotationCreate","perms":"erp:quotation:create","sort":272},
 {"id":1860000000000000423,"title":"制造报价审批","name":"ErpQuotationApprove","perms":"erp:quotation:approve","sort":273},
 {"id":1860000000000000424,"title":"报价转销售订单","name":"ErpQuotationConvert","perms":"erp:quotation:convert","sort":274},
 {"id":1860000000000000425,"title":"实际毛利回看","name":"ErpQuotationLookback","perms":"erp:quotation:lookback","sort":275}
]';

SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;

SELECT id, name, parent_id, perms, type, status, deleted FROM sys_menu ORDER BY id FOR UPDATE;

SET @mq_menu_is_innodb = (
    SELECT COUNT(*) = 1 FROM information_schema.tables
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu' AND engine = 'InnoDB'
);
SET @mq_menu_auto_id = (
    SELECT COUNT(*) = 1 FROM information_schema.columns
    WHERE table_schema = DATABASE() AND table_name = 'sys_menu'
      AND column_name = 'id' AND extra LIKE '%auto_increment%'
);

SET @mq_parent_name_count = (SELECT COUNT(*) FROM sys_menu WHERE name = 'ErpSales');
SET @mq_parent_valid_count = (
    SELECT COUNT(*) FROM sys_menu
    WHERE BINARY name = BINARY 'ErpSales' AND deleted = 0 AND type = 1 AND status = 1
);
SET @mq_parent_id = (
    SELECT CASE WHEN @mq_parent_name_count = 1 AND @mq_parent_valid_count = 1 THEN MAX(id) ELSE NULL END
    FROM sys_menu WHERE name = 'ErpSales'
);
SET @mq_permission_ready = (
    @mq_menu_is_innodb = 1 AND @mq_parent_name_count = 1
    AND @mq_parent_valid_count = 1 AND @mq_parent_id IS NOT NULL
);

SET @mq_permission_conflicts = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@mq_permission_definitions, '$[*]' COLUMNS (
        desired_id BIGINT PATH '$.id', desired_name VARCHAR(64) PATH '$.name',
        desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    WHERE EXISTS (
        SELECT 1 FROM sys_menu AS existing
        WHERE (CONVERT(existing.name USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_name USING utf8mb4) COLLATE utf8mb4_general_ci
            OR CONVERT(existing.perms USING utf8mb4) COLLATE utf8mb4_general_ci =
               CONVERT(desired.desired_perms USING utf8mb4) COLLATE utf8mb4_general_ci
            OR (@mq_menu_auto_id = 0 AND existing.id = desired.desired_id))
          AND NOT (
              BINARY existing.name <=> BINARY desired.desired_name
              AND BINARY existing.perms <=> BINARY desired.desired_perms
              AND existing.parent_id <=> @mq_parent_id
              AND existing.deleted = 0 AND existing.type = 2
          )
    )
);
SET @mq_permission_ready = (@mq_permission_ready = 1 AND @mq_permission_conflicts = 0);

INSERT INTO sys_menu (
    id, title, name, path, sort, icon, type, component, perms, status, display,
    cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time
)
SELECT IF(@mq_menu_auto_id = 1, NULL, desired.desired_id), desired.desired_title,
       desired.desired_name, NULL, desired.desired_sort, NULL, 2, NULL,
       desired.desired_perms, 1, 0, 1, '', 'Manufacturing Quotation PRD V1.0; assign roles explicitly',
       @mq_parent_id, NOW(), NULL, 0, NULL
FROM JSON_TABLE(@mq_permission_definitions, '$[*]' COLUMNS (
    desired_id BIGINT PATH '$.id', desired_title VARCHAR(64) PATH '$.title',
    desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms',
    desired_sort INT PATH '$.sort'
)) AS desired
LEFT JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
WHERE @mq_permission_ready = 1 AND existing.id IS NULL;
SET @mq_permissions_inserted = ROW_COUNT();

SET @mq_permissions_verified = (
    SELECT COUNT(*)
    FROM JSON_TABLE(@mq_permission_definitions, '$[*]' COLUMNS (
        desired_name VARCHAR(64) PATH '$.name', desired_perms VARCHAR(128) PATH '$.perms'
    )) AS desired
    JOIN sys_menu AS existing ON BINARY existing.name = BINARY desired.desired_name
      AND BINARY existing.perms = BINARY desired.desired_perms AND existing.parent_id = @mq_parent_id
      AND existing.deleted = 0 AND existing.type = 2
);
SET @mq_permission_ready = (@mq_permission_ready = 1 AND @mq_permissions_verified = 5);
SET @mq_permission_finish_sql = IF(@mq_permission_ready = 1, 'COMMIT', 'ROLLBACK');
PREPARE mq_permission_finish FROM @mq_permission_finish_sql;
EXECUTE mq_permission_finish;
DEALLOCATE PREPARE mq_permission_finish;
SELECT IF(@mq_permission_ready = 1, 'COMMITTED', 'ROLLED_BACK') AS result,
       @mq_permissions_inserted AS inserted_rows, @mq_permissions_verified AS verified_rows;
