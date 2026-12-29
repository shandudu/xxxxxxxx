import type { RouteRecordRaw } from 'vue-router';
import { $t } from '#/locales';

export default [
  {
    name: 'ErpKernel',
    path: '/erp/kernel',
    component: () => import('../views/index.vue'),
    meta: {
      icon: 'mdi:layers-triple-outline',
      title: $t('erpKernel.menu'),
    },
  },
] satisfies RouteRecordRaw[];
