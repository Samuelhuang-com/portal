/**
 * ERD 模組對應表：model 檔名（backend/app/models/*.py）→ 主要對應的選單路由（MainLayout 的 menuItems key）。
 *
 * 只維護「檔名 → 路由」這一層。中文模組名稱與選單名稱皆於執行時由 menuItems 取得
 * （頂層選單為模組名，該路由項目的 label 為選單名），不在此重複書寫文字。
 * 沒有對應選單的 model（共用、已下線或僅系統內部使用）不列入，ERD 會顯示「未對應選單」。
 */
export const ERD_FILE_ROUTE: Record<string, string> = {
  action_plan: '/action-plan',
  ai_cache: '/ai-assistant',
  ai_conversation_log: '/ai-assistant',
  api_access_log: '/settings/usage-monitor',
  approval: '/approvals/list',
  audit_check: '/audit-check',
  audit_kpo: '/audit-check/kpo',
  b1b4_inspection: '/full-building-inspection/dashboard',
  b1f_inspection: '/full-building-inspection/dashboard',
  b2f_inspection: '/full-building-inspection/dashboard',
  b4f_inspection: '/full-building-inspection/dashboard',
  rf_inspection: '/full-building-inspection/dashboard',
  calendar_event: '/calendar',
  claim_request: '/claim-report/monthly',
  contract: '/contract',
  cycle_purchase_audit: '/cycle-purchase/audit-log',
  cycle_purchase_category: '/cycle-purchase/masters/categories',
  cycle_purchase_company: '/cycle-purchase/cycles',
  cycle_purchase_cycle: '/cycle-purchase/cycles',
  cycle_purchase_item: '/cycle-purchase/items',
  cycle_purchase_payment: '/cycle-purchase/payments',
  cycle_purchase_po: '/cycle-purchase/pos',
  cycle_purchase_receiving: '/cycle-purchase/receiving',
  cycle_purchase_request: '/cycle-purchase/requests',
  cycle_purchase_summary: '/cycle-purchase/summary',
  cycle_purchase_vendor: '/cycle-purchase/masters/vendors',
  dazhi_repair: '/dazhi-repair/dashboard',
  data_snapshot: '/settings/ragic-connections',
  dev_log: '/settings/dev-stats',
  full_bldg_pm_schedule: '/mall/full-building-maintenance',
  full_building_maintenance: '/mall/full-building-maintenance',
  hotel_daily_inspection: '/hotel/daily-inspection',
  hotel_meter_readings: '/hotel/daily-meter-readings',
  ihg_room_maintenance: '/hotel/ihg-room-maintenance',
  luqun_repair: '/luqun-repair/dashboard',
  mall_facility_inspection: '/mall-facility-inspection/dashboard',
  mall_periodic_maintenance: '/mall/periodic-maintenance',
  mall_pm_schedule: '/mall/periodic-maintenance',
  periodic_inspection: '/mall-periodic-inspection/dashboard',
  mall_schedule: '/mall/schedule',
  memo: '/memos/list',
  memo_file: '/memos/list',
  menu_config: '/settings/menu-config',
  module_sync_log: '/settings/ragic-connections',
  nichiyo_claim_request: '/nichiyo-claim-report/monthly',
  nichiyo_purchase_request: '/nichiyo-purchase-report/monthly',
  other_tasks: '/hotel/other-tasks',
  periodic_maintenance: '/hotel/periodic-maintenance',
  pm_schedule: '/hotel/periodic-maintenance',
  ppt_export_config: '/ppt-export',
  ppt_export_history: '/ppt-export',
  purchase_request: '/purchase-report/monthly',
  ragic_app_directory: '/settings/ragic-app-directory',
  ragic_connection: '/settings/ragic-connections',
  ragic_field_audit: '/settings/ragic-field-audit',
  ragic_purchase_order: '/purchase-report/monthly',
  ragic_sheet_config: '/settings/ragic-forms',
  requirement: '/settings/dev-stats',
  return_stats: '/return-reject-stats/records',
  role: '/settings/roles',
  role_permission: '/settings/roles',
  user_role: '/settings/roles',
  room: '/hotel/room-maintenance-detail',
  room_maintenance: '/hotel/room-maintenance-detail',
  room_maintenance_detail: '/hotel/room-maintenance-detail',
  schedule: '/hotel/schedule',
  security_patrol: '/security/dashboard',
  sync_log: '/settings/ragic-connections',
  taichung_claim_request: '/taichung-claim-report/monthly',
  taichung_purchase_request: '/taichung-purchase-report/monthly',
  tutorial_video: '/tutorial-videos',
  tutorial_video_module: '/tutorial-videos',
  user: '/settings/users',
  user_department: '/settings/company-departments',
  utility: '/utility/dashboard',
  wiki: '/wiki',
}

export interface ErdModuleInfo {
  /** 頂層選單名稱（模組名） */
  module: string
  /** 對應的選單項目名稱 */
  menu: string
  /** 選單路由 */
  route: string
}

interface MenuNodeLike {
  key?: unknown
  label?: unknown
  children?: unknown
}

/** 依 menuItems（執行時）建立「model 檔名 → 模組／選單名稱」對照。 */
export function buildErdModuleInfo(items: MenuNodeLike[]): Record<string, ErdModuleInfo> {
  const byRoute: Record<string, ErdModuleInfo> = {}
  const walk = (nodes: MenuNodeLike[], top: string | null) => {
    for (const n of nodes) {
      const label = typeof n.label === 'string' ? n.label : ''
      const moduleName = top ?? label
      if (typeof n.key === 'string' && n.key.startsWith('/') && label) {
        byRoute[n.key] = { module: moduleName, menu: label, route: n.key }
      }
      if (Array.isArray(n.children) && n.children.length) {
        walk(n.children as MenuNodeLike[], moduleName)
      }
    }
  }
  walk(items, null)

  const result: Record<string, ErdModuleInfo> = {}
  for (const [file, route] of Object.entries(ERD_FILE_ROUTE)) {
    if (byRoute[route]) result[file] = byRoute[route]
  }
  return result
}
