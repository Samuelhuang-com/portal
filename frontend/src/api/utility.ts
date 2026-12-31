/**
 * 商場與飯店水電管理 API（docs/SPEC_utility_billing.md §8）— /api/v1/utility/*
 * 所有「來源」欄位都是 ExcelLink：指回現行 Excel 的檔名與儲存格，讓輸入值可以被驗證。
 */
import apiClient from '@/api/client'

const BASE = '/utility'
const API_ROOT = import.meta.env.VITE_API_BASE_URL || '/api/v1'

export interface ExcelLink {
  text: string; file_key: string | null; file: string; cell: string | null
  eff?: string | null; relative?: string | null; downloadable?: boolean   // 伺服器上找得到才可下載
}
export type ReadStatus = 'empty' | 'ok' | 'warn' | 'error' | 'unreadable'

export interface UtilityAccess {
  allowed: boolean
  permissions: Record<'utility_view' | 'utility_read_entry' | 'utility_bill_entry' | 'utility_close' | 'utility_admin', boolean>
  allowlist_active: boolean
}
export interface PeriodRow { period: string; status: 'open' | 'closed'; closed_at: string | null }
export interface TaskRow {
  id: number; task_type: string; task_label: string; read_date: string; is_month_end: boolean
  status: 'draft' | 'submitted' | 'locked'; total: number; filled: number; warn: number; submitted_by: string | null
}
export interface SumCheck {
  code: string; label: string; left: number | null; right: number | null; diff: number | null; pct: number | null
  status: 'ok' | 'warn' | 'error'; detail: string
}
export interface DashMeter {
  id: number; code: string; name: string; kind: string; side: string; parent_code: string | null; group_key: string | null
  floor: string | null; usage: number | null; calibrated: number | null; excel_ref: ExcelLink | null
  status: ReadStatus; codes: string[]; read_date?: string; session_id?: number
}
export interface CalibCol { key: string; label: string }
export interface CalibRow { label: string; kind: 'num' | 'pct' | 'price'; values: Record<string, number | null> }
export interface CalibSection { title: string; note: string; columns: CalibCol[]; rows: CalibRow[] }
export interface CalibScreen { title: string; sections: CalibSection[] }
export interface CalibTableResp { period: string; screens: CalibScreen[] }
export interface DashboardResp {
  period: string; closed: boolean; kpi: Record<string, number | null>; meters: DashMeter[]
  tenant: { power_kwh: number; power_fee: number | null; water_kwh: number | null; water_fee: number | null; meters: number }
  sum_checks: SumCheck[]; tasks: TaskRow[]
}
export interface ReadingRow {
  meter_id: number; code: string; name: string; kind: string; side: string; floor: string | null; location: string | null
  group_key: string | null; tenant_code: string | null; brand_name: string | null; multiplier: number | null
  decimals: number | null; max_reading: number | null; prev_value: number | null; prev_date: string | null
  face_value: number | null; rollover: boolean; unreadable_reason: string | null; note: string | null; usage: number | null
  status: ReadStatus; codes: string[]; warn_text: string; entered_by: string | null; entered_at: string | null
  source: ExcelLink | null; excel_ref: ExcelLink | null
}
export interface SessionResp {
  session: { id: number; period: string; task_type: string; task_label: string; read_date: string; status: string; is_month_end: boolean; closed: boolean }
  rows: ReadingRow[]
}
export interface ReadingInput { meter_id: number; face_value: number | null; rollover?: boolean; unreadable_reason?: string | null; note?: string | null }

export interface BillResp {
  period: string; bill_type: 'power' | 'water'; fields: { key: string; label: string }[]
  data: Record<string, any>; tou_price_version: { effective_from: string; note: string | null } | null; sources: Record<string, ExcelLink | null>; updated_by: string | null; updated_at: string | null; closed: boolean
}
export interface InputField { key: string; label: string; value: number | null; auto_value?: number | null; auto_label?: string | null; note: string | null; source: ExcelLink | null; updated_by: string | null; default_label?: string | null; is_custom?: boolean }
export interface InputsResp { period: string; fields: InputField[]; overrides: InputField[]; closed: boolean; ext_prices?: Record<string, number | null> }
export interface EvCpmsPlan {
  period: string
  rows: { day: string; old: number | null; new: number | null; action: string }[]
  counts: Record<string, number>
  old_total: number
  new_total: number
  days_in_source: number
  skipped: string[]
  daily: { day: string; kwh: number }[]
  source_path: string
  source_updated_at: string
}
export interface EvResp { period: string; rows: { day: string; kwh: number | null; source: ExcelLink | null }[]; total: number; closed: boolean }

export interface CalcNode {
  key: string; label: string; value: number | null; formula: string; inputs: string[]; excel: string; unit: string; group: string
  excel_link: ExcelLink | null; children?: CalcNode[]
}
export interface CalcResp { period: string; snapshot: boolean; groups: string[]; nodes: CalcNode[] }
export interface CheckRow {
  node_key: string; label: string; excel_file: string; excel_cell: string; excel_value: number | null; portal_value: number | null
  diff: number | null; tolerance: number; status: 'match' | 'known' | 'mismatch' | 'missing'; known_diff: string | null
  formula: string | null; excel_link: ExcelLink | null
}
export interface ReadingWarn {
  meter: string; name: string; read_date: string; task_type: string; face_value: number | null; status: string
  codes: string[]; text: string; source_ref: string | null; note: string | null; source: ExcelLink | null
}
export interface VerifyResp {
  period: string; readings: ReadingWarn[]; sum_checks: SumCheck[]
  excel: { period: string; summary: Record<'match' | 'known' | 'mismatch' | 'missing', number>; total: number; rows: CheckRow[] }
}
export interface ReportsResp { period: string; closed: boolean; sections: { title: string; items: CalcNode[] }[] }
export interface MeterRow {
  id: number; code: string; name: string; kind: string; side: string; parent_code: string | null; group_key: string | null
  floor: string | null; location: string | null; route: string | null; route_seq: number | null; tenant_code: string | null
  brand_name: string | null; billing_group: string | null; deduct_group: string | null; fee_round: boolean; allow_zero: boolean
  is_active: boolean; notes: string | null; decimals: number | null; is_taipower: boolean; multiplier: number | null
  max_reading: number | null; price_summer: number | null; price_nonsummer: number | null; excel_ref: ExcelLink | null
}
export interface ParamRow { id: number; key: string; label: string; effective_from: string; value: number | string | null; is_text: boolean; updated_by: string | null; updated_at: string }
export interface ExcelFileVersion { effective_from: string; relative: string; updated_by: string | null; updated_at: string | null }
export interface ExcelFile {
  key: string; name: string; desc: string; relative: string; effective_from: string | null; default_relative: string
  display_path: string; exists: boolean; downloadable: boolean; size: number | null; mtime: string | null; history: ExcelFileVersion[]
}
export interface ExcelFilesResp { base_dir: string; base_source: 'portal' | 'env' | 'none'; base_exists: boolean; env_dir: string; period: string | null; files: ExcelFile[] }
export interface AuditRow { id: number; entity: string; entity_id: string; field: string | null; old: string | null; new: string | null; reason: string | null; user: string | null; at: string }

const g = <T,>(url: string, params?: any) => apiClient.get<T>(BASE + url, { params }).then(r => r.data)
const put = <T,>(url: string, body: any, params?: any) => apiClient.put<T>(BASE + url, body, { params }).then(r => r.data)
const post = <T,>(url: string, body: any, params?: any) => apiClient.post<T>(BASE + url, body, { params }).then(r => r.data)
const patch = <T,>(url: string, body: any, params?: any) => apiClient.patch<T>(BASE + url, body, { params }).then(r => r.data)

export const fetchUtilityAccess = () => g<UtilityAccess>('/access')
export const fetchPeriods = () => g<PeriodRow[]>('/periods')
export const fetchDashboard = (period: string) => g<DashboardResp>('/dashboard', { period })
export const fetchCalibTable = (period: string) => g<CalibTableResp>('/calib-table', { period })
export const fetchTasks = (period: string) => g<TaskRow[]>('/tasks', { period })
export const fetchSession = (sid: number) => g<SessionResp>(`/sessions/${sid}/readings`)
export const saveReadings = (sid: number, items: ReadingInput[]) => put<{ rows: ReadingRow[] }>(`/sessions/${sid}/readings`, items)
export const submitSession = (sid: number) => post<{ ok: boolean }>(`/sessions/${sid}/submit`, {})
export const fetchBill = (type: 'power' | 'water', period: string) => g<BillResp>(`/bills/${type}`, { period })
export const saveBill = (type: 'power' | 'water', period: string, body: Record<string, any>) => put<BillResp>(`/bills/${type}`, body, { period })
export const fetchInputs = (period: string) => g<InputsResp>('/inputs', { period })
export const saveInputs = (period: string, items: { key: string; value: number | null; note?: string | null }[]) => put<InputsResp>('/inputs', items, { period })
export const syncAvgTemp = (period: string) => post<InputsResp>('/inputs/avg-temp/sync', {}, { period })
export const deleteInputOverride = (period: string, key: string) => apiClient.delete<InputsResp>(BASE + '/inputs/override', { params: { period, key } }).then(r => r.data)
export const deleteInputItem = (period: string, key: string) => apiClient.delete<InputsResp>(BASE + `/inputs/items/${encodeURIComponent(key)}`, { params: { period } }).then(r => r.data)
export const reorderInputOverrides = (period: string, keys: string[]) => put<InputsResp>('/inputs/overrides/order', { keys }, { period })
export const renameInputItem = (key: string, label: string) => patch<{ ok: boolean }>(`/inputs/items/${encodeURIComponent(key)}`, { label })
export const reorderInputItems = (keys: string[]) => put<{ ok: boolean }>('/inputs/items/order', { keys })
export const addInputItem = (label: string) => post<{ key: string }>('/inputs/items', { label })
export const fetchEv = (period: string) => g<EvResp>('/ev', { period })
export const saveEv = (period: string, items: { day: string; kwh: number | null }[]) => put<EvResp>('/ev', items, { period })
export const previewEvCpms = (period: string) => post<EvCpmsPlan>('/ev/cpms/preview', {}, { period })
export const applyEvCpms = (period: string, items: { day: string; kwh: number | null }[]) => post<{ period: string; written: number }>('/ev/cpms/apply', items, { period })
export const fetchCalc = (period: string, group?: string) => g<CalcResp>('/calc', { period, group })
export const fetchTrace = (period: string, key: string) => g<CalcNode>(`/trace/${encodeURIComponent(key)}`, { period })
export const fetchVerify = (period: string) => g<VerifyResp>('/verify', { period })
export const fetchReports = (period: string) => g<ReportsResp>('/reports', { period })
export const closePeriod = (period: string, reason?: string) => post<{ ok: boolean; version_no: number; warnings: SumCheck[] }>('/close', { reason }, { period })
export interface CloseVersion {
  version_no: number; closed_by: string | null; closed_at: string | null; close_note: string | null
  reopened_by: string | null; reopened_at: string | null; reopen_reason: string | null; summary: Record<string, number | null>
}
export interface CloseVersionsResp { period: string; closed: boolean; versions: CloseVersion[]; legacy_snapshot: boolean }
export interface CompareRow { key: string; label: string; group: string; unit: string; a: number | null; b: number | null; diff: number | null; changed: boolean }
export interface CompareResp {
  period: string; a: { id: string; label: string }; b: { id: string; label: string }
  claims: { title: string; items: CompareRow[] }[]; changes: CompareRow[]; changed_count: number; node_count: number
}
export const fetchCloseVersions = (period: string) => g<CloseVersionsResp>('/close-versions', { period })
export const compareCloseVersions = (period: string, a: string, b: string) => g<CompareResp>('/close-versions/compare', { period, a, b })
export const reopenPeriod = (period: string, reason: string) => post<{ ok: boolean }>('/reopen', { reason }, { period })
// ── 月表輸入（依日期登打，2026-11-30）───────────────────────────────────────
export type TaskType = 'building' | 'tenant_power' | 'tenant_water' | 'tenant_mid' | 'external' | 'water_bill' | 'ev'
export interface MatrixCell {
  face: number | null; cumulative: number | null; rollover: boolean; unreadable_reason: string | null; note: string | null
  status: ReadStatus; codes: string[]; warn_text: string; source: ExcelLink | null; entered_by: string | null; entered_at: string | null
}
export interface MatrixMeter {
  id: number; code: string; name: string; kind: string; side: string; group_key: string | null; floor: string | null
  brand_name: string | null; tenant_code: string | null; billing_group: string | null; multiplier: number; decimals: number | null
  max_reading: number | null; excel_ref: ExcelLink | null
}
export interface MatrixRow { session_id: number; date: string; is_month_end: boolean; status: string; cells: Record<string, MatrixCell> }
export interface MatrixResp {
  period: string; task_type: TaskType; task_label: string; closed: boolean; meters: MatrixMeter[]
  start: { date: string; cells: Record<string, MatrixCell> } | null; rows: MatrixRow[]; usage: Record<string, number | null>
  suggested: { date: string; done: boolean; due: boolean }[]; last_day: string; last_date: string | null; month_end_missing: boolean
}
export interface MatrixCellInput { face: number | null; rollover?: boolean; unreadable_reason?: string | null; note?: string | null }
export interface MatrixSaveBody {
  rows: { date: string; keep?: boolean; cells: Record<string, MatrixCellInput | null> }[]
  moves: { from: string; to: string }[]; deletes: string[]
}
export interface ImportPreview {
  filename: string; sheet: string; sheets: string[]; acbox_sheet: boolean; period: string; start_date: string | null
  prev_month_has_data: boolean
  rows: { date: string; new: number; overwrite: number; same: number; cells: Record<string, { face: number; old: number | null; kind: 'new' | 'overwrite' | 'same'; source_ref: string }> }[]
  start: { meter_id: number; code: string; date: string; excel: number; portal: number | null; portal_date: string | null; match: boolean }[]
  totals: { meter_id: number; code: string; excel_total: number | null; computed: number | null; match: boolean }[]
  summary: { dates: number; new: number; overwrite: number; same: number; total_mismatch: number; start_mismatch: number }
}
export const fetchMatrix = (period: string, task_type: TaskType) => g<MatrixResp>('/matrix', { period, task_type })
export const saveTenantName = (tenant_code: string, brand_name: string | null, effective_from?: string | null) =>
  put<{ ok: boolean }>(`/tenants/${encodeURIComponent(tenant_code)}/name`, { brand_name, effective_from: effective_from ?? null })
export interface TenantMeterRow {
  id: number; code: string; suffix: string; kind: string; price_summer: number | null; price_nonsummer: number | null
  is_active: boolean; active_from: string | null; active_to: string | null
}
export interface TenantGroup { tenant_code: string; brand_name: string | null; active_from: string | null; active_to: string | null; meters: TenantMeterRow[] }
export interface TenantCreateBody {
  tenant_code: string; brand_name: string | null; period: string; has_mgl: boolean; has_mel: boolean; has_water: boolean
  price_summer: number | null; price_nonsummer: number | null; water_price: number | null
  water_effective_date?: string | null   // 水費生效日 YYYY-MM-DD（2026-12-01）；未填＝生效月份 1 日
}
export const fetchTenants = () => g<TenantGroup[]>('/tenants')
export const createTenant = (body: TenantCreateBody) => post<{ ok: boolean; created: string[] }>('/tenants', body)
export const setTenantStatus = (code: string, active_to: string | null) =>
  put<{ ok: boolean }>(`/tenants/${encodeURIComponent(code)}/status`, { active_to })
export interface TenantPriceVersion {
  id: number; effective_from: string; price_summer: number | null; price_nonsummer: number | null
  updated_by: string | null; updated_at: string | null
}
export interface TenantWaterVersion {
  id: number; effective_date: string; water_price: number | null; updated_by: string | null; updated_at: string | null
}
export interface TenantChange {
  at: string | null; entity: string; entity_id: string; field: string | null; old_value: string | null; new_value: string | null
  reason: string | null; user_name: string | null
}
export interface TenantNameVersion { effective_from: string; brand_name: string | null; updated_by: string | null; updated_at: string | null }
export interface TenantMeterInfo { id: number; code: string; suffix: string; kind: string; active_from: string | null; active_to: string | null }
// name_versions 依生效月份由新到舊；last_closed＝最後月結月份（含）以前不可調整
export interface TenantHistory {
  last_closed: string | null; name_versions: TenantNameVersion[]; meters: TenantMeterInfo[]
  versions: TenantPriceVersion[]; water_versions: TenantWaterVersion[]; changes: TenantChange[]
}
export interface TenantUpdateBody {
  brand_name?: string | null
  effective_from?: string | null
  price?: { effective_from: string; price_summer: number | null; price_nonsummer: number | null } | null
}
export const fetchTenantHistory = (code: string) => g<TenantHistory>(`/tenants/${encodeURIComponent(code)}/history`)
export interface TenantMeterAddBody { kinds: string[]; period: string; price_summer?: number | null; price_nonsummer?: number | null; water_price?: number | null; water_effective_date?: string | null }
export interface WaterPriceBody { effective_date: string; water_price: number }
export const saveTenantWaterPrice = (code: string, body: WaterPriceBody) =>
  put<{ ok: boolean }>(`/tenants/${encodeURIComponent(code)}/water-price`, body)
export const addTenantMeters = (code: string, body: TenantMeterAddBody) =>
  put<{ ok: boolean; created: string[] }>(`/tenants/${encodeURIComponent(code)}/meters`, body)
export const reorderTenants = (codes: string[]) => put<{ ok: boolean }>('/tenants-order', { codes })
export const updateTenant = (code: string, body: TenantUpdateBody) => put<{ ok: boolean }>(`/tenants/${encodeURIComponent(code)}`, body)
export const saveMatrix = (period: string, task_type: TaskType, body: MatrixSaveBody) =>
  put<{ stat: Record<string, number>; matrix: MatrixResp }>('/matrix', body, { period, task_type })
const sheetForm = (period: string, file: File, sheet?: string, include_start?: boolean) => {
  const fd = new FormData()
  fd.append('period', period); fd.append('file', file)
  if (sheet) fd.append('sheet', sheet)
  if (include_start !== undefined) fd.append('include_start', include_start ? 'true' : 'false')
  return fd
}
export const previewSheetImport = (period: string, file: File, sheet?: string) =>
  apiClient.post<ImportPreview>(`${BASE}/matrix/import/preview`, sheetForm(period, file, sheet), { headers: { 'Content-Type': 'multipart/form-data' } }).then(r => r.data)
export const commitSheetImport = (period: string, file: File, sheet: string, include_start: boolean) =>
  apiClient.post<{ ok: boolean; set: number }>(`${BASE}/matrix/import/commit`, sheetForm(period, file, sheet, include_start), { headers: { 'Content-Type': 'multipart/form-data' } }).then(r => r.data)
export const fetchMeters = () => g<MeterRow[]>('/meters')
export interface HistoryPoint {
  read_date: string; period: string; task_type: string; task_label: string; is_month_end: boolean
  face_value: number | null; cumulative: number | null; usage: number | null; days: number | null; daily: number | null
  status: ReadStatus; codes: string[]; unreadable_reason: string | null; note: string | null; source: ExcelLink | null
}
export interface MeterHistoryResp {
  meter: { id: number; code: string; name: string; kind: string; multiplier: number; floor: string | null; brand_name: string | null }
  task_type: string | null; points: HistoryPoint[]; monthly: { period: string; read_date: string; usage: number; days: number }[]
}
export const fetchMeterHistory = (id: number, task_type?: string, months = 24) =>
  g<MeterHistoryResp>(`/meters/${id}/history`, { task_type, months })
export const updateMeter = (id: number, body: Partial<MeterRow>) => put<{ ok: boolean }>(`/meters/${id}`, body)
export const fetchParams = () => g<ParamRow[]>('/params')
export const saveParam = (key: string, effective_from: string, value: number | string) => put<{ ok: boolean }>('/params', { key, effective_from, value })
export interface BasicFeeValues {
  basic_price_nonsummer: number; basic_price_summer: number; contract_kw: number; hotel_contract_kw: number; hotel_basic_factor: number
}
export interface BasicFeeSeason {
  key: string; label: string; months: string; price_formula: string; price: number; total_formula: string; total: number
  hotel_formula: string; hotel: number; mall_formula: string; mall: number; active: boolean
}
export interface BasicFeeMonth {
  period: string; closed: boolean; override: boolean; season: string; price: number; expected: number; bill: number | null
  hotel: number; mall: number | null; diff: number | null; status: 'ok' | 'mismatch' | 'no_bill'
}
export interface BasicFeeHistory { id: number; key: string; label: string; effective_from: string; value: number | null; updated_by: string | null; updated_at: string | null }
export interface BasicFeeSettingsResp {
  period: string; current: BasicFeeValues; current_season: string; seasons: BasicFeeSeason[]; months: BasicFeeMonth[]
  latest_closed: string | null; history: BasicFeeHistory[]
}
export const fetchBasicFeeSettings = (period: string) => g<BasicFeeSettingsResp>('/basic-fee-settings', { period })
export const saveBasicFeeSettings = (body: BasicFeeValues & { effective_from: string }) => put<{ ok: boolean; changed: string[] }>('/basic-fee-settings', body)
export interface TouVersion { effective_from: string; prices: (number | null)[]; note: string | null; updated_by: string | null; updated_at: string | null }
export interface TouPricesResp { bands: string[]; versions: TouVersion[]; active_effective_from: string | null; period: string | null; closed_periods: string[] }
export const fetchTouPrices = (period?: string) => g<TouPricesResp>('/tou-prices', { period })
export const saveTouPrices = (effective_from: string, prices: number[], note?: string) =>
  post<{ ok: boolean; affected_periods: string[] }>('/tou-prices', { effective_from, prices, note })
export const fetchAudit = () => g<AuditRow[]>('/audit')
export const fetchExcelFiles = (period?: string) => g<ExcelFilesResp>('/excel-files', { period })
export const saveExcelDir = (path: string) => put<ExcelFilesResp>('/excel-settings/dir', { path })
export const saveExcelFile = (key: string, effective_from: string, relative: string) =>
  put<{ ok: boolean; exists: boolean; path: string | null }>(`/excel-files/${key}`, { effective_from, relative })
export const excelDownloadUrl = (key: string, opt?: { eff?: string | null; period?: string }) => {
  const q = new URLSearchParams()
  if (opt?.eff !== undefined) q.set('eff', opt.eff ?? 'default')
  if (opt?.period) q.set('period', opt.period)
  const qs = q.toString()
  return `${API_ROOT}${BASE}/excel-files/${key}/download${qs ? `?${qs}` : ''}`
}

export const errMsg = (e: unknown, fallback: string) => {
  const d = (e as any)?.response?.data?.detail
  return typeof d === 'string' ? d : fallback
}

// ── 電錶記錄及費用計算（仿現行 Excel 兩張工作表；版型與公式由後端模板提供）──────
export interface MeterSheetCell { v: number | string | null; f?: string | null; t?: string | null; missing?: boolean; err?: string }
export interface MeterSheetResp {
  period: string
  sheets: Record<string, Record<string, MeterSheetCell>>
  missing: Record<string, string[]>
  errors: Record<string, Record<string, string>>
  unplaced?: { date: string | null }[]
}
export const fetchMeterSheet = (period: string) => g<MeterSheetResp>('/meter-sheet', { period })
export const fetchMeterSheetExport = (period: string) =>
  apiClient.get(BASE + '/meter-sheet/export', { params: { period }, responseType: 'blob' }).then(r => r.data as Blob)
export interface KpiStyleSpec {
  styles: { font: { name?: string; sz?: number; b?: boolean; i?: boolean; color?: { rgb: string } | null }
    fill?: { type: string; fg: { rgb: string } | null }; align?: { h?: string; v?: string; wrap?: boolean }; nf?: string }[]
  cells: Record<string, number>; col_widths: Record<string, number>; row_heights: Record<string, number>; zoom?: number
}
export interface KpiRow { row: number; year: number; month: number; source: string; values: Record<string, number | string | null> }
export interface KpiAnnual { year: number; months: number; last_month: number; [k: string]: number | string | null }
export interface KpiFlag { year: number; month: number; col: string; reason: string }
export interface KpiResp {
  sheet: string; header: Record<string, number | string>; style: KpiStyleSpec
  rows: KpiRow[]; annual: KpiAnnual[]; flags: KpiFlag[]
}
export const fetchKpi = () => g<KpiResp>('/kpi')
export const saveKpiRow = (year: number, month: number, values: Record<string, unknown>) =>
  apiClient.put<{ ok: boolean }>(BASE + `/kpi/${year}/${month}`, { values }).then(r => r.data)
export const fetchKpiExport = () =>
  apiClient.get(BASE + '/kpi/export', { responseType: 'blob' }).then(r => r.data as Blob)
export const renameTenantCode = (code: string, new_code: string) =>
  put<{ ok: boolean; tenant_code: string; meters: number }>(`/tenants/${encodeURIComponent(code)}/code`, { new_code })
export const deleteTenantMeter = (code: string, mid: number) =>
  apiClient.delete<{ ok: boolean; deleted_readings: number }>(BASE + `/tenants/${encodeURIComponent(code)}/meters/${mid}`).then(r => r.data)
export const deleteMeter = (mid: number) =>
  apiClient.delete<{ ok: boolean; deleted_readings: number }>(BASE + `/meters/${mid}`).then(r => r.data)
// 刪除整個專櫃（電與水、單價與名稱版本）（2026-12-09）
export const deleteTenant = (code: string) =>
  apiClient.delete<{ ok: boolean; deleted_meters: number; deleted_readings: number }>(BASE + `/tenants/${encodeURIComponent(code)}`).then(r => r.data)
export const saveTenantMeterEffective = (code: string, mid: number, active_from: string) =>
  put<{ ok: boolean; changed: boolean }>(`/tenants/${encodeURIComponent(code)}/meters/${mid}/effective`, { active_from })

// ── 2026 水電分析六張表（utility/reports，2026-12-09）──
export type S26Source = 'db' | 'manual' | 'missing' | 'calc'
export interface S26Cell { v: number | string | null; s: S26Source }
export interface S26Col { k: string; h: string; fmt: 'int' | 'pct' | 'pct3' | 'dec2' | 'text'; text: boolean; manual: boolean }
export interface S26Row { period: string; closed: boolean; cells: Record<string, S26Cell> }
export interface S26Resp {
  tab: string; title: string; missing_text: string
  consts: { key: string; label: string; value: number | null }[]
  columns: S26Col[]; rows: S26Row[]
}
export interface S26Item { period: string; k: string; value?: number | null; text?: string | null }
export const fetchS2026 = (tab: string, year = 2026) => g<S26Resp>(`/s2026/${tab}`, { year })
export const saveS2026 = (tab: string, items: S26Item[], year = 2026) => put<S26Resp>(`/s2026/${tab}`, items, { year })
export const fetchS2026Export = (tab: string, year = 2026) =>
  apiClient.get(BASE + `/s2026/${tab}/export`, { params: { year }, responseType: 'blob' }).then(r => r.data as Blob)

// 電表請款（月結與請款 → 電表請款 TAB，2026-12-20）
export const fetchClaimMeter = (year: number) => g<any>('/claim-meter', { year })

export const fetchClaimMeterExport = (year: number) =>
  apiClient.get<Blob>(BASE + '/claim-meter/export', { params: { year }, responseType: 'blob' }).then(r => r.data)

// 水費請款（月結與請款 → 水費請款 TAB，2026-12-20）
export const fetchClaimWater = (year: number) => g<any>('/claim-water', { year })

export const fetchClaimWaterExport = (year: number) =>
  apiClient.get<Blob>(BASE + '/claim-water/export', { params: { year }, responseType: 'blob' }).then(r => r.data)

// ── 水電統計及請款附件五張表（2026-12-31）：逐格資料存於 utility_report_cells ──
export type ReportSheetKey = 'water' | 'power' | 'ac' | 'rate' | 'summary'
/** 代扣率、水電費每年一張：2026 年為 rate，2027 年起為 rate_2027 */
export type ReportSheetId = ReportSheetKey | `rate_${number}` | `summary_${number}`
export interface ReportCell { v: number | string | null; f?: string; s?: 'portal' | 'manual'; n?: string }
export interface ReportCellStyle {
  bg?: string; color?: string; b?: 1; sz?: number; h?: string; va?: string; wrap?: 1; nf?: string
  t?: number; r?: number; bb?: number; l?: number
}
export interface ReportBookResp {
  sheet: ReportSheetId; title: string
  layout: {
    max_row: number; max_col: number; widths: number[]; heights: Record<string, number>
    hidden_rows: number[]; hidden_cols: number[]; merges: [number, number, number, number][]
    styles: ReportCellStyle[]; cells: Record<string, number>
  }
  cells: Record<string, ReportCell>; editable: string[]; sections: { row: number; label: string }[]
  updated_at: string | null; fixes: { cell: string; formula: string; why: string }[]
}
export const fetchReportBookYears = () => g<{ years: number[]; current: number }>('/report-book-years')
export const fetchReportBook = (sheet: ReportSheetId) => g<ReportBookResp>(`/report-book/${sheet}`)
export const saveReportCell = (sheet: ReportSheetId, cell: string, value: string | null) =>
  put<ReportBookResp>(`/report-book/${sheet}/cell`, { cell, value })
export const fetchReportBookExport = (sheet: ReportSheetId) =>
  apiClient.get(BASE + `/report-book/${sheet}/export`, { responseType: 'blob' }).then(r => r.data as Blob)
