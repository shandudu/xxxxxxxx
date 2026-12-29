set @erp_kernel_parent_id = coalesce((select id from sys_menu where name = 'ERP' and deleted = 0 limit 1), (select id from sys_menu where name = 'System' and deleted = 0 limit 1));
insert into sys_menu (id, title, name, path, sort, icon, type, component, perms, status, display, cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time)
values (1860000000000001201, '业财统一内核', 'ErpKernel', '/erp/kernel', 95, 'mdi:layers-triple-outline', 1, '/plugins/erp-kernel/views/index', 'erp:kernel:view', 1, 1, 1, '', 'SAP 思想精简版统一账本、倒冲领料、边角料回收与工单零在制结算', @erp_kernel_parent_id, now(), null, 0, null);
insert into sys_menu (id, title, name, path, sort, icon, type, component, perms, status, display, cache, link, remark, parent_id, created_time, updated_time, deleted, deleted_time)
values
(1860000000000001202, '内核配置与初始化', 'ErpKernelManage', null, 0, null, 2, null, 'erp:kernel:manage', 1, 0, 1, '', null, 1860000000000001201, now(), null, 0, null),
(1860000000000001203, '移动过账与倒冲', 'ErpKernelPost', null, 0, null, 2, null, 'erp:kernel:post', 1, 0, 1, '', null, 1860000000000001201, now(), null, 0, null),
(1860000000000001204, '工单在制结算', 'ErpKernelSettle', null, 0, null, 2, null, 'erp:kernel:settle', 1, 0, 1, '', null, 1860000000000001201, now(), null, 0, null),
(1860000000000001205, '期间关账', 'ErpKernelClose', null, 0, null, 2, null, 'erp:kernel:close', 1, 0, 1, '', null, 1860000000000001201, now(), null, 0, null);
