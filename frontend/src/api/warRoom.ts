/**
 * 戰情 KPI API 封裝 — 對應後端 /api/v1/war-room/*（routers/war_room.py）
 */
import apiClient from '@/api/client'
import { getWithRetry } from '@/api/retry'
import type { JournalRow } from '@/api/workJournal'
import type { HotelFloorPlan } from '@/api/staffPath'

export type PointStatus = 'normal' | 'abnormal' | 'unchecked' | 'no_record'

export interface WrRepair {
  source:           'dazhi' | 'luqun'
  source_label:     string
  ragic_id:         string
  ragic_url:        string
  case_no:          string
  title:            string
  status:           string
  repair_type:      string
  floor_raw:        string
  room:             string | null
  floors:           string[]
  responsible_unit: string
  occurred_at:      string
  completed_at:     string
  wait_days:        number | null
  open?:            boolean
}

export interface WrPoint {
  id:             number
  module:         string
  module_label:   string
  floor_key:      string
  x:              number
  y:              number
  label:          string
  equipment_code: string
  source_ref:     string
  group_label:    string
  system:         string
  shared_label:   string
  placement:      'confirmed' | 'draft' | 'pending'
  status:         PointStatus
  attrs?:         Record<string, string>
  note?:          string
}

export interface WrPersonStop {
  seq:          number
  start_time:   string
  end_time:     string
  task:         string
  room:         string | null
  confidence:   string
  source_label: string
  row:          JournalRow
}

export interface WrFloor {
  key:           string
  label:         string
  kind:          'guest' | 'plan' | 'none'
  rooms:         string[]
  people:        { person: string; stops: WrPersonStop[] }[]
  people_count:  number
  stops:         number
  work_min:      number
  rooms_visited: string[]
  points:        WrPoint[]
  point_status:  Record<PointStatus, number>
  repairs:       WrRepair[]
  repairs_count: number
  plan:          { width: number; height: number; rotation: number } | null
}

export interface WrFloors {
  date:         string
  generated_at: string
  floors:       WrFloor[]
  summary: {
    persons: number; stops: number; work_min: number
    points: number; abnormal: number; unchecked: number; no_record: number
    repairs_open: number; repairs_open_hotel: number; repairs_open_mall: number; repairs_over_7d: number
  }
}

export interface WrCheckRow {
  check_content:  string
  status:         string
  abnormal:       boolean
  abnormal_note:  string
  results:        { time_label: string; status: string; text: string }[]
}

export interface WrPointDetail {
  date:  string
  point: WrPoint
  today: {
    status:         PointStatus
    rows:           WrCheckRow[]
    batches:        { ragic_url: string; inspector: string; start_hhmm: string; end_hhmm: string }[]
    inspectors:     string[]
    actual_minutes: number
    /** 整張表單共用的「異常說明」（有值才有；2026-11-11） */
    abnormal_notes?: { ragic_id: string; time_label: string; text: string }[]
  }
  month: { day: number; date: string; status: PointStatus; abnormal_rows?: number }[]
}

export interface WrIhg {
  ragic_id:     string
  ragic_url:    string
  maint_date:   string
  maint_type:   string
  status:       string
  is_completed: boolean
  assignee:     string
  checker:      string
  work_minutes: number | null
  ng_count:     number
  notes:        string
}

export interface WrRoomDetail {
  room:         string
  floor:        string
  days:         number
  repairs:      WrRepair[]
  repairs_open: number
  ihg:          WrIhg[]
}

export async function fetchWarRoomAccess(): Promise<boolean> {
  try {
    const res = await getWithRetry<{ allowed: boolean }>('/war-room/access')
    return !!res.data?.allowed
  } catch {
    return false
  }
}

export async function fetchWarRoomFloors(date: string): Promise<WrFloors> {
  return (await apiClient.get<WrFloors>('/war-room/floors', { params: { date } })).data
}

export async function fetchWarRoomPoints(): Promise<{ points: WrPoint[]; rooms: string[] }> {
  return (await apiClient.get<{ points: WrPoint[]; rooms: string[] }>('/war-room/points')).data
}

export async function fetchWarRoomPoint(id: number, date: string): Promise<WrPointDetail> {
  return (await apiClient.get<WrPointDetail>(`/war-room/point/${id}`, { params: { date } })).data
}

export async function fetchWarRoomRoom(room: string, days = 180): Promise<WrRoomDetail> {
  return (await apiClient.get<WrRoomDetail>(`/war-room/room/${encodeURIComponent(room)}`, { params: { days } })).data
}

/** 客房標準層向量幾何（3D 樓層用；與人員動線同一份，但只需戰情 KPI 權限） */
export async function fetchWarRoomHotelPlan(): Promise<HotelFloorPlan> {
  return (await apiClient.get<HotelFloorPlan>('/war-room/hotel-floor-plan')).data
}

// ── 異常告警（A1～A5）────────────────────────────────────────────────────────
export type AlertLevel = 'critical' | 'warning' | 'info'
export type AlertVenue = 'hotel' | 'mall' | 'both'

export interface WrAlert {
  key:         string
  type:        'A1' | 'A2' | 'A3' | 'A4' | 'A5'
  type_label:  string
  level:       AlertLevel
  level_label: string
  venue:       AlertVenue
  venue_label: string
  title:       string
  detail:      string
  floor:       string
  room:        string
  ref:         { kind?: string; room?: string; point_id?: number; point_ids?: number[]; ragic_url?: string; [k: string]: unknown }
  since:       string
  wait_days:   number | null
  last_sent:   string
  due:         boolean
}

export interface WrAlerts {
  date:         string
  generated_at: string
  alerts:       WrAlert[]
  summary:      { total: number; critical: number; warning: number; info: number; due: number; by_type: Record<string, number> }
  recipients:   { hotel: string[]; mall: string[] }
  auto_send:    boolean
  type_labels:  Record<string, string>
}

export interface WrAlertSettings {
  enabled:              Record<string, boolean>
  repair_warn_days:     number
  repair_critical_days: number
  inspect_deadline:     string
  ihg_lookback_days:    number
  repeat_critical_days: number
  room_repeat_count:    number
  room_repeat_days:     number
  auto_send:            boolean
}

export interface WrAlertSendPlan { emails: string[]; venues: string[]; count: number; titles: string[] }
export interface WrAlertSendResult {
  dry_run: boolean; plans: WrAlertSendPlan[]
  sent_mails: number; sent_alerts: number; errors: string[]; message?: string
}
export interface WrAlertLogEntry { at: string; by: string; mode: string; alerts: number; mails: number; recipients: string[] }

export async function fetchWarRoomAlerts(date: string): Promise<WrAlerts> {
  return (await apiClient.get<WrAlerts>('/war-room/alerts', { params: { date } })).data
}

export async function sendWarRoomAlerts(keys: string[], dryRun: boolean, force: boolean): Promise<WrAlertSendResult> {
  return (await apiClient.post<WrAlertSendResult>('/war-room/alerts/send', { keys, dry_run: dryRun, force })).data
}

export async function fetchWarRoomAlertSettings(): Promise<WrAlertSettings> {
  return (await apiClient.get<WrAlertSettings>('/war-room/alert-settings')).data
}

export async function saveWarRoomAlertSettings(body: Partial<WrAlertSettings>): Promise<WrAlertSettings> {
  return (await apiClient.put<WrAlertSettings>('/war-room/alert-settings', body)).data
}

export async function fetchWarRoomAlertLog(): Promise<WrAlertLogEntry[]> {
  return (await apiClient.get<{ log: WrAlertLogEntry[] }>('/war-room/alert-log')).data.log
}

export interface WrAlertRecipient { email: string; name: string; venues: ('hotel' | 'mall')[]; enabled: boolean }

export async function fetchWarRoomAlertRecipients(): Promise<WrAlertRecipient[]> {
  return (await apiClient.get<{ recipients: WrAlertRecipient[] }>('/war-room/alert-recipients')).data.recipients
}

export async function saveWarRoomAlertRecipients(recipients: WrAlertRecipient[]): Promise<WrAlertRecipient[]> {
  return (await apiClient.put<{ recipients: WrAlertRecipient[] }>('/war-room/alert-recipients', { recipients })).data.recipients
}

// ── 值班總覽（每個巡檢模組一張卡＋7 日趨勢，2026-10-15 新增）──────────────────
export type OverviewLevel = 'critical' | 'warning' | 'ok' | 'none'

export interface WrOverviewCounts {
  normal:    number
  abnormal:  number
  unchecked: number
  no_record: number
  total:     number
  judged:    number
  coverage:  number | null
}

export interface WrOverviewTrendDay {
  date:      string
  normal:    number
  abnormal:  number
  unchecked: number
  coverage:  number | null
}

export interface WrOverviewItem {
  id:             number
  label:          string
  floor_key:      string
  group_label:    string
  equipment_code: string
  status:         PointStatus
}

export interface WrOverviewModule {
  module:      string
  label:       string
  venue:       AlertVenue
  venue_label: string
  level:       OverviewLevel
  headline:    string
  today:       WrOverviewCounts
  trend:       WrOverviewTrendDay[]
  items:       WrOverviewItem[]
  items_total: number
}

export interface WrOverview {
  date:         string
  generated_at: string
  deadline:     string
  is_today:     boolean
  trend_days:   string[]
  modules:      WrOverviewModule[]
}

export async function fetchWarRoomOverview(date: string): Promise<WrOverview> {
  return (await apiClient.get<WrOverview>('/war-room/overview', { params: { date } })).data
}

/** 巡檢城市人員：days[日期][巡檢模組]（工作日誌具名人員） */
export interface WrCityPerson { name: string; work_min: number; rows: number }
export interface WrCityPeople { date: string; days: Record<string, Record<string, WrCityPerson[]>> }

export async function fetchWarRoomCityPeople(date: string): Promise<WrCityPeople> {
  return (await apiClient.get<WrCityPeople>('/war-room/city-people', { params: { date } })).data
}

/** 樓層底圖（需登入；blob → object URL，呼叫端負責 revoke）。rotate＝顯示旋轉角度 */
export async function fetchWarRoomFloorImageUrl(floorKey: string, rotate = 0): Promise<string> {
  const res = await apiClient.get(`/war-room/floor-image/${floorKey}`, {
    responseType: 'blob',
    params: rotate ? { rotate } : undefined,
  })
  return URL.createObjectURL(res.data as Blob)
}

/** 人員工作日誌（人員×日期）：cells 的 key 為 YYYY-MM-DD，值為工作日誌列（JournalRow） */
export interface WrPersonJournal {
  person:    string
  total_min: number
  cells:     Record<string, JournalRow[]>
}

export interface WrPersonJournalResp {
  date_from:    string
  date_to:      string
  data_end:     string
  days:         { date: string; weekday: string }[]
  persons:      WrPersonJournal[]
  generated_at: string
}

export async function fetchWarRoomPersonJournal(dateFrom: string, dateTo: string): Promise<WrPersonJournalResp> {
  return (await apiClient.get<WrPersonJournalResp>('/war-room/person-journal', {
    params: { date_from: dateFrom, date_to: dateTo },
  })).data
}

// ── 頁簽設定（顯示／隱藏、改名；讀取＝戰情權限，儲存＝僅系統管理員，2026-11-11）──
export interface WrTabConfig {
  labels:     Record<string, string>   // 只含有自訂名稱的頁簽
  hidden:     string[]
  order:      string[]                 // 已存的頁簽順序（2026-12-22 新增）
  options?:   Record<string, boolean>  // 功能開關（目前只有集團決策 Dashboard 使用）
  updated_at: string | null
  updated_by: string | null
}

export async function fetchWarRoomTabConfig(): Promise<WrTabConfig> {
  return (await apiClient.get<WrTabConfig>('/war-room/tab-config')).data
}

export async function saveWarRoomTabConfig(body: { labels: Record<string, string | null>; hidden: string[]; order: string[] }): Promise<WrTabConfig> {
  return (await apiClient.put<WrTabConfig>('/war-room/tab-config', body)).data
}

// 集團決策 Dashboard 的頁簽設定（同一套後端服務，以模組 key 區分；讀取＝頁面權限，儲存＝系統管理員）
export async function fetchExecWorkTabConfig(): Promise<WrTabConfig> {
  return (await apiClient.get<WrTabConfig>('/exec-work-dashboard/tab-config')).data
}

export async function saveExecWorkTabConfig(body: { labels: Record<string, string | null>; hidden: string[]; order: string[]; options?: Record<string, boolean> }): Promise<WrTabConfig> {
  return (await apiClient.put<WrTabConfig>('/exec-work-dashboard/tab-config', body)).data
}

// ── 工作總覽（2026-11-24；規劃 claude/plan_war_room_work_overview.md）──────────
export interface WrWorkItem {
  date:           string
  source:         string
  source_label:   string
  category:       string
  task:           string
  status:         string | null
  planned_person: string
  persons:        string
  work_min:       number
  is_estimated:   boolean
  ragic_url:      string
  state?:         '逾期' | '今日' | '即將'
  detail?:        Record<string, string>
}

export interface WrWorkPerson {
  person:        string
  actual_min:    number
  estimated_min: number
  done:          number
  open:          number
  overdue:       number
  risk:          boolean
  items:         WrWorkItem[]
}

export interface WrWorkOverview {
  month:       string
  today:       string
  kpis: {
    actual_min:        number
    estimated_min:     number
    logged_count:      number
    pending_pm_count:  number
    open_repairs_count: number
    overdue_count:     number
  }
  rings:    { category: string; done: number; total: number; rate: number | null; logged: number }[]
  trend:    { date: string; logged: number; done: number; rate: number | null; is_today: boolean }[]
  people:   WrWorkPerson[]
  thresholds: { overdue: number; minutes: number }
  recent:   WrWorkItem[]
  upcoming: WrWorkItem[]
  ranking:  { person: string; actual_min: number; estimated_min: number; done: number; open: number }[]
  data_end:     string
  generated_at: string
}

export async function fetchWarRoomWorkOverview(month?: string): Promise<WrWorkOverview> {
  return (await apiClient.get<WrWorkOverview>('/war-room/work-overview', { params: month ? { month } : {} })).data
}


// ── 排班執行表（2026-12-21）──────────────────────────────────────────────────
export type WtStatus = 'done' | 'open' | 'overdue' | 'abnormal'

export interface WtShift {
  venue:   string   // 飯 / 商
  code:    string
  name:    string
  color:   string
  start:   string
  end:     string
  working: boolean
  minutes: number
}

export interface WtPerson {
  name:         string
  venues:       string[]
  in_roster:    boolean
  cells:        Record<string, { shifts: WtShift[]; exec: number; work_min: number }>
  work_days:    number
  work_minutes: number
  exec_total:   number
  journal_minutes: number   // 總工時：工作日誌分鐘加總
  journal_days:    number   // 有工作日誌工時的天數
  avg_minutes:     number   // 平均工時（分/日）＝總工時÷出勤天數（出勤 0 天改除以 journal_days）
}

export interface WtCell {
  planned:   string[]
  executors: string[]
  status:    WtStatus
  text?:     string[]   // 量測／數值型結果（格內顯示）
  ids:       string[]   // 該格對應的 Ragic 記錄 ID（點格子開工作日誌 Drawer 用）
}

export interface WtRow {
  key:           string
  group:         string
  venue:         string   // 飯店 / 商場
  module:        string
  category:      string   // 工作日誌五大類：現場報修／上級交辦／緊急事件／例行維護／每日巡檢
  source:        string   // 工作日誌來源 key（dazhi / luqun / hotel_pm / other_tasks …）
  parent_no:     string
  parent_name:   string
  child_no:      string
  child_name:    string
  ragic_url:     string
  unscheduled:   boolean
  planned_only?: string[]
  journal_no?:   string
  cells:         Record<string, WtCell>
  tab_interval?:    number     // 巡檢 TAB：區間天數（應巡次數）
  tab_exec_days?:   number     // 巡檢 TAB：區間內實際執行天數（同日多場只算 1 天）
  tab_missing_days?: number[]  // 巡檢 TAB：區間內沒有場次的日期
}

/** 模組整月小計：巡檢以「次」計，其餘以子項／案件計；planned／mismatch 為 null＝該模組沒有排定欄 */
export interface WtGroup {
  key: string; venue: string; label: string; category: string; unit: string
  rows: number; items: number; done: number; open: number; overdue: number; abnormal: number
  planned: number | null; mismatch: number | null; unscheduled: number
  rate: number; work_min: number
  not_this_month?: number
  sessions?: number   // 巡檢模組：實際場次數（同日多場分開計）；非巡檢模組不帶
  tab_days?: { name: string; days: number[]; venue?: string }[]   // 巡檢模組：各頁籤有執行的日期（卡片 Tooltip 用）
  tab_count?: number   // 巡檢模組：項目數量（有場次的頁籤數）
  days?: number       // 巡檢模組：期間天數
  rate_done?: number | null   // 完成率分子（例行維護合併卡：有預排的模組已完成數加總；IHG 不計）
  rate_basis?: 'planned' | 'days' | 'items'   // 完成率基準（見 WorkTableTab 的 RATE_FORMULA_TEXT）
}

export interface WtWorkTable {
  month:         string
  today:         string
  days:          { day: number; weekday: string; is_weekend: boolean; is_today: boolean }[]
  roster:        WtPerson[]
  groups:        WtGroup[]
  rows:          WtRow[]
  generated_at?: string
}

/**
 * 排班執行表的 API 基底：戰情 KPI（/war-room）與集團決策 Dashboard（/exec-work-dashboard）
 * 兩組端點行為相同、共用同一份後端服務，只差權限。預設 'war-room'。
 */
export type WtApiBase = 'war-room' | 'exec-work-dashboard'

export async function fetchWarRoomWorkTable(month: string, refresh = false, base: WtApiBase = 'war-room'): Promise<WtWorkTable> {
  return (await apiClient.get<WtWorkTable>(`/${base}/work-table`, {
    params: refresh ? { month, refresh: true } : { month },
    timeout: 300000,
  })).data
}

/** 排班執行表日期格明細：工作日誌同格式的列（給 JournalRowDrawer） */
export async function fetchWarRoomWorkTableCell(source: string, date: string, ids: string[], base: WtApiBase = 'war-room'): Promise<JournalRow[]> {
  return (await apiClient.get<{ rows: JournalRow[] }>(`/${base}/work-table/cell`, {
    params: { source, date, ids: ids.join(',') },
  })).data.rows
}

/** 匯出目前畫面的篩選條件（場域／模組 group keys／關鍵字）；檔名由伺服器依篩選產生 */
export async function downloadWarRoomWorkTable(
  month: string, base: WtApiBase = 'war-room',
  filter: { venue: string; groups: string[]; q: string } = { venue: '全部', groups: [], q: '' },
): Promise<void> {
  const res = await apiClient.get<Blob>(`/${base}/work-table/export`, {
    params: { month, venue: filter.venue, groups: filter.groups.join(','), q: filter.q },
    responseType: 'blob', timeout: 300000,
  })
  const cd = String(res.headers?.['content-disposition'] ?? '')
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  const fname = star ? decodeURIComponent(star[1]) : `排班執行表_${month}.xlsx`
  const url = URL.createObjectURL(res.data)
  const a = document.createElement('a')
  a.href = url
  a.download = fname
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
