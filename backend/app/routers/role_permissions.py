"""
角色權限管理 Router
GET  /api/v1/role-permissions/{role_id}   取得角色的 permission_key 清單
PUT  /api/v1/role-permissions/{role_id}   覆寫角色的 permission_key 清單
GET  /api/v1/role-permissions/keys        取得系統所有已知的 permission_key 定義

需具備 settings_roles_manage 權限（system_admin 透過萬用符 * 自動通過）。

── 2026-08-12 權限收斂改版 ───────────────────────────────────────────────────
原本三支端點都是 Depends(is_system_admin)（角色檢查），導致「能管角色」與
「能看所有模組」被綁死成同一件事：要讓某人幫忙建帳號派角色，就只能給他
system_admin，於是 Opera／金旭／即時營運的營收資料也一併送出去。

改為吃 settings_roles_manage 之後，可以建立「不含營運分析權限、但能管角色」
的角色。為了防止提權，另外加上兩條通則：

  1. GET /keys 只回傳「呼叫者自己擁有的」permission key
     → 沒有 opera_* 的人，權限設定畫面上根本不會出現「營運分析」那一組
  2. PUT 不得授予呼叫者自己沒有的 key（不能給出自己沒有的東西）
     → 就算直接打 API 也無法把 opera_* 勾給自己

⚠️ PUT 是「完全取代」語意（先 delete 再 insert）。若呼叫者看不到某些 key，
   那些 key 不會出現在他送上來的 payload 裡，因此必須**保留角色原有的、
   呼叫者無權管理的 key**，否則他隨手存一次就會把那些授權洗掉，而且沒有
   任何錯誤訊息。這是本次改動最容易踩到的坑。
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional

from app.core.database import get_db
from app.dependencies import get_current_user, get_user_permissions, require_permission, is_system_admin
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User

router = APIRouter()

# 管理角色權限所需的 permission key
_MANAGE = require_permission("settings_roles_manage")


def _manageable_keys(user: User, db: Session) -> tuple[set[str], bool]:
    """
    回傳 (呼叫者可管理的 permission_key 集合, 是否為萬用符持有者)。

    - system_admin（permissions=["*"]）→ 可管理全部
    - 其他人 → 只能管理自己已擁有的 key（不能給出自己沒有的東西）
    """
    perms = set(get_user_permissions(user.id, db))
    if "*" in perms:
        return {d["key"] for d in PERMISSION_DEFINITIONS}, True
    return perms & {d["key"] for d in PERMISSION_DEFINITIONS}, False


PERMISSION_DEFINITIONS = [
    {"key": "decision_cockpit_view",      "label": "決策駕駛艙",         "group": "決策駕駛艙"},
    {"key": "exec_dashboard_view",        "label": "高階主管 Dashboard",  "group": "高階主管 Dashboard"},
    {"key": "exec_work_dashboard_view",   "label": "集團決策 Dashboard",  "group": "集團決策 Dashboard"},
    # 2026-10-10 戰情 KPI：另受 .env WAR_ROOM_ALLOWED_EMAILS 白名單限制（CLAUDE.md §11.7），需明確指派
    # 2026-10-12 一階選單每個項目各自獨立成群組（V 限系統管理員以群組為單位，原「一階選單」勾 V 會整批鎖掉）
    {"key": "war_room_view",              "label": "戰情 KPI",            "group": "戰情 KPI"},
    # 2026-11-25 戰情KPI v2：獨立一階（/war-room-v2），資料共用 /war-room/*，不寄信；仍受 WAR_ROOM_ALLOWED_EMAILS 白名單
    {"key": "war_room_v2_view",           "label": "戰情KPI v2",          "group": "戰情KPI v2"},
    {"key": "work_category_analysis_view","label": "工項類別分析",        "group": "工項類別分析"},
    {"key": "calendar_view",              "label": "行事曆",             "group": "行事曆"},
    {"key": "tutorial_videos_view",       "label": "影音教學：查看",      "group": "影音教學"},
    {"key": "tutorial_videos_manage",     "label": "影音教學：上傳/管理", "group": "影音教學"},
    # 2026-08-11 新增：/wiki 原本在 MainLayout.menuItems 沒有 permissionKey，
    # 而 filterMenuByPermissions 的規則是「沒設 = 公開」，導致知識庫對所有角色顯示。
    {"key": "wiki_view",                  "label": "知識庫",             "group": "知識庫"},
    # 2026-12-24 線上需求單：填寫與查看自己的單；查看全部與回覆另需 dev_log_manage
    {"key": "requirement_request_use",    "label": "線上需求單",         "group": "線上需求單"},
    {"key": "settings_users_manage",    "label": "人員管理",   "group": "系統設定"},
    # 2026-11-10：刪除使用者獨立成權限，由角色管理指派（非敏感權限）
    {"key": "settings_users_delete",    "label": "人員刪除",   "group": "系統設定"},
    {"key": "settings_roles_manage",    "label": "角色管理",   "group": "系統設定"},
    {"key": "settings_menu_manage",     "label": "選單管理",   "group": "系統設定"},
    {"key": "settings_ragic_manage",    "label": "Ragic 設定", "group": "系統設定"},
    {"key": "settings_departments_manage", "label": "公司/部門管理", "group": "系統設定"},
    # 2026-11-17：Ragic 請購／採購／請款表單關聯（原 Phase 1 放在庫存管理，同日搬到系統設定）
    {"key": "settings_ragic_forms_view",   "label": "Ragic 表單關聯", "group": "系統設定"},
    {"key": "settings_ragic_forms_manage", "label": "Ragic 表單關聯：編輯", "group": "系統設定"},
    {"key": "hotel_view",                        "label": "飯店模組",         "group": "飯店管理"},
    {"key": "hotel_room_maintenance_view",        "label": "客房保養",         "group": "飯店管理"},
    {"key": "hotel_periodic_maintenance_view",    "label": "飯店週期保養",     "group": "飯店管理"},
    {"key": "hotel_ihg_room_maintenance_view",    "label": "IHG 客房保養",     "group": "飯店管理"},
    {"key": "hotel_daily_inspection_view",        "label": "飯店每日巡檢",     "group": "飯店管理"},
    # 2026-11-10 飯店每日巡檢「樓層巡檢圖」編輯點位（需明確指派，不進 portal_general 預設清單）
    {"key": "hotel_daily_inspection_floor_map_edit", "label": "飯店每日巡檢：樓層巡檢圖－編輯點位", "group": "飯店管理"},
    {"key": "hotel_periodic_maintenance_floor_map_edit", "label": "飯店週期保養：樓層巡檢圖－編輯點位", "group": "飯店管理"},
    # 2026-11-10 飯店每日巡檢頁籤名稱在頁面上直接修改（需明確指派）
    {"key": "hotel_daily_inspection_tab_label_edit", "label": "飯店每日巡檢：編輯頁籤名稱", "group": "飯店管理"},
    {"key": "hotel_meter_readings_view",          "label": "每日數值登錄表",   "group": "飯店管理"},
    {"key": "hotel_other_tasks_view",             "label": "主管交辦／緊急事件","group": "飯店管理"},
    # 2026-07-14：hotel_routine_pm 安全下線（與 hotel_periodic_maintenance_view 重複，
    # 使用者確認後者為正式模組），從權限管理清單移除，路由已同步停用。
    # {"key": "hotel_routine_pm_view",              "label": "飯店例行維護",      "group": "飯店管理"},
    {"key": "hotel_calendar_view",                "label": "飯店行事曆",         "group": "飯店管理"},
    # 2026-08-14：班表拆分為飯店／商場兩套獨立模組，原 schedule_* 三個 key 已停用，
    # 轉換腳本見 docs/migrate_schedule_permissions.py（部署前必須先執行）。
    {"key": "hotel_schedule_view",                "label": "飯店班表",           "group": "飯店管理"},
    {"key": "hotel_schedule_manage",              "label": "飯店班表：匯入/編輯", "group": "飯店管理"},
    {"key": "hotel_schedule_admin",               "label": "飯店班表：人員/班別", "group": "飯店管理"},
    {"key": "mall_view",                          "label": "商場模組",          "group": "商場管理"},
    {"key": "mall_overview_view",                 "label": "商場管理 Dashboard","group": "商場管理"},
    {"key": "mall_dashboard_view",                "label": "商場例行維護統計",  "group": "商場管理"},
    {"key": "mall_periodic_maintenance_view",      "label": "商場週期保養",      "group": "商場管理"},
    {"key": "mall_full_building_maintenance_view", "label": "全棟例行維護",      "group": "商場管理"},
    {"key": "mall_facility_inspection_view",       "label": "商場工務巡檢",      "group": "商場管理"},
    {"key": "mall_full_building_inspection_view",  "label": "整棟巡檢",          "group": "商場管理"},
    {"key": "mall_periodic_inspection_view",       "label": "商場週期巡檢",      "group": "商場管理"},
    {"key": "mall_full_building_periodic_inspection_view", "label": "全棟週期巡檢", "group": "商場管理"},
    {"key": "mall_other_tasks_view",               "label": "主管交辦／緊急事件","group": "商場管理"},
    {"key": "mall_calendar_view",                  "label": "商場行事曆",         "group": "商場管理"},
    {"key": "mall_schedule_view",                  "label": "商場班表",           "group": "商場管理"},
    {"key": "mall_schedule_manage",                "label": "商場班表：匯入/編輯", "group": "商場管理"},
    {"key": "mall_schedule_admin",                 "label": "商場班表：人員/班別", "group": "商場管理"},
    # 樓層巡檢圖（2026-10-04，CLAUDE.md §12）：檢視沿用各模組既有 view key；編輯點位需明確指派，
    # 不包進 portal_general 預設清單。非路由權限（不在 navLabels）。
    # ⚠️ mall_floor_map_edit 是 v2.10.107 已上線的 key，不改名（DEV_SPEC §10 #6 唯一例外）；
    #    其餘模組一律 '{view key 去掉 _view}_floor_map_edit'。
    {"key": "mall_floor_map_edit",                 "label": "商場工務巡檢：樓層巡檢圖－編輯點位", "group": "商場管理"},
    {"key": "mall_full_building_inspection_floor_map_edit", "label": "整棟巡檢：樓層巡檢圖－編輯點位", "group": "商場管理"},
    {"key": "mall_periodic_inspection_floor_map_edit", "label": "商場週期巡檢：樓層巡檢圖－編輯點位", "group": "商場管理"},
    {"key": "mall_full_building_periodic_inspection_floor_map_edit", "label": "全棟週期巡檢：樓層巡檢圖－編輯點位", "group": "商場管理"},
    # 2026-11-04 例行維護類（Samuel 指定 label；需明確指派，不包進 portal_general 預設清單）
    {"key": "mall_periodic_maintenance_floor_map_edit",      "label": "商場例行維護：樓層巡檢圖－編輯點位", "group": "商場管理"},
    {"key": "mall_full_building_maintenance_floor_map_edit", "label": "全棟例行維護：樓層巡檢圖－編輯點位", "group": "商場管理"},
    # 樓層巡檢圖：置換底圖（全站共用，不分模組；僅明確指派者可用）
    {"key": "floor_map_image_manage", "label": "樓層巡檢圖：置換底圖", "group": "商場管理"},
    {"key": "luqun_repair_view",        "label": "商場工務報修",  "group": "工務報修"},
    {"key": "dazhi_repair_view",        "label": "大直工務部",    "group": "工務報修"},
    {"key": "security_view",            "label": "保全模組",      "group": "保全管理"},
    {"key": "security_dashboard_view",  "label": "保全巡檢統計",  "group": "保全管理"},
    {"key": "security_patrol_view",     "label": "保全巡檢記錄",  "group": "保全管理"},
    # 「班表管理」group 已於 2026-08-14 移除，三個 key 拆為
    # hotel_schedule_* （飯店管理 group）與 mall_schedule_* （商場管理 group），
    # 定義見上方各自的 group 區塊。
    {"key": "approvals_view",           "label": "簽核查看",      "group": "協作工具"},
    {"key": "approvals_manage",         "label": "簽核新增/管理", "group": "協作工具"},
    {"key": "memos_view",               "label": "公告查看",      "group": "協作工具"},
    {"key": "memos_manage",             "label": "公告新增/管理", "group": "協作工具"},
    {"key": "budget_view",              "label": "預算查看",      "group": "財務"},
    {"key": "budget_manage",            "label": "預算管理",      "group": "財務"},
    {"key": "budget_admin",             "label": "預算設定",      "group": "財務"},
    # ── 稽核檢查（財#3 系統建置稽核，2026-09-20 新增）────────────────────────
    # ⚠️ label 必須與 frontend/src/constants/navLabels.ts 的顯示名稱完全一致（CLAUDE.md §3）。
    # ⚠️ 非敏感權限，不列入 §11.1 的 22 個敏感 key（不含 PMS 營收資料）；
    #    但比照 2026-09-18 報表權限裁示，採「需明確指派」，不包進 portal_general 預設清單。
    {"key": "audit_check_view",         "label": "稽核檢查：查看", "group": "稽核檢查"},
    {"key": "audit_check_edit",         "label": "稽核檢查：填寫", "group": "稽核檢查"},
    {"key": "audit_check_admin",        "label": "稽核檢查：管理", "group": "稽核檢查"},
    {"key": "audit_check_score_view",    "label": "稽核檢查統計：查看", "group": "稽核檢查"},
    {"key": "employee_manual_export_view",     "label": "員工操作手冊：查看",   "group": "系統設定"},
    {"key": "employee_manual_export_generate", "label": "員工操作手冊：產生",   "group": "系統設定"},
    {"key": "employee_manual_export_admin",    "label": "員工操作手冊：管理員", "group": "系統設定"},
    {"key": "purchase_report_view",   "label": "請購單報表：查看",   "group": "採購管理"},
    {"key": "purchase_report_manage", "label": "請購單報表：管理",   "group": "採購管理"},
    {"key": "claim_report_view",      "label": "請款單報表：查看",   "group": "採購管理"},
    {"key": "claim_report_manage",    "label": "請款單報表：管理",   "group": "採購管理"},
    {"key": "nichiyo_purchase.view",   "label": "日曜請購月報表：查看",   "group": "採購管理"},
    {"key": "nichiyo_purchase.export", "label": "日曜請購月報表：匯出",   "group": "採購管理"},
    {"key": "nichiyo_purchase.admin",  "label": "日曜請購月報表：管理員", "group": "採購管理"},
    {"key": "nichiyo_claim.view",      "label": "日曜請款月報表：查看",   "group": "採購管理"},
    {"key": "nichiyo_claim.export",    "label": "日曜請款月報表：匯出",   "group": "採購管理"},
    {"key": "nichiyo_claim.admin",     "label": "日曜請款月報表：管理員", "group": "採購管理"},
    # 台中（2026-09-16，比照樂群 key 寫法）
    {"key": "taichung_purchase_report_view",   "label": "台中請購單報表：查看", "group": "採購管理"},
    {"key": "taichung_purchase_report_manage", "label": "台中請購單報表：管理", "group": "採購管理"},
    {"key": "taichung_claim_report_view",      "label": "台中請款單報表：查看", "group": "採購管理"},
    {"key": "taichung_claim_report_manage",    "label": "台中請款單報表：管理", "group": "採購管理"},
    # 退件統計（2026-11-02，docs/SPEC_return_reject_stats.md）
    {"key": "return_reject_stats_view",   "label": "退件統計：查看", "group": "退件統計"},
    {"key": "return_reject_stats_manage", "label": "退件統計：管理", "group": "退件統計"},
    # 商場與飯店水電管理（2026-11-29，docs/SPEC_utility_billing.md §3）；label 與 navLabels.ts 頁名一致
    {"key": "utility_view",               "label": "電錶架構 Dashboard",   "group": "商場與飯店水電管理"},
    {"key": "utility_read_entry",         "label": "抄表工作台",     "group": "商場與飯店水電管理"},
    {"key": "utility_bill_entry",         "label": "帳單與外部資料", "group": "商場與飯店水電管理"},
    {"key": "utility_close",              "label": "月結與請款",     "group": "商場與飯店水電管理"},
    {"key": "utility_admin",              "label": "主檔設定",     "group": "商場與飯店水電管理"},
    # 庫存管理（2026-11-17，docs/SPEC_stock_management.md §12.3）
    {"key": "stock_balance_view",         "label": "庫存",           "group": "庫存管理"},
    {"key": "stock_settings_manage",      "label": "庫存主檔設定",   "group": "庫存管理"},
    {"key": "stock_opening_manage",       "label": "庫存管理：期初開帳", "group": "庫存管理"},
    {"key": "stock_receipt_view",         "label": "進貨匯入",       "group": "庫存管理"},
    {"key": "stock_receipt_confirm",      "label": "進貨匯入：確認入庫", "group": "庫存管理"},
    {"key": "stock_issue_create",         "label": "領用單",         "group": "庫存管理"},
    {"key": "stock_issue_approve",        "label": "領用單：核准",     "group": "庫存管理"},
    {"key": "stock_issue_post",           "label": "領用單：發料過帳／調撥／報廢", "group": "庫存管理"},
    {"key": "stock_count_execute",        "label": "盤點",           "group": "庫存管理"},
    {"key": "stock_count_review",         "label": "盤點：產生／審核盤盈虧", "group": "庫存管理"},
    {"key": "stock_period_close",         "label": "月結",           "group": "庫存管理"},
    # 庫存可見公司（比照週採方案 B：勾哪家看哪家；系統管理員看全部）
    {"key": "stock_company_ch", "label": "庫存可見公司：春大直", "group": "庫存管理"},
    {"key": "stock_company_ou", "label": "庫存可見公司：日曜",   "group": "庫存管理"},
    {"key": "stock_company_ho", "label": "庫存可見公司：台中",   "group": "庫存管理"},
    {"key": "dev_log_view",   "label": "開發統計：查看", "group": "系統設定"},
    {"key": "dev_log_manage", "label": "開發統計：管理（匯入、編輯時間）", "group": "系統設定"},
    {"key": "ragic_field_audit_view",   "label": "Ragic 欄位比對：查看",     "group": "系統設定"},
    {"key": "ragic_field_audit_manage", "label": "Ragic 欄位比對：執行/標記","group": "系統設定"},
    {"key": "ragic_field_audit_admin",  "label": "Ragic 欄位比對：管理員",   "group": "系統設定"},
    {"key": "repair_unfinished_report_view",   "label": "報修未完成報表",         "group": "系統設定"},
    {"key": "repair_unfinished_report_manage", "label": "報修未完成報表：管理",   "group": "系統設定"},
    {"key": "repair_unfinished_report_admin",  "label": "報修未完成報表：管理員", "group": "系統設定"},
    {"key": "hotel_overview_ppt_export", "label": "飯店 Dashboard 匯出 PowerPoint", "group": "飯店管理"},
    {"key": "hotel_overview_ppt_config", "label": "飯店 Dashboard PPT 匯出設定",    "group": "飯店管理"},
    {"key": "contract_view",          "label": "合約清單",       "group": "合約管理"},
    {"key": "contract_create_edit",   "label": "合約新增/編輯", "group": "合約管理"},
    {"key": "contract_vendor_manage", "label": "廠商管理",       "group": "合約管理"},
    {"key": "contract_admin",         "label": "合約設定",       "group": "合約管理"},
    {"key": "contract_expiring_view", "label": "到期預警",       "group": "合約管理"},
    {"key": "contract_claims_view",   "label": "請款管理",       "group": "合約管理"},
    # 2026-07-21：「續約管理」（contract_renewals_view）已隨「續約申請」功能隱藏而移除，
    # 改為「原合約複製續約」（沿用 contract_create_edit 權限，無需獨立權限）。
    {"key": "contract_approve",       "label": "合約審核",       "group": "合約管理"},
    # ── 週期採購（獨立資料庫 cycle-purchase.db，2026-07-10 新增）──────────────
    {"key": "cycle_purchase_view",     "label": "週期採購管理",       "group": "週期採購"},
    {"key": "cycle_purchase_request",  "label": "週期採購請購",       "group": "週期採購"},
    # 2026-07-17：拿掉送出／簽核流程，cycle_purchase_approve 停用，改成獨立的
    # 「關閉」權限（關閉當月請購單、重新開啟已關閉的請購單）。
    {"key": "cycle_purchase_close",    "label": "週期採購請購關閉",   "group": "週期採購"},
    {"key": "cycle_purchase_buyer",    "label": "週期採購彙整／採購", "group": "週期採購"},
    {"key": "cycle_purchase_receive",  "label": "週期採購驗收",       "group": "週期採購"},
    {"key": "cycle_purchase_finance",  "label": "週期採購請款",       "group": "週期採購"},
    {"key": "cycle_purchase_report",   "label": "週期採購報表",       "group": "週期採購"},
    {"key": "cycle_purchase_admin",    "label": "週期採購管理設定",   "group": "週期採購"},
    # 2026-09-30：料號主檔「供應商資料回填」TAB（同步 Ragic 廠商＋改料號/對照的供應商）。
    # 會批次改動料號對照的叫貨供應商（影響拋轉 Ragic），採「需明確指派」，不包進 portal_general。
    {"key": "cycle_purchase_vendor_backfill", "label": "週期採購供應商資料回填", "group": "週期採購"},
    # 2026-11-16：填單人／料號查詢角色拆分。request_create＝新增／複製請購單（僅限自己部門，與 cycle_purchase_request 搭配）；
    # items_view＝料號主檔唯讀（不含 cycle_purchase_view 的全模組檢視範圍）。皆需明確指派，不包進 portal_general。
    {"key": "cycle_purchase_request_create", "label": "週期採購請購：新增請購單", "group": "週期採購"},
    {"key": "cycle_purchase_items_view",     "label": "週期採購料號主檔（唯讀）", "group": "週期採購"},
    {"key": "cycle_purchase_company_ch", "label": "週採可見公司：春大直", "group": "週期採購"},
    {"key": "cycle_purchase_company_ou", "label": "週採可見公司：日曜", "group": "週期採購"},
    {"key": "cycle_purchase_company_ho", "label": "週採可見公司：台中", "group": "週期採購"},
    # ── AI 助理 ──────────────────────────────────────────────────────────────
    # 開發期間預設不分配給任何角色（需手動在「角色管理→權限設定」中開放）
    # 注意：擁有 dazhi_repair_view 或 luqun_repair_view 的角色也可查詢對應地點
    {"key": "ai_workorder_view", "label": "AI 工單查詢助理", "group": "AI 功能"},
]


class PermissionKeyDef(BaseModel):
    key: str
    label: str
    group: str


class RolePermissionsOut(BaseModel):
    role_id: str
    role_name: str
    permissions: list[str]


class RolePermissionsSaveRequest(BaseModel):
    permissions: list[str]


class RoleOut(BaseModel):
    id: str
    name: str
    scope: Optional[str] = None
    description: Optional[str] = None


@router.get("/keys", response_model=list[PermissionKeyDef])
def list_permission_keys(
    current_user: User = Depends(_MANAGE),
    db: Session = Depends(get_db),
):
    """
    取得可授予的 permission_key 定義（用於 Roles 頁面 checkbox 清單）。

    只回傳呼叫者自己擁有的 key —— 沒有某組權限的人，畫面上不會出現那一組，
    也就無從把它勾給任何角色（包含自己所屬的角色）。
    """
    allowed, _is_wildcard = _manageable_keys(current_user, db)
    return [PermissionKeyDef(**d) for d in PERMISSION_DEFINITIONS if d["key"] in allowed]


# ── 模組群組「限系統管理員」鎖定（2026-09-30）────────────────────────────────
# ⚠️ 必須宣告在 /{role_id} 之前，否則 "locked-groups" 會被當成 role_id。
class LockedGroupsPayload(BaseModel):
    groups: list[str]


@router.get("/locked-groups", response_model=list[str])
def list_locked_groups(
    db: Session = Depends(get_db),
    current_user: User = Depends(_MANAGE),
):
    """目前被鎖定為「限系統管理員」的模組群組名稱。"""
    from app.core.permission_locks import get_locked_groups
    return get_locked_groups(db)


@router.put("/locked-groups", response_model=list[str])
def save_locked_groups(
    payload: LockedGroupsPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(is_system_admin),
):
    """
    整批取代鎖定群組清單（僅系統管理員）。
    鎖定後，群組內所有 key 對非系統管理員失效；角色原本的勾選不會被刪。
    """
    from app.core.permission_locks import all_groups, set_locked_groups
    unknown = [g for g in payload.groups if g not in set(all_groups())]
    if unknown:
        raise HTTPException(status_code=422, detail=f"未知的權限群組：{', '.join(unknown)}")
    return set_locked_groups(db, payload.groups, current_user.email)


@router.get("/{role_id}", response_model=RolePermissionsOut)
def get_role_permissions(
    role_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(_MANAGE),
):
    """
    取得指定角色的 permission_key 清單。

    同樣只回傳呼叫者可管理的 key；角色實際擁有、但呼叫者無權管理的 key
    會被隱藏（存檔時由 save_role_permissions 原樣保留，不會被洗掉）。
    """
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    allowed, _is_wildcard = _manageable_keys(current_user, db)
    perms = (
        db.query(RolePermission.permission_key)
        .filter(RolePermission.role_id == role_id)
        .all()
    )
    return RolePermissionsOut(
        role_id=role_id,
        role_name=role.name,
        permissions=[p[0] for p in perms if p[0] in allowed],
    )


@router.put("/{role_id}", response_model=RolePermissionsOut)
def save_role_permissions(
    role_id: str,
    payload: RolePermissionsSaveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(_MANAGE),
):
    """
    覆寫指定角色的 permission_key 清單（在呼叫者可管理的範圍內完全取代）。

    system_admin 角色固定為萬用符（*），不允許個別設定。

    防提權：呼叫者不得授予自己沒有的 key。
    防誤刪：角色原有、但呼叫者無權管理的 key 原樣保留。
    """
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")

    if role.name == "system_admin":
        raise HTTPException(
            status_code=400,
            detail="system_admin 擁有所有權限，無需個別設定",
        )

    valid_keys = {d["key"] for d in PERMISSION_DEFINITIONS}
    invalid = [k for k in payload.permissions if k not in valid_keys]
    if invalid:
        joined = ", ".join(invalid)
        raise HTTPException(
            status_code=422,
            detail=f"無效的 permission_key：{joined}",
        )

    # ── 防提權：不得授予自己沒有的權限 ──────────────────────────────────────
    allowed, _is_wildcard = _manageable_keys(current_user, db)
    escalation = sorted(set(payload.permissions) - allowed)
    if escalation:
        joined = ", ".join(escalation)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"無法授予自己未擁有的權限：{joined}",
        )

    # ── 防誤刪：保留角色原有、呼叫者無權管理的 key ──────────────────────────
    # PUT 是完全取代語意，而呼叫者看不到的 key 不會出現在 payload 裡。
    # 若直接全刪重插，管理者隨手存一次就會靜默清掉那些授權。
    existing = {
        p[0]
        for p in db.query(RolePermission.permission_key)
        .filter(RolePermission.role_id == role_id)
        .all()
    }
    preserved = existing - allowed
    final_keys = set(payload.permissions) | preserved

    db.query(RolePermission).filter(RolePermission.role_id == role_id).delete()
    for key in final_keys:
        db.add(RolePermission(role_id=role_id, permission_key=key))
    db.commit()

    perms = (
        db.query(RolePermission.permission_key)
        .filter(RolePermission.role_id == role_id)
        .all()
    )
    return RolePermissionsOut(
        role_id=role_id,
        role_name=role.name,
        permissions=[p[0] for p in perms if p[0] in allowed],
    )
