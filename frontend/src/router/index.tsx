/**
 * App Router
 */
import { useEffect } from 'react'
import { Routes, Route, Navigate, Outlet, useNavigate } from 'react-router-dom'
import { useAuthStore } from '@/stores/authStore'

// ── JWT 過期判斷（純前端解碼，不送 request）──────────────────────────────────
function isJwtExpired(token: string | null): boolean {
  if (!token) return true
  try {
    const payload = JSON.parse(atob(token.split('.')[1]))
    return typeof payload.exp === 'number' && payload.exp * 1000 < Date.now()
  } catch {
    return true
  }
}

import MainLayout from '@/components/Layout/MainLayout'
import { useMenuItemsContext } from '@/components/Layout/menuItemsContext'
import { getHomePageRoute, isRouteInMenu, firstRouteInMenu } from '@/utils/homePage'
// ── 手機殼層（2026-09-13 新增）──────────────────────────────────────────────
// 與 "/" 平行的第二套殼層，掛在 /m/* 之下；桌面分支的任何一行都沒有改動。
import MobileLayout from '@/components/Layout/MobileLayout'
import MobileLuqunRepairDashboard from '@/pages/Mobile/LuqunRepairDashboard'
import MobileAuditCheckList from '@/pages/Mobile/AuditCheckList'
import MobileAuditCheckSheet from '@/pages/Mobile/AuditCheckSheet'
import MobileStockIssue from '@/pages/Mobile/StockIssue'
import { useIsMobile } from '@/hooks/useIsMobile'
import { shouldUseMobileShell } from '@/utils/uiMode'
import LoginPage           from '@/pages/Login'
import Login2Page          from '@/pages/Login/Login2'
import DashboardPage       from '@/pages/Dashboard'
import RoomMaintenancePage       from '@/pages/RoomMaintenance'
import RoomMaintenanceDetailPage from '@/pages/RoomMaintenanceDetail'
import InventoryPage             from '@/pages/Inventory'
import PeriodicMaintenancePage       from '@/pages/PeriodicMaintenance'
import PeriodicMaintenanceDetailPage from '@/pages/PeriodicMaintenance/Detail'
// 2026-07-14：hotel_routine_pm 安全下線（與 hotel/periodic-maintenance 重複，使用者確認
// 後者為正式模組）。import 保留但下方路由已停用，頁面檔案未刪，可隨時復原。
// import HotelRoutineMaintenancePage   from '@/pages/HotelRoutineMaintenance'
import MallMgmtDashboardPage             from '@/pages/MallMgmtDashboard'
import MallDashboardPage                 from '@/pages/MallDashboard'
import MallPeriodicMaintenancePage       from '@/pages/MallPeriodicMaintenance'
import MallPeriodicMaintenanceDetailPage from '@/pages/MallPeriodicMaintenance/Detail'
import B4FInspectionPage                 from '@/pages/B4FInspection'
import B4FInspectionDetailPage           from '@/pages/B4FInspection/Detail'
import RFInspectionPage                  from '@/pages/RFInspection'
import RFInspectionDetailPage            from '@/pages/RFInspection/Detail'
import B2FInspectionPage                 from '@/pages/B2FInspection'
import B2FInspectionDetailPage           from '@/pages/B2FInspection/Detail'
import B1FInspectionPage                 from '@/pages/B1FInspection'
import B1FInspectionDetailPage           from '@/pages/B1FInspection/Detail'
import B1B4InspectionPage                from '@/pages/B1B4Inspection'
import B1B4InspectionDetailPage          from '@/pages/B1B4Inspection/Detail'
import SecurityDashboardPage             from '@/pages/SecurityDashboard'
import SecurityPatrolPage                from '@/pages/SecurityPatrol'
import SecurityPatrolDetailPage          from '@/pages/SecurityPatrol/Detail'
import UsersPage           from '@/pages/Settings/Users'
import RolesPage           from '@/pages/Settings/Roles'
import RagicConnectionsPage from '@/pages/Settings/RagicConnections'
import RagicAppDirectoryPage from '@/pages/Settings/RagicAppDirectory'
import CompanyDepartmentsPage from '@/pages/Settings/CompanyDepartments'
import BasicSettingsPage     from '@/pages/Settings/BasicSettings'
import MenuConfigPage        from '@/pages/Settings/MenuConfig'
import EmployeeManualExportPage from '@/pages/Settings/EmployeeManualExport'
import KnowledgeGraphPage        from '@/pages/Settings/KnowledgeGraph'
import StaticPagesPage           from '@/pages/Settings/StaticPages'
import RagicFieldAuditPage        from '@/pages/Settings/RagicFieldAudit'
import DevStatsPage               from '@/pages/DevStats'
import RequirementRequestsPage    from '@/pages/RequirementRequests'
import RequirementRequestForm     from '@/pages/RequirementRequests/Form'
import RepairUnfinishedReportPage from '@/pages/Settings/RepairUnfinishedReport'
import UsageMonitorPage           from '@/pages/Settings/UsageMonitor'
import TechTutorialPage           from '@/pages/Settings/TechTutorial'
import SqlConsolePage             from '@/pages/Settings/SqlConsole'
import ApprovalListPage   from '@/pages/Approvals/List'
import ApprovalNewPage    from '@/pages/Approvals/New'
import ApprovalDetailPage from '@/pages/Approvals/Detail'
import MemoListPage       from '@/pages/Memos/List'
import MemoNewPage        from '@/pages/Memos/New'
import MemoDetailPage     from '@/pages/Memos/Detail'
import CalendarPage       from '@/pages/Calendar'
import HotelCalendarPage  from '@/pages/HotelCalendar'
import MallCalendarPage   from '@/pages/MallCalendar'
import TutorialVideosPage from '@/pages/TutorialVideos'
// ── 飯店班表（飯店管理 → 飯店班表，2026-08-14 由頂層 /schedule 搬入）──────────
import ScheduleOverviewPage    from '@/pages/Schedule'
import ScheduleCalendarPage    from '@/pages/Schedule/Calendar'
import ScheduleImportPage      from '@/pages/Schedule/Import'
import ScheduleStaffPage       from '@/pages/Schedule/Staff'
import ScheduleShiftsPage      from '@/pages/Schedule/Shifts'
import ScheduleDepartmentsPage from '@/pages/Schedule/Departments'
import ScheduleManualPage      from '@/pages/Schedule/Manual'
// ── 商場班表（商場管理 → 商場班表，2026-08-14 新增）──────────────────────────
import MallScheduleOverviewPage    from '@/pages/MallSchedule'
import MallScheduleCalendarPage    from '@/pages/MallSchedule/Calendar'
import MallScheduleImportPage      from '@/pages/MallSchedule/Import'
import MallScheduleStaffPage       from '@/pages/MallSchedule/Staff'
import MallScheduleShiftsPage      from '@/pages/MallSchedule/Shifts'
import MallScheduleDepartmentsPage from '@/pages/MallSchedule/Departments'
import MallScheduleManualPage      from '@/pages/MallSchedule/Manual'
import MallFacilityInspectionDashboard from '@/pages/MallFacilityInspection'
import MallFacilityInspection4F        from '@/pages/MallFacilityInspection/4F'
import MallFacilityInspection3F        from '@/pages/MallFacilityInspection/3F'
import MallFacilityInspection1F3F      from '@/pages/MallFacilityInspection/1F3F'
import MallFacilityInspection1F        from '@/pages/MallFacilityInspection/1F'
import MallFacilityInspectionB1FB4F    from '@/pages/MallFacilityInspection/B1FB4F'
import PeriodicInspectionPage          from '@/pages/PeriodicInspection'
import FullBuildingInspectionDashboard from '@/pages/FullBuildingInspection'
import FullBuildingInspectionRF        from '@/pages/FullBuildingInspection/RF'
import FullBuildingInspectionB4F       from '@/pages/FullBuildingInspection/B4F'
import FullBuildingInspectionB2F       from '@/pages/FullBuildingInspection/B2F'
import FullBuildingInspectionB1F       from '@/pages/FullBuildingInspection/B1F'
import FullBuildingInspectionB1B4 from '@/pages/FullBuildingInspection/B1B4'
import FullBuildingMaintenancePage       from '@/pages/FullBuildingMaintenance'
import DbErdPage                         from '@/pages/DbErd'
import FullBuildingMaintenanceDetailPage from '@/pages/FullBuildingMaintenance/Detail'
import LuqunRepairPage                 from '@/pages/LuqunRepair'
import DazhiRepairPage                 from '@/pages/DazhiRepair'
import WorkCategoryAnalysisPage        from '@/pages/WorkCategoryAnalysis'
import ExecDashboardPage               from '@/pages/ExecDashboard'
import DataPreparingPage              from '@/pages/DataPreparing'
import DecisionCockpitPage            from '@/pages/DecisionCockpit'
import ExecWorkDashboardPage           from '@/pages/ExecWorkDashboard'
import WarRoomPage                     from '@/pages/WarRoom'
import WarRoomV2Page                   from '@/pages/WarRoomV2'

// ── 核准請購單月報表 ────────────────────────────────────────────────────────────
import PurchaseReportPage              from '@/pages/PurchaseReport'

// ── 核准請款單月報表 ────────────────────────────────────────────────────────────
import ClaimReportPage                 from '@/pages/ClaimReport'

// ── 日曜核准請購單月報表 ─────────────────────────────────────────────────────────
import NichiyoPurchaseReportPage       from '@/pages/NichiyoPurchaseReport'

// ── 日曜核准請款單月報表 ─────────────────────────────────────────────────────────
import NichiyoClaimReportPage          from '@/pages/NichiyoClaimReport'

// ── 台中核准請購單／請款單月報表（2026-09-16）──────────────────────────────────────
import TaichungPurchaseReportPage      from '@/pages/TaichungPurchaseReport'
import TaichungClaimReportPage         from '@/pages/TaichungClaimReport'

// ── 稽核檢查統計（合併計分，2026-11-02）──────────────────────────────────────
import AuditScorePage                  from '@/pages/AuditScore'

// ── 退件統計（2026-11-02）──────────────────────────────────────────────────────
import ReturnRejectStatsPage           from '@/pages/ReturnRejectStats'
import ReturnDashboardPage             from '@/pages/ReturnDashboard'
// ── 商場與飯店水電管理（2026-11-29，docs/SPEC_utility_billing.md）──────────────
import UtilityDashboardPage            from '@/pages/Utility/Dashboard'
import UtilityReadingsPage             from '@/pages/Utility/Readings'
import UtilityBillsPage                from '@/pages/Utility/Bills'
import UtilityClosePage                from '@/pages/Utility/Close'
import UtilityReportsPage              from '@/pages/Utility/Reports'
import UtilityEsgPage                  from '@/pages/Utility/Esg'
import UtilityVerifyPage               from '@/pages/Utility/Verify'
import UtilitySettingsPage             from '@/pages/Utility/Settings'
import UtilityManualPage               from '@/pages/Utility/Manual'
// ── 庫存管理（2026-11-17，docs/SPEC_stock_management.md）──────────────────────
import StockBalancePage                from '@/pages/Stock/Balance'
import StockSettingsPage               from '@/pages/Stock/Settings'
import StockReceiptsPage               from '@/pages/Stock/Receipts'
import StockIssuesPage                 from '@/pages/Stock/Issues'
import StockCountsPage                 from '@/pages/Stock/Counts'
import StockMonthlyReportPage          from '@/pages/Stock/MonthlyReport'
import StockManualPage                 from '@/pages/Stock/Manual'
import StockDashboardPage              from '@/pages/Stock/Dashboard'
import RagicFormsPage                  from '@/pages/Settings/RagicForms'

// ── 知識庫（LLM Wiki）──────────────────────────────────────────────────────────
import WikiPage                        from '@/pages/Wiki'

// ── AI 工單查詢助理 ────────────────────────────────────────────────────────────
import AIAssistantPage                 from '@/pages/AIAssistant'

// ── 飯店管理 Dashboard（跨模組總覽）───────────────────────────────────────────
import HotelMgmtDashboardPage          from '@/pages/HotelMgmtDashboard'

// ── 飯店每日巡檢 ───────────────────────────────────────────────────────────────
import HotelDailyInspectionDashboard   from '@/pages/HotelDailyInspection'

// ── 每日數值登錄表 ─────────────────────────────────────────────────────────────
import HotelMeterReadingsDashboard     from '@/pages/HotelMeterReadings'

// ── IHG 客房保養 ───────────────────────────────────────────────────────────────
import IHGRoomMaintenancePage          from '@/pages/IHGRoomMaintenance'

// ── 主管交辦／緊急事件 ─────────────────────────────────────────────────────────
import OtherTasksPage                  from '@/pages/OtherTasks'

// ── 飯店 Dashboard PPT 匯出設定 ────────────────────────────────────────────────
import HotelPptExportPage              from '@/pages/HotelPptExport'

// ── 預算管理 ──────────────────────────────────────────────────────────────────
import BudgetDashboardPage             from '@/pages/Budget'
import BudgetPlansPage                 from '@/pages/Budget/Plans'
import BudgetPlanDetailPage            from '@/pages/Budget/Plans/Detail'
import BudgetTransactionsPage          from '@/pages/Budget/Transactions'
import BudgetVsActualPage              from '@/pages/Budget/Reports/BudgetVsActual'
import BudgetDepartmentsPage           from '@/pages/Budget/Masters/Departments'
import BudgetAccountCodesPage          from '@/pages/Budget/Masters/AccountCodes'
import BudgetItemsPage                 from '@/pages/Budget/Masters/BudgetItems'
import BudgetMappingsPage              from '@/pages/Budget/Mappings'

// ── 週期採購（獨立資料庫 cycle-purchase.db，2026-07-10 新增）────────────────
import CpDashboardPage                 from '@/pages/CyclePurchase/Dashboard'
import CpItemsPage                     from '@/pages/CyclePurchase/Items'
import CpCyclesPage                    from '@/pages/CyclePurchase/Cycles'
import CpVendorsPage                   from '@/pages/CyclePurchase/Masters/Vendors'
import CpCategoriesPage                from '@/pages/CyclePurchase/Masters/Categories'
import CpDepartmentsPage                from '@/pages/CyclePurchase/Masters/Departments'
import CpCostCentersPage               from '@/pages/CyclePurchase/Masters/CostCenters'
import CpAccountCodesPage              from '@/pages/CyclePurchase/Masters/AccountCodes'
import CpRequestsPage                   from '@/pages/CyclePurchase/Requests'
import CpRequestDetailPage              from '@/pages/CyclePurchase/Requests/Detail'
import CpSummaryPage                    from '@/pages/CyclePurchase/Summary'
import CpPOsPage                        from '@/pages/CyclePurchase/POs'
import CpPODetailPage                   from '@/pages/CyclePurchase/POs/Detail'
import CpReceivingListPage              from '@/pages/CyclePurchase/Receiving'
import CpReceivingDetailPage            from '@/pages/CyclePurchase/Receiving/Detail'
import CpReceivingReportPage            from '@/pages/CyclePurchase/Receiving/Report'
import CpPaymentListPage                from '@/pages/CyclePurchase/Payment'
import CpPaymentDetailPage              from '@/pages/CyclePurchase/Payment/Detail'
import CpAuditLogPage                   from '@/pages/CyclePurchase/AuditLog'
import CpManualPage                     from '@/pages/CyclePurchase/Manual'

// ── 稽核檢查（財#3 系統建置稽核，2026-09-20 新增）──────────────────────────────
import AuditCheckPeriodsPage      from '@/pages/AuditCheck'
import AuditSheetEditorPage       from '@/pages/AuditCheck/SheetEditor'
import AuditStatisticsPage        from '@/pages/AuditCheck/Statistics'
import AuditOverviewDashboardPage from '@/pages/AuditCheck/Dashboard'
import AuditItemsMasterPage       from '@/pages/AuditCheck/Masters/Items'
import AuditResultTypesPage       from '@/pages/AuditCheck/Settings/ResultTypes'
import AuditKpoIndexPage          from '@/pages/AuditCheck/Kpo'
import ActionPlanPage                from '@/pages/ActionPlan'
import AuditKpoStatisticsPage     from '@/pages/AuditCheck/Kpo/Statistics'
import AuditKpoPeriodEditorPage   from '@/pages/AuditCheck/Kpo/PeriodEditor'
import AuditKpoItemsMasterPage    from '@/pages/AuditCheck/Kpo/ItemsMaster'

// ── 合約管理 ──────────────────────────────────────────────────────────────────
import ContractPage            from '@/pages/Contract'
import ContractDashboardPage   from '@/pages/Contract/Dashboard'
import ContractImportPage      from '@/pages/Contract/Import'
import ContractExpiringPage    from '@/pages/Contract/Expiring'
import ContractClaimsPage      from '@/pages/Contract/Claims'
// 2026-07-21：「續約申請」獨立頁面已隱藏（見下方路由區塊註解），檔案保留未刪，故不 import。
import ContractCalendarPage    from '@/pages/Contract/CalendarView'
import ContractComparePage     from '@/pages/Contract/CompareContracts'
import VendorsPage             from '@/pages/Contract/Vendors'
import SettingsPage            from '@/pages/Contract/Settings'
import ContractManualPage      from '@/pages/Contract/Manual'

// ── 首頁重定向（讀取 menu-config 設定，fallback 到第一個有權限的 menu 項目）──────
// 首頁設定的儲存與選單走訪工具已移至 @/utils/homePage（2026-08-11）
// 這裡 re-export 舊常數名稱，維持既有 import 相容
export { HOME_PAGE_STORAGE_KEY } from '@/utils/homePage'

/**
 * 依 permission_key 優先序對應第一個可進入的路由。
 * 純資料，不含任何 JSX，可安全在 module 層級使用。
 */
const PERM_DEFAULT_ROUTES: { key: string; route: string }[] = [
  { key: 'decision_cockpit_view',             route: '/decision-cockpit' },
  { key: 'hotel_view',                        route: '/hotel/overview' },
  { key: 'mall_view',                         route: '/mall/overview' },
  { key: 'purchase_report_view',              route: '/purchase-report/monthly' },
  { key: 'claim_report_view',                 route: '/claim-report/monthly' },
  { key: 'nichiyo_purchase.view',             route: '/nichiyo-purchase-report/monthly' },
  { key: 'nichiyo_claim.view',                route: '/nichiyo-claim-report/monthly' },
  { key: 'taichung_purchase_report_view',     route: '/taichung-purchase-report/monthly' },
  { key: 'taichung_claim_report_view',        route: '/taichung-claim-report/monthly' },
  { key: 'return_reject_stats_view',          route: '/return-reject-stats/records' },
  { key: 'utility_view',                      route: '/utility/dashboard' },
  { key: 'utility_read_entry',                route: '/utility/readings' },
  { key: 'utility_bill_entry',                route: '/utility/bills' },
  { key: 'utility_close',                     route: '/utility/close' },
  { key: 'utility_admin',                     route: '/utility/settings' },
  { key: 'stock_balance_view',                route: '/stock/balance' },
  { key: 'stock_receipt_view',                route: '/stock/receipts' },
  { key: 'stock_issue_create',                route: '/stock/issues' },
  { key: 'stock_count_execute',               route: '/stock/counts' },
  { key: 'stock_count_review',                route: '/stock/counts' },
  { key: 'stock_period_close',                route: '/stock/settings' },
  { key: 'settings_ragic_forms_view',         route: '/settings/ragic-forms' },
  { key: 'audit_check_score_view',            route: '/audit-check/score' },
  { key: 'dev_log_view',                      route: '/settings/dev-stats' },
  { key: 'contract_view',                     route: '/contract' },
  { key: 'contract_expiring_view',            route: '/contract/expiring' },
  { key: 'contract_claims_view',              route: '/contract/claims' },
  { key: 'budget_view',                       route: '/budget/dashboard' },
  { key: 'cycle_purchase_view',                route: '/cycle-purchase/dashboard' },
  { key: 'calendar_view',                     route: '/calendar' },
  { key: 'luqun_repair_view',                 route: '/luqun-repair/dashboard' },
  { key: 'dazhi_repair_view',                 route: '/dazhi-repair/dashboard' },
  { key: 'security_view',                     route: '/security/dashboard' },
  { key: 'approvals_view',                    route: '/approvals/list' },
  { key: 'memos_view',                        route: '/memos/list' },
  { key: 'exec_dashboard_view',               route: '/exec-dashboard' },
  { key: 'work_category_analysis_view',       route: '/work-category-analysis' },
  { key: 'audit_check_view',                  route: '/audit-check' },
  { key: 'tutorial_videos_view',              route: '/tutorial-videos' },
  { key: 'requirement_request_use',           route: '/requirement-requests' },
]

/**
 * 首頁判定（2026-08-11 改版）
 *
 * 舊行為：拿到 localStorage 的首頁設定就無條件導向，不檢查權限；且設定為
 * 全瀏覽器共用，換帳號會沿用別人的首頁 → 角色不同時會被送到無權限的頁面。
 *
 * 新行為：
 *   1. 首頁設定改為每帳號獨立（@/utils/homePage）
 *   2. 以 MainLayout 算好的「套用 menu-config + 權限過濾後」選單驗證設定值，
 *      該路由不在選單中即視為無效
 *   3. 無效或未設定 → 取選單最上面第一個可進入的頁面（群組取第一個子頁、
 *      排除系統設定群組），例如只有 OPERA 權限的帳號會進 /opera/dashboard
 *   4. 選單完全算不出來（menu-config API 失敗且無快取）→ 才退回 PERM_DEFAULT_ROUTES
 */
function HomeRedirect() {
  // ── 手機殼層建議導向（2026-09-13 新增）──────────────────────────────────
  // 寬度只在這裡判「一次」：使用者之後旋轉螢幕、縮放視窗都不會被強制搬家，
  // 避免 Layout 元件被換掉導致整棵子樹重新掛載、正在填的表單資料消失。
  // 使用者若已明確選過桌面版／手機版，shouldUseMobileShell 會以偏好為準。
  const isNarrow = useIsMobile()

  const user = useAuthStore((s) => s.user)
  const isSystemAdmin = !!(user?.roles?.includes('system_admin'))
  const { items: visibleMenu, loading: menuLoading } = useMenuItemsContext()

  // 手機 → 進 /m。刻意放在等待 /me 之前：手機分支有自己的 PermissionGuard，
  // 不需要先算出桌面選單。
  if (shouldUseMobileShell(isNarrow)) {
    return <Navigate to="/m" replace />
  }

  // permissions 尚未從 /me 載入時等待（避免用空權限計算首頁）
  if (!isSystemAdmin && user?.permissions === undefined) {
    return null   // 等待 /me 回應，MainLayout 的 Skeleton 佔位
  }

  // 選單尚未算完時等待，否則會拿空選單誤判成「設定無效」
  if (menuLoading) {
    return null
  }

  const stored = getHomePageRoute(user?.id)

  // 設定值有效 = 該路由出現在使用者實際看得到的選單中
  if (stored && isRouteInMenu(visibleMenu, stored)) {
    return <Navigate to={stored} replace />
  }

  // 無效或未設定 → 選單最上面第一個可進入的頁面
  const firstRoute = firstRouteInMenu(visibleMenu)
  if (firstRoute) {
    return <Navigate to={firstRoute} replace />
  }

  // 選單為空（API 失敗且無快取）：依優先序選第一個有權限的 route
  const perms = user?.permissions ?? []
  const hasWildcard = perms.includes('*')
  const validRoutes = PERM_DEFAULT_ROUTES
    .filter(({ key }) => hasWildcard || perms.includes(key))
    .map(({ route }) => route)

  // 若真的什麼都沒有，進 /dashboard（no-permission screen 會顯示）
  return <Navigate to={validRoutes[0] ?? '/dashboard'} replace />
}

// ── Route Guards ──────────────────────────────────────────────────────────────
/**
 * 系統設定守衛 — 整個 settings group 的第一道防線。
 *
 * 2026-08-12 權限收斂改版：原本只認 system_admin 角色，導致「幫忙建帳號／派角色」
 * 只能靠 system_admin，連帶把 Opera／金旭／即時營運的營收資料一併送出去。
 * 改為「具備任一 settings_* 權限即可進入」，各頁再由自己的 PermissionGuard 細分。
 *
 * ⚠️ 必須等 /me 回傳 permissions 才能判斷，否則具備 settings_* 權限的使用者
 *    會在權限載入前被誤導回 /dashboard（system_admin 的 roles 在 JWT 裡，不必等）。
 */
const SETTINGS_PERMISSION_KEYS = [
  'settings_users_manage',
  'settings_roles_manage',
  'settings_menu_manage',
  'settings_ragic_manage',
]

function SettingsGuard({ children }: { children: React.ReactNode }) {
  const user          = useAuthStore((s) => s.user)
  const hasPermission = useAuthStore((s) => s.hasPermission)
  const isSystemAdmin = !!(user?.roles?.includes('system_admin'))

  if (!isSystemAdmin && user?.permissions === undefined) {
    return null   // 等 /me 回應，MainLayout 的 Skeleton 佔位
  }

  const canEnter = isSystemAdmin || SETTINGS_PERMISSION_KEYS.some((k) => hasPermission(k))
  return canEnter ? <>{children}</> : <Navigate to="/dashboard" replace />
}

/**
 * 細粒度權限守衛 — 檢查使用者是否具備指定的 permission_key。
 * - system_admin（permissions=["*"]）永遠通過
 * - permissions 尚未從 /me 載入時，以 roles 判斷 system_admin
 * - 無權限：顯示 403 提示頁，不跳轉（讓使用者知道頁面存在但無權限）
 *
 * 使用方式：
 *   <Route path="users" element={
 *     <PermissionGuard permissionKey="settings_users_manage">
 *       <UsersPage />
 *     </PermissionGuard>
 *   } />
 */
function PermissionGuard({
  permissionKey,
  anyOf,
  children,
}: {
  permissionKey: string
  /** 2026-11-17：選填；有給時改為「具備其中任一權限即可進入」（OR），permissionKey 仍作為說明顯示用 */
  anyOf?: string[]
  children: React.ReactNode
}) {
  const user          = useAuthStore((s) => s.user)
  const hasPermission = useAuthStore((s) => s.hasPermission)

  // permissions 尚未從 /me 載入（undefined）時先等待，避免誤顯示 403
  // system_admin 永遠不需等（roles 已在 JWT 裡）
  const isSystemAdmin = !!(user?.roles?.includes('system_admin'))
  if (!isSystemAdmin && user?.permissions === undefined) {
    return null  // MainLayout 的 Skeleton 佔位，等 /me 回應後再判斷
  }

  // /me 逾時或斷線：不是沒有權限，提示重新整理
  if (user?.permissions_failed) {
    return (
      <div style={{ textAlign: 'center', paddingTop: '25vh', color: '#64748b' }}>
        <div style={{ fontSize: 18, fontWeight: 600, color: '#1B3A5C', marginBottom: 8 }}>權限資料載入失敗</div>
        <div>伺服器忙碌或連線中斷，請稍候再重新整理頁面。</div>
      </div>
    )
  }

  if (!(anyOf && anyOf.length ? anyOf.some((k) => hasPermission(k)) : hasPermission(permissionKey))) {
    return (
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          minHeight: '60vh',
          gap: 12,
        }}
      >
        <div style={{ fontSize: 48 }}>🔒</div>
        <div style={{ fontSize: 18, fontWeight: 600, color: '#1B3A5C' }}>存取被拒絕</div>
        <div style={{ color: '#64748b', fontSize: 14 }}>
          您沒有存取此頁面的權限（{permissionKey}）
        </div>
        <div style={{ color: '#94a3b8', fontSize: 12 }}>
          請聯絡系統管理員調整角色權限
        </div>
      </div>
    )
  }
  return <>{children}</>
}

function PrivateRoute({ children }: { children: React.ReactNode }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const token           = useAuthStore((s) => s.token)
  const logout          = useAuthStore((s) => s.logout)
  const navigate        = useNavigate()

  useEffect(() => {
    const checkExpiry = () => {
      if (isJwtExpired(token)) {
        logout()
        navigate('/login', { replace: true })
      }
    }

    checkExpiry()                                     // 掛載時立即檢查
    const timer = setInterval(checkExpiry, 60_000)   // 每 60 秒再檢查一次

    // 切換回分頁時重新確認（使用者放置很久再回來）
    const onVisible = () => {
      if (document.visibilityState === 'visible') checkExpiry()
    }
    document.addEventListener('visibilitychange', onVisible)

    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [token, logout, navigate])

  return isAuthenticated ? <>{children}</> : <Navigate to="/login" replace />
}

// ── Router ────────────────────────────────────────────────────────────────────
export default function AppRouter() {
  return (
    <Routes>
      {/* Public */}
      <Route path="/login" element={<LoginPage />} />
      <Route path="/login2" element={<Login2Page />} />

      {/* ── 手機殼層（2026-09-13 新增）──────────────────────────────────────
          與下方 "/" 分支平行，桌面路由完全不受影響。
          React Router v6 的路由排序會讓 /m/xxx 勝過 "/" 底下的 catch-all，
          因此不需要調整既有的任何一條路由。

          ⚠️ 這裡必須直接寫 <Route>；把它包成自訂元件（例如 <MobileRoutes />）
             會被 <Routes> 靜默忽略——路由不生效，也不會報錯。

          權限：一律沿用桌面既有的 permission_key，不新增任何 key，
                因此 role_permissions.py / navLabels.ts 都不需要更動。 */}
      <Route
        path="/m"
        element={
          <PrivateRoute>
            <MobileLayout />
          </PrivateRoute>
        }
      >
        <Route index element={<Navigate to="/m/luqun-repair" replace />} />
        <Route path="luqun-repair" element={
          <PermissionGuard permissionKey="luqun_repair_view">
            <MobileLuqunRepairDashboard />
          </PermissionGuard>
        } />
        {/* 稽核檢查（2026-09-20）：沿用桌面 permission key，不新增任何 key */}
        <Route path="audit-check" element={
          <PermissionGuard permissionKey="audit_check_view">
            <MobileAuditCheckList />
          </PermissionGuard>
        } />
        <Route path="audit-check/:id" element={
          <PermissionGuard permissionKey="audit_check_view">
            <MobileAuditCheckSheet />
          </PermissionGuard>
        } />
        {/* 庫存領用（2026-11-17，Phase 4b）：沿用桌面 permission key；料號 QR 標籤掃描後開這頁 */}
        <Route path="stock/issue" element={
          <PermissionGuard permissionKey="stock_issue_create" anyOf={['stock_issue_create', 'stock_issue_post']}>
            <MobileStockIssue />
          </PermissionGuard>
        } />
        {/* 手機分支內走錯路徑 → 回手機首頁，不要掉回桌面版 */}
        <Route path="*" element={<Navigate to="/m" replace />} />
      </Route>

      {/* Protected — all inside MainLayout */}
      <Route
        path="/"
        element={
          <PrivateRoute>
            <MainLayout />
          </PrivateRoute>
        }
      >
        <Route index element={<HomeRedirect />} />
        <Route path="dashboard" element={<DashboardPage />} />

        {/* ── ◆ 決策駕駛艙（高階主管決策入口，整合三大模組精華）────────── */}
        <Route path="decision-cockpit" element={
          <PermissionGuard permissionKey="decision_cockpit_view">
            <DecisionCockpitPage />
          </PermissionGuard>
        } />

        {/* ── 知識庫（LLM Wiki）─────────────────────────────────── */}
        {/* 線上需求單（2026-12-24） */}
        <Route path="requirement-requests" element={
          <PermissionGuard permissionKey="requirement_request_use" anyOf={['requirement_request_use', 'dev_log_manage']}>
            <RequirementRequestsPage />
          </PermissionGuard>
        } />
        <Route path="requirement-requests/new" element={
          <PermissionGuard permissionKey="requirement_request_use" anyOf={['requirement_request_use', 'dev_log_manage']}>
            <RequirementRequestForm />
          </PermissionGuard>
        } />
        <Route path="requirement-requests/:id/edit" element={
          <PermissionGuard permissionKey="requirement_request_use" anyOf={['requirement_request_use', 'dev_log_manage']}>
            <RequirementRequestForm />
          </PermissionGuard>
        } />
        <Route path="wiki" element={
          <PermissionGuard permissionKey="wiki_view">
            <WikiPage />
          </PermissionGuard>
        } />

        {/* ── AI 工單查詢助理 ───────────────────────────────────────── */}
        <Route path="ai-assistant" element={<AIAssistantPage />} />

        {/* ── 行事曆 ────────────────────────────────────────────────── */}
        <Route path="calendar" element={<CalendarPage />} />

        {/* ── 影音教學（本地模組，不對接 Ragic）────────────────────────── */}
        <Route path="tutorial-videos" element={
          <PermissionGuard permissionKey="tutorial_videos_view">
            <TutorialVideosPage />
          </PermissionGuard>
        } />

        {/* ── 舊路由相容（2026-08-14 班表拆分前的 /schedule/*）──────────
            班表已搬到 /hotel/schedule 與 /mall/schedule，舊書籤一律導到飯店班表。
            確認沒有人再用舊網址之後，這段可以移除。 */}
        <Route path="schedule/*" element={<Navigate to="/hotel/schedule" replace />} />

        {/* ── 飯店 Dashboard PPT 匯出設定（一階，全公司共用）────────── */}
        <Route path="ppt-export" element={
          <PermissionGuard permissionKey="hotel_overview_ppt_config">
            <HotelPptExportPage />
          </PermissionGuard>
        } />

        {/* ── 飯店管理 ──────────────────────────────────────────────── */}
        <Route path="hotel">
          <Route path="overview"                element={<HotelMgmtDashboardPage />} />
          <Route path="room-maintenance"        element={<RoomMaintenancePage />} />
          <Route path="room-maintenance-detail" element={<RoomMaintenanceDetailPage />} />
          <Route path="periodic-maintenance"             element={<PeriodicMaintenancePage />} />
          <Route path="periodic-maintenance/:batchId"    element={<PeriodicMaintenanceDetailPage />} />
          {/* 2026-07-14：hotel_routine_pm 安全下線，路由停用（頁面檔案未刪，可復原） */}
          {/* <Route path="routine-maintenance"              element={<HotelRoutineMaintenancePage />} /> */}
          <Route path="ihg-room-maintenance"    element={<IHGRoomMaintenancePage />} />
          <Route path="daily-inspection"        element={<HotelDailyInspectionDashboard />} />
          <Route path="daily-meter-readings"    element={<HotelMeterReadingsDashboard />} />
          <Route path="other-tasks"             element={<OtherTasksPage />} />
          <Route path="calendar"               element={<HotelCalendarPage />} />
          {/* ── 飯店班表（本地 SQLite 模組，不對接 Ragic）─────────────── */}
          <Route path="schedule">
            <Route index element={<ScheduleOverviewPage />} />
            <Route path="calendar"    element={<ScheduleCalendarPage />} />
            <Route path="import"      element={<ScheduleImportPage />} />
            <Route path="staff"       element={<ScheduleStaffPage />} />
            <Route path="shifts"      element={<ScheduleShiftsPage />} />
            <Route path="departments" element={<ScheduleDepartmentsPage />} />
            <Route path="manual"      element={<ScheduleManualPage />} />
          </Route>
        </Route>

        {/* ── 商場管理 ──────────────────────────────────────────────── */}
        <Route path="mall">
          <Route path="overview"                      element={<MallMgmtDashboardPage />} />
          <Route path="dashboard"                     element={<MallDashboardPage />} />
          <Route path="periodic-maintenance"                    element={<MallPeriodicMaintenancePage />} />
          <Route path="periodic-maintenance/:batchId"          element={<MallPeriodicMaintenanceDetailPage />} />
          <Route path="full-building-maintenance"              element={<FullBuildingMaintenancePage />} />
          <Route path="full-building-maintenance/:batchId"     element={<FullBuildingMaintenanceDetailPage />} />
          <Route path="b4f-inspection"                element={<B4FInspectionPage />} />
          <Route path="b4f-inspection/:batchId"       element={<B4FInspectionDetailPage />} />
          <Route path="rf-inspection"                 element={<RFInspectionPage />} />
          <Route path="rf-inspection/:batchId"        element={<RFInspectionDetailPage />} />
          <Route path="b2f-inspection"                element={<B2FInspectionPage />} />
          <Route path="b2f-inspection/:batchId"       element={<B2FInspectionDetailPage />} />
          <Route path="b1f-inspection"                element={<B1FInspectionPage />} />
          <Route path="b1f-inspection/:batchId"       element={<B1FInspectionDetailPage />} />
          <Route path="b1b4-inspection"               element={<B1B4InspectionPage />} />
          <Route path="b1b4-inspection/:batchId"      element={<B1B4InspectionDetailPage />} />
          {/* 主管交辦／緊急事件共用同一元件（飯店/商場雙入口） */}
          <Route path="other-tasks"             element={<OtherTasksPage />} />
          <Route path="calendar"               element={<MallCalendarPage />} />
          {/* ── 商場班表（本地 SQLite 模組，不對接 Ragic）─────────────── */}
          <Route path="schedule">
            <Route index element={<MallScheduleOverviewPage />} />
            <Route path="calendar"    element={<MallScheduleCalendarPage />} />
            <Route path="import"      element={<MallScheduleImportPage />} />
            <Route path="staff"       element={<MallScheduleStaffPage />} />
            <Route path="shifts"      element={<MallScheduleShiftsPage />} />
            <Route path="departments" element={<MallScheduleDepartmentsPage />} />
            <Route path="manual"      element={<MallScheduleManualPage />} />
          </Route>
        </Route>

        {/* ── 核准請購單月報表 ──────────────────────────────────────────── */}
        <Route path="purchase-report">
          <Route
            path="monthly"
            element={
              <PermissionGuard permissionKey="purchase_report_view">
                <PurchaseReportPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="monthly" replace />} />
        </Route>

        {/* ── 核准請款單月報表 ──────────────────────────────────────────── */}
        <Route path="claim-report">
          <Route
            path="monthly"
            element={
              <PermissionGuard permissionKey="claim_report_view">
                <ClaimReportPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="monthly" replace />} />
        </Route>

        {/* ── 日曜核准請購單月報表 ──────────────────────────────────────── */}
        <Route path="nichiyo-purchase-report">
          <Route
            path="monthly"
            element={
              <PermissionGuard permissionKey="nichiyo_purchase.view">
                <NichiyoPurchaseReportPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="monthly" replace />} />
        </Route>

        {/* ── 日曜核准請款單月報表 ──────────────────────────────────────── */}
        <Route path="nichiyo-claim-report">
          <Route
            path="monthly"
            element={
              <PermissionGuard permissionKey="nichiyo_claim.view">
                <NichiyoClaimReportPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="monthly" replace />} />
        </Route>

        {/* ── 台中核准請購單月報表（2026-09-16）──────────────────────────── */}
        <Route path="taichung-purchase-report">
          <Route
            path="monthly"
            element={
              <PermissionGuard permissionKey="taichung_purchase_report_view">
                <TaichungPurchaseReportPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="monthly" replace />} />
        </Route>

        {/* ── 台中核准請款單月報表（2026-09-16）──────────────────────────── */}
        <Route path="taichung-claim-report">
          <Route
            path="monthly"
            element={
              <PermissionGuard permissionKey="taichung_claim_report_view">
                <TaichungClaimReportPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="monthly" replace />} />
        </Route>

        {/* ── 商場與飯店水電管理（2026-11-29，docs/SPEC_utility_billing.md）── */}
        <Route path="utility">
          <Route
            path="dashboard"
            element={
              <PermissionGuard permissionKey="utility_view" anyOf={['utility_view', 'utility_read_entry', 'utility_bill_entry', 'utility_close', 'utility_admin']}>
                <UtilityDashboardPage />
              </PermissionGuard>
            }
          />
          <Route
            path="readings"
            element={
              <PermissionGuard permissionKey="utility_read_entry" anyOf={['utility_read_entry', 'utility_view']}>
                <UtilityReadingsPage />
              </PermissionGuard>
            }
          />
          <Route
            path="bills"
            element={
              <PermissionGuard permissionKey="utility_bill_entry" anyOf={['utility_bill_entry', 'utility_view']}>
                <UtilityBillsPage />
              </PermissionGuard>
            }
          />
          <Route
            path="close"
            element={
              <PermissionGuard permissionKey="utility_close" anyOf={['utility_close', 'utility_view']}>
                <UtilityClosePage />
              </PermissionGuard>
            }
          />
          <Route
            path="reports"
            element={
              <PermissionGuard permissionKey="utility_view" anyOf={['utility_view', 'utility_read_entry', 'utility_bill_entry', 'utility_close', 'utility_admin']}>
                <UtilityReportsPage />
              </PermissionGuard>
            }
          />
          <Route
            path="esg"
            element={
              <PermissionGuard permissionKey="utility_view" anyOf={['utility_view', 'utility_read_entry', 'utility_bill_entry', 'utility_close', 'utility_admin']}>
                <UtilityEsgPage />
              </PermissionGuard>
            }
          />
          <Route
            path="verify"
            element={
              <PermissionGuard permissionKey="utility_view" anyOf={['utility_view', 'utility_read_entry', 'utility_bill_entry', 'utility_close', 'utility_admin']}>
                <UtilityVerifyPage />
              </PermissionGuard>
            }
          />
          <Route
            path="settings"
            element={
              <PermissionGuard permissionKey="utility_admin" anyOf={['utility_admin']}>
                <UtilitySettingsPage />
              </PermissionGuard>
            }
          />
          <Route
            path="manual"
            element={
              <PermissionGuard permissionKey="utility_view" anyOf={['utility_view', 'utility_read_entry', 'utility_bill_entry', 'utility_close', 'utility_admin']}>
                <UtilityManualPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="dashboard" replace />} />
        </Route>

        {/* ── 庫存管理（2026-11-17，docs/SPEC_stock_management.md）──────────── */}
        <Route path="stock">
          <Route
            path="balance"
            element={
              <PermissionGuard permissionKey="stock_balance_view">
                <StockBalancePage />
              </PermissionGuard>
            }
          />
          <Route
            path="receipts"
            element={
              <PermissionGuard permissionKey="stock_receipt_view" anyOf={['stock_receipt_view', 'stock_receipt_confirm']}>
                <StockReceiptsPage />
              </PermissionGuard>
            }
          />
          <Route
            path="issues"
            element={
              <PermissionGuard permissionKey="stock_issue_create" anyOf={['stock_issue_create', 'stock_issue_approve', 'stock_issue_post']}>
                <StockIssuesPage />
              </PermissionGuard>
            }
          />
          <Route
            path="counts"
            element={
              <PermissionGuard permissionKey="stock_count_execute" anyOf={['stock_count_execute', 'stock_count_review']}>
                <StockCountsPage />
              </PermissionGuard>
            }
          />
          <Route
            path="monthly-report"
            element={
              <PermissionGuard permissionKey="stock_balance_view">
                <StockMonthlyReportPage />
              </PermissionGuard>
            }
          />
          <Route
            path="settings"
            element={
              <PermissionGuard permissionKey="stock_settings_manage" anyOf={['stock_settings_manage', 'stock_opening_manage', 'stock_period_close']}>
                <StockSettingsPage />
              </PermissionGuard>
            }
          />
          {/* Dashboard（2026-11-17）：任一庫存權限都能看（SPEC §12.1） */}
          <Route
            path="dashboard"
            element={
              <PermissionGuard permissionKey="stock_balance_view" anyOf={['stock_balance_view', 'stock_settings_manage', 'stock_opening_manage', 'stock_receipt_view', 'stock_receipt_confirm', 'stock_issue_create', 'stock_issue_approve', 'stock_issue_post', 'stock_count_execute', 'stock_count_review', 'stock_period_close']}>
                <StockDashboardPage />
              </PermissionGuard>
            }
          />
          {/* 使用須知（2026-11-17）：任一庫存權限都能看 */}
          <Route
            path="manual"
            element={
              <PermissionGuard permissionKey="stock_balance_view" anyOf={['stock_balance_view', 'stock_settings_manage', 'stock_opening_manage', 'stock_receipt_view', 'stock_receipt_confirm', 'stock_issue_create', 'stock_issue_approve', 'stock_issue_post', 'stock_count_execute', 'stock_count_review', 'stock_period_close']}>
                <StockManualPage />
              </PermissionGuard>
            }
          />
          {/* Phase 1 曾放在 /stock/ragic-forms，2026-11-17 搬到系統設定 */}
          <Route path="ragic-forms" element={<Navigate to="/settings/ragic-forms" replace />} />
          <Route index element={<Navigate to="balance" replace />} />
        </Route>

        {/* ── 退件統計（2026-11-02）──────────────────────────────────────── */}
        <Route path="return-reject-stats">
          <Route
            path="records"
            element={
              <PermissionGuard permissionKey="return_reject_stats_view">
                <ReturnRejectStatsPage />
              </PermissionGuard>
            }
          />
          <Route
            path="dashboard"
            element={
              <PermissionGuard permissionKey="return_reject_stats_view">
                <ReturnDashboardPage />
              </PermissionGuard>
            }
          />
          <Route index element={<Navigate to="records" replace />} />
        </Route>

        {/* ── 預算管理 ──────────────────────────────────────────────────── */}
        <Route path="budget">
          <Route path="dashboard"                element={<BudgetDashboardPage />} />
          <Route path="plans"                    element={<BudgetPlansPage />} />
          <Route path="plans/:planId"            element={<BudgetPlanDetailPage />} />
          <Route path="transactions"             element={<BudgetTransactionsPage />} />
          <Route path="reports/budget-vs-actual" element={<BudgetVsActualPage />} />
          <Route path="masters/departments"      element={<BudgetDepartmentsPage />} />
          <Route path="masters/account-codes"    element={<BudgetAccountCodesPage />} />
          <Route path="masters/budget-items"     element={<BudgetItemsPage />} />
          <Route path="mappings"                 element={<BudgetMappingsPage />} />
        </Route>

        {/* ── 週期採購（獨立資料庫，2026-07-11 拿掉批次，改用 cycle+period_label）── */}
        <Route path="cycle-purchase">
          <Route path="dashboard"                element={<CpDashboardPage />} />
          <Route path="items"                    element={<CpItemsPage />} />
          <Route path="cycles"                   element={<CpCyclesPage />} />
          <Route path="masters/vendors"          element={<CpVendorsPage />} />
          <Route path="masters/categories"       element={<CpCategoriesPage />} />
          <Route path="masters/departments"      element={<CpDepartmentsPage />} />
          <Route path="masters/cost-centers"     element={<CpCostCentersPage />} />
          <Route path="masters/account-codes"    element={<CpAccountCodesPage />} />
          <Route path="requests"                 element={<CpRequestsPage />} />
          <Route path="requests/:id"             element={<CpRequestDetailPage />} />
          <Route path="summary"                  element={<CpSummaryPage />} />
          <Route path="pos"                      element={<CpPOsPage />} />
          <Route path="pos/:id"                  element={<CpPODetailPage />} />
          <Route path="receiving"                 element={<CpReceivingListPage />} />
          <Route path="receiving/:id"              element={<CpReceivingDetailPage />} />
          <Route path="receiving-report"           element={<CpReceivingReportPage />} />
          <Route path="payments"                      element={<CpPaymentListPage />} />
          <Route path="payments/:id"                  element={<CpPaymentDetailPage />} />
          <Route path="audit-log"                     element={<CpAuditLogPage />} />
          {/* 使用手冊為靜態內容，開放給所有週採使用者（選單用 permissionKeys OR
              涵蓋全部 8 個週採權限）；與本區塊其他路由一致不加 PermissionGuard。 */}
          <Route path="manual"                        element={<CpManualPage />} />
        </Route>

        {/* ── 合約管理 ──────────────────────────────────────────────────── */}
        {/* ── 稽核檢查（財#3 系統建置稽核，2026-09-20 新增）────────────── */}
        <Route path="action-plan" element={<ActionPlanPage />} />
        <Route path="audit-check" element={
          <PermissionGuard permissionKey="audit_check_view">
            <Outlet />
          </PermissionGuard>
        }>
          <Route index element={<AuditCheckPeriodsPage />} />
          <Route path="sheets/:id" element={<AuditSheetEditorPage />} />
          {/* KPO 稽核（財#1 稽核系統建構，2026-10-10 新增） */}
          <Route path="kpo" element={<AuditKpoIndexPage />} />
          <Route path="kpo/periods/:id" element={<AuditKpoPeriodEditorPage />} />
          <Route path="kpo/statistics" element={<AuditKpoStatisticsPage />} />
          <Route path="kpo/items" element={
            <PermissionGuard permissionKey="audit_check_admin">
              <AuditKpoItemsMasterPage />
            </PermissionGuard>
          } />
          <Route path="dashboard" element={<AuditOverviewDashboardPage />} />
          <Route path="statistics" element={<AuditStatisticsPage />} />
          <Route path="score" element={
            <PermissionGuard permissionKey="audit_check_score_view">
              <AuditScorePage />
            </PermissionGuard>
          } />
          <Route path="masters/items" element={
            <PermissionGuard permissionKey="audit_check_admin">
              <AuditItemsMasterPage />
            </PermissionGuard>
          } />
          <Route path="settings/result-types" element={
            <PermissionGuard permissionKey="audit_check_admin">
              <AuditResultTypesPage />
            </PermissionGuard>
          } />
        </Route>

        <Route path="contract" element={
          <PermissionGuard permissionKey="contract_view">
            <Outlet />
          </PermissionGuard>
        }>
          <Route index element={<ContractPage />} />
          <Route path="dashboard" element={<ContractDashboardPage />} />
          <Route path="expiring" element={
            <PermissionGuard permissionKey="contract_expiring_view">
              <ContractExpiringPage />
            </PermissionGuard>
          } />
          <Route path="claims" element={
            <PermissionGuard permissionKey="contract_claims_view">
              <ContractClaimsPage />
            </PermissionGuard>
          } />
          {/* 2026-07-21：「續約申請」路由已隱藏（改為「原合約複製續約」，見合約明細
              Drawer 的「上下層級」TAB）。ContractRenewalsPage 與後端端點保留未刪。 */}
          <Route path="calendar" element={
            <PermissionGuard permissionKey="contract_view">
              <ContractCalendarPage />
            </PermissionGuard>
          } />
          <Route path="compare" element={
            <PermissionGuard permissionKey="contract_view">
              <ContractComparePage />
            </PermissionGuard>
          } />
          <Route path="import" element={
            <PermissionGuard permissionKey="contract_create_edit">
              <ContractImportPage />
            </PermissionGuard>
          } />
          <Route path="vendors" element={<VendorsPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="manual" element={<ContractManualPage />} />
        </Route>

        {/* ── 商場工務報修 ──────────────────────────────────────────────── */}
        {/* 2026-08-19：補上 PermissionGuard。原本此路由未設 guard，側邊欄雖已依
            permissionKey 隱藏，但直接輸入網址仍可進入。guard 使用與 MainLayout
            選單相同的 key，因此看得到選單的人存取權完全不變。 */}
        <Route path="luqun-repair">
          <Route path="dashboard" element={
            <PermissionGuard permissionKey="luqun_repair_view">
              <LuqunRepairPage />
            </PermissionGuard>
          } />
          <Route index element={
            <PermissionGuard permissionKey="luqun_repair_view">
              <LuqunRepairPage />
            </PermissionGuard>
          } />
        </Route>

        {/* ── 大直工務部 ────────────────────────────────────────────────── */}
        <Route path="dazhi-repair">
          <Route path="dashboard" element={<DazhiRepairPage />} />
          <Route index            element={<DazhiRepairPage />} />
        </Route>

        {/* ── ★工項類別分析（商場+大直共用）────────────────────────────── */}
        <Route path="work-category-analysis" element={<WorkCategoryAnalysisPage />} />

        {/* ── ◆ 董事長簡報 Dashboard（新功能，獨立路由）─────────────────── */}
        <Route path="exec-dashboard" element={<ExecDashboardPage />} />

        {/* ── 集團工務決策駕駛艙（工務決策視角，獨立路由）─────────────────── */}
        <Route path="exec-work-dashboard" element={
          <PermissionGuard permissionKey="exec_work_dashboard_view">
            <ExecWorkDashboardPage />
          </PermissionGuard>
        } />

        {/* ── 戰情 KPI（War Room；另受 WAR_ROOM_ALLOWED_EMAILS 白名單，頁面內自行檢查）── */}
        <Route path="war-room" element={
          <PermissionGuard permissionKey="war_room_view">
            <WarRoomPage />
          </PermissionGuard>
        } />

        {/* ── 戰情KPI v2（2026-11-25 新增；獨立頁面，資料共用 /war-room/*，不寄信）── */}
        <Route path="war-room-v2" element={
          <PermissionGuard permissionKey="war_room_v2_view">
            <WarRoomV2Page />
          </PermissionGuard>
        } />

        {/* ── 春大直商場工務巡檢 ────────────────────────────────────── */}
        <Route path="mall-facility-inspection">
          <Route path="dashboard"  element={<MallFacilityInspectionDashboard />} />
          <Route path="4f"         element={<MallFacilityInspection4F />} />
          <Route path="3f"         element={<MallFacilityInspection3F />} />
          <Route path="1f-3f"      element={<MallFacilityInspection1F3F />} />
          <Route path="1f"         element={<MallFacilityInspection1F />} />
          <Route path="b1f-b4f"    element={<MallFacilityInspectionB1FB4F />} />
        </Route>

        {/* ── 商場／全棟週期巡檢（2026-12-25）─────────────────────────── */}
        <Route path="mall-periodic-inspection/dashboard" element={
          <PermissionGuard permissionKey="mall_periodic_inspection_view">
            <PeriodicInspectionPage key="mall" site="mall" />
          </PermissionGuard>
        } />
        <Route path="full-building-periodic-inspection/dashboard" element={
          <PermissionGuard permissionKey="mall_full_building_periodic_inspection_view">
            <PeriodicInspectionPage key="full" site="full" />
          </PermissionGuard>
        } />

        {/* ── 整棟巡檢 ──────────────────────────────────────────────── */}
        <Route path="full-building-inspection">
          <Route path="dashboard"  element={<FullBuildingInspectionDashboard />} />
          <Route path="rf"         element={<FullBuildingInspectionRF />} />
          <Route path="b4f"        element={<FullBuildingInspectionB4F />} />
          <Route path="b2f"        element={<FullBuildingInspectionB2F />} />
          <Route path="b1f"        element={<FullBuildingInspectionB1F />} />
          <Route path="b1b4"       element={<FullBuildingInspectionB1B4 />} />
        </Route>

        {/* ── 保全管理 ──────────────────────────────────────────────── */}
        <Route path="security">
          <Route path="dashboard"                      element={<SecurityDashboardPage />} />
          <Route path="patrol/:sheetKey"               element={<SecurityPatrolPage />} />
          <Route path="patrol/:sheetKey/:batchId"      element={<SecurityPatrolDetailPage />} />
        </Route>

        {/* ── 倉庫管理 ──────────────────────────────────────────────── */}
        <Route path="warehouse">
          <Route path="inventory" element={<InventoryPage />} />
        </Route>

        {/* ── 簽核管理 ──────────────────────────────────────────────── */}
        <Route path="approvals">
          <Route path="list"  element={<ApprovalListPage />} />
          <Route path="new"   element={<ApprovalNewPage />} />
          <Route path=":id"   element={<ApprovalDetailPage />} />
        </Route>

        {/* ── 公告牆 ────────────────────────────────────────────────── */}
        <Route path="memos">
          <Route path="list" element={<MemoListPage />} />
          <Route path="new"  element={<MemoNewPage />} />
          <Route path=":id"  element={<MemoDetailPage />} />
        </Route>

        {/* ── 系統設定（僅限 system_admin + 各頁細粒度 permission）────────── */}
        <Route
          path="settings"
          element={<SettingsGuard><Outlet /></SettingsGuard>}
        >
          <Route path="basic" element={
            <PermissionGuard permissionKey="system_admin_only">
              <BasicSettingsPage />
            </PermissionGuard>
          } />
          <Route path="users" element={
            <PermissionGuard permissionKey="settings_users_manage">
              <UsersPage />
            </PermissionGuard>
          } />
          <Route path="roles" element={
            <PermissionGuard permissionKey="settings_roles_manage">
              <RolesPage />
            </PermissionGuard>
          } />
          <Route path="ragic-connections" element={
            <PermissionGuard permissionKey="settings_ragic_manage">
              <RagicConnectionsPage />
            </PermissionGuard>
          } />
          <Route path="ragic-app-directory" element={
            <PermissionGuard permissionKey="settings_ragic_manage">
              <RagicAppDirectoryPage />
            </PermissionGuard>
          } />
          <Route path="ragic-forms" element={
            <PermissionGuard permissionKey="settings_ragic_forms_view" anyOf={['settings_ragic_forms_view', 'settings_ragic_forms_manage']}>
              <RagicFormsPage />
            </PermissionGuard>
          } />
          <Route path="company-departments" element={
            <PermissionGuard permissionKey="settings_departments_manage">
              <CompanyDepartmentsPage />
            </PermissionGuard>
          } />
          <Route path="menu-config" element={
            <PermissionGuard permissionKey="settings_menu_manage">
              <MenuConfigPage />
            </PermissionGuard>
          } />
          <Route path="static-pages" element={
            <PermissionGuard permissionKey="settings_menu_manage">
              <StaticPagesPage />
            </PermissionGuard>
          } />
          <Route path="employee-manual-export" element={
            <EmployeeManualExportPage />
          } />
          <Route path="ragic-field-audit" element={
            <PermissionGuard permissionKey="ragic_field_audit_view">
              <RagicFieldAuditPage />
            </PermissionGuard>
          } />
          <Route path="dev-stats" element={
            <PermissionGuard permissionKey="dev_log_view">
              <DevStatsPage />
            </PermissionGuard>
          } />
          <Route path="repair-unfinished-report" element={
            <PermissionGuard permissionKey="repair_unfinished_report_view">
              <RepairUnfinishedReportPage />
            </PermissionGuard>
          } />
          <Route path="knowledge-graph" element={
            <PermissionGuard permissionKey="system_admin_only">
              <KnowledgeGraphPage />
            </PermissionGuard>
          } />
          <Route path="usage-monitor" element={
            <PermissionGuard permissionKey="system_admin_only">
              <UsageMonitorPage />
            </PermissionGuard>
          } />
          <Route path="sql-console" element={
            <PermissionGuard permissionKey="system_admin_only">
              <SqlConsolePage />
            </PermissionGuard>
          } />
          <Route path="tech-tutorial" element={
            <PermissionGuard permissionKey="system_admin_only">
              <TechTutorialPage />
            </PermissionGuard>
          } />
          <Route path="tech-tutorial/:lessonId" element={
            <PermissionGuard permissionKey="system_admin_only">
              <TechTutorialPage />
            </PermissionGuard>
          } />
          <Route path="erd" element={
            <PermissionGuard permissionKey="system_admin_only">
              <DbErdPage />
            </PermissionGuard>
          } />
        </Route>

        {/* 自訂選單佔位頁（custom_* key 點擊時導向此處）*/}
        <Route path="data-preparing" element={<DataPreparingPage />} />

        {/* Catch-all */}
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  )
}
