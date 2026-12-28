/**
 * 商場與飯店水電管理 › 抄表工作台（月表輸入，2026-11-30 改版；docs/SPEC_utility_billing.md §15.12）
 *
 * 依日期登打：不預先開日期，「＋抄表日」或貼上／匯入時才建立；月用量＝本月最後一筆 − 上月最後一筆。
 * 全棟：列＝日期、欄＝電錶（欄序與現行 Excel 抄錶 Sheet 相同），格子下方小字為日均（＝與上一筆的區間用量 ÷ 天數）。
 * 專櫃電：列＝專櫃，欄＝抄表日×電錶（MGL／MEL，同現行 Excel 1MGL 1MEL 排法）；專櫃水：列＝專櫃，欄＝抄表日×水錶（2026-12-01 拆分，各自獨立場次）。可貼上 Excel 一欄或一塊，抄表日可改。
 * 基地台／台水：列＝電錶、欄＝日期（錶多日期少）。
 * 從 Excel 貼上整塊（抄錶 Sheet、空調箱電表 Sheet 原樣，或依畫面欄序）；匯入抄錶 Sheet（上傳→預覽→確認）。
 * 存檔即驗證（V-R）；雙擊格子看明細與設定已歸零／無法抄讀／備註；點錶號看歷史長條圖。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ClipboardEvent as ReactClipboardEvent, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert, Button, Card, Checkbox, ConfigProvider, DatePicker, Descriptions, Drawer, Dropdown, Empty, Input, InputNumber, Modal,
  Popover, Segmented, Select, Space, Spin, Table, Tag, Tooltip, Typography, message,
} from 'antd'
import type { ColumnsType, ColumnType } from 'antd/es/table'
import {
  CalendarOutlined, DeleteOutlined, EditOutlined, FileExcelOutlined, FullscreenExitOutlined, FullscreenOutlined, MoreOutlined,
  PlusOutlined, SaveOutlined, SnippetsOutlined,
} from '@ant-design/icons'
import dayjs from 'dayjs'
import {
  errMsg, fetchMatrix, saveMatrix, type MatrixCell, type MatrixCellInput, type MatrixMeter, type MatrixResp, type MatrixSaveBody,
  type TaskType, fetchInputs, saveInputs,
} from '@/api/utility'
import { ACCENT, BRAND, ExcelRefTag, STATUS_META, StatusTag, UtilityHeader, fmt, thousandsProps, useUtilityPeriod } from '../common'
import MeterHistoryDrawer from '../MeterHistoryDrawer'
import ImportSheetModal from './ImportSheetModal'
import EvPanel from './EvPanel'

const { Text } = Typography
const TASKS: { value: string; label: string }[] = [
  { value: 'building', label: '全棟電錶' }, { value: 'building_water', label: '全棟水錶' }, { value: 'tenant_power', label: '專櫃電' }, { value: 'tenant_water', label: '專櫃水' },
  { value: 'external', label: '基地台' }, { value: 'water_bill', label: '台水計費' }, { value: 'ev', label: '充電椿' },
]
const UNREADABLE = ['被遮蔽／無法進入', '錶面損壞', '錶已更換', '停用中', '其他（備註說明）']
const WD = '日一二三四五六'
const GROUP_LABEL: Record<string, string> = { thai6: '泰市場', hotel_sub: '飯店（宴會廳／花園）', public: '公共用電', acbox: '空調箱', ext: '基地台' }

type CellEdit = MatrixCellInput | null   // null＝清除
type RowKey = string                      // 既有列＝原日期；新增列＝'new:' + 日期

interface ViewRow { key: RowKey; date: string; isNew: boolean; orig?: string; isStart?: boolean }
interface TenantRow { code: string; brand: string | null; byS: Record<string, MatrixMeter> }   // 專櫃列：byS＝MGL／MEL／水 對應的電錶

const isoToday = () => dayjs().format('YYYY-MM-DD')
const wd = (d: string) => WD[dayjs(d).day()]
// 錶號尾碼：T-E:1-01:MGL → MGL；專櫃水錶（TW:）→ 水
const suffixOf = (m: MatrixMeter) => (m.kind === 'tenant_water' ? '水' : (m.code.split(':').pop() ?? m.code))
const suffixRank = (s: string) => (s === 'MGL' ? 0 : s === 'MEL' ? 1 : s === '水' ? 9 : 5)

export default function UtilityReadingsPage() {
  const ps = useUtilityPeriod()
  const [sp, setSp] = useSearchParams()
  // 2026-12-01：專櫃拆成專櫃電／專櫃水；舊連結 tenant_mid（季節加抄，僅電）併入專櫃電
  const rawTask = (sp.get('task') as string) || 'building'
  const view = rawTask === 'tenant_mid' ? 'tenant_power' : rawTask   // building_water：全棟的水錶檢視（同一批全棟場次，只顯示水錶）
  const task: TaskType = view === 'building_water' ? 'building' : (view as TaskType)
  const focusMeter = sp.get('meter')
  const [data, setData] = useState<MatrixResp | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [edits, setEdits] = useState<Record<RowKey, Record<string, CellEdit>>>({})
  const [added, setAdded] = useState<string[]>([])
  const [moves, setMoves] = useState<Record<string, string>>({})
  const [deletes, setDeletes] = useState<string[]>([])
  const [hist, setHist] = useState<MatrixMeter | null>(null)
  const [evDirty, setEvDirty] = useState(0)   // 充電椿面板未存檔筆數（切換 TAB 前提醒）
  const [cellOpen, setCellOpen] = useState<{ row: ViewRow; meter: MatrixMeter } | null>(null)
  const [pasteOpen, setPasteOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [q, setQ] = useState('')
  const wrapRef = useRef<HTMLDivElement>(null)
  const [nativeFs, setNativeFs] = useState(false)
  const [pseudoFs, setPseudoFs] = useState(false)
  const isFs = nativeFs || pseudoFs
  const popupRoot = () => wrapRef.current ?? document.body
  const [msg, msgCtx] = message.useMessage({ getContainer: popupRoot })
  const [modal, modalCtx] = Modal.useModal()
  const inputs = useRef<Record<string, HTMLInputElement | null>>({})
  // 基地台／台水計費：依 Excel 排法，列＝抄表日，每支錶兩欄「讀數｜日用量」
  const splitGrid = task === 'external' || task === 'water_bill'
  const unitLabel = task === 'water_bill' ? 'M³' : '度'
  const transposed = task !== 'building' && !splitGrid
  const tenantGrid = task === 'tenant_power' || task === 'tenant_water'   // 專櫃電／專櫃水：列＝專櫃、欄＝抄表日×電錶（電：MGL／MEL；水：水）

  const dirtyCount = useMemo(() => Object.values(edits).reduce((a, r) => a + Object.keys(r).length, 0)
    + added.length + Object.keys(moves).length + deletes.length, [edits, added, moves, deletes])

  const reset = () => { setEdits({}); setAdded([]); setMoves({}); setDeletes([]) }
  const load = useCallback(() => {
    if (!ps.period || task === 'ev') return
    setLoading(true)
    fetchMatrix(ps.period, task).then(r => { setData(view === 'building_water' ? { ...r, meters: r.meters.filter(m => m.kind === 'water') } : r); reset() }).catch(e => msg.error(errMsg(e, '讀取失敗'))).finally(() => setLoading(false))
  }, [ps.period, task, view]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])

  // ── 基地台單價（TAB＝基地台）：每月各業者單價手動輸入，存為當月 inputs（ext_price:{業者}）──
  const [extPrices, setExtPrices] = useState<Record<string, number | null>>({})
  const [extDraft, setExtDraft] = useState<Record<string, number | null>>({})
  const [extClosed, setExtClosed] = useState(false)
  const [extSaving, setExtSaving] = useState(false)
  useEffect(() => {
    if (task !== 'external' || !ps.period) return
    fetchInputs(ps.period).then(x => { setExtPrices(x.ext_prices ?? {}); setExtDraft({}); setExtClosed(x.closed) }).catch(() => undefined)
  }, [task, ps.period])

  useEffect(() => {
    const onChange = () => setNativeFs(!!wrapRef.current && document.fullscreenElement === wrapRef.current)
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setPseudoFs(false) }
    document.addEventListener('fullscreenchange', onChange); window.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('fullscreenchange', onChange); window.removeEventListener('keydown', onKey) }
  }, [])
  useEffect(() => {   // 離開頁面前提醒未存檔
    const h = (e: BeforeUnloadEvent) => { if (dirtyCount || evDirty) { e.preventDefault(); e.returnValue = '' } }
    window.addEventListener('beforeunload', h); return () => window.removeEventListener('beforeunload', h)
  }, [dirtyCount, evDirty])
  const toggleFs = async () => {
    if (isFs) { if (document.fullscreenElement) await document.exitFullscreen().catch(() => undefined); setPseudoFs(false); return }
    try { await wrapRef.current?.requestFullscreen(); return } catch { /* 改用頁內滿版 */ }
    setPseudoFs(true)
  }

  const guard = (fn: () => void) => dirtyCount + evDirty
    ? modal.confirm({ title: '有未存檔的修改', content: '切換後未存檔的修改會遺失，確定嗎？', getContainer: popupRoot, onOk: fn })
    : fn()
  const setTask = (t: TaskType) => guard(() => { const n = new URLSearchParams(sp); n.set('task', t); n.delete('meter'); setSp(n) })

  // ── 列（日期）與電錶 ───────────────────────────────────────────────────────
  const rows: ViewRow[] = useMemo(() => {
    if (!data) return []
    const ex = data.rows.filter(r => !deletes.includes(r.date)).map(r => ({ key: r.date, date: moves[r.date] ?? r.date, isNew: false, orig: r.date }))
    const nw = added.map(d => ({ key: `new:${d}`, date: d, isNew: true }))
    // 上月月底缺任何一支電錶的讀數（含上月完全沒資料）：最上面加一列可輸入的「上月最後一天（起算）」，已有的值顯示在格內、缺的可直接填，存檔寫入上月（2026-11-30 15:57；2026-11-30 16:20 改為缺任一支即顯示）
    // 起算列日期＝上月最後一筆的抄表日（2026-12-09，原為日曆月底 09/30）；上月沒資料時才退回日曆月底
    // 基地台／台水計費（Excel 排法）一律保留「上月最後」可輸入列，對應 Excel 的月底那一列
    const needStart = !data.start || tenantGrid || splitGrid || data.meters.some(m => data.start!.cells[String(m.id)]?.face == null)
    const st: ViewRow[] = needStart ? [{ key: 'start', date: data.start?.date ?? dayjs(`${data.period}-01`).subtract(1, 'day').format('YYYY-MM-DD'), isNew: true, isStart: true }] : []
    return [...st, ...[...ex, ...nw].sort((a, b) => a.date.localeCompare(b.date))]
  }, [data, added, moves, deletes, tenantGrid, splitGrid])
  const rowCells = useMemo(() => Object.fromEntries((data?.rows ?? []).map(r => [r.date, r.cells])), [data])
  const meters = useMemo(() => (data?.meters ?? []).filter(m => !q || `${m.code} ${m.name} ${m.brand_name ?? ''} ${m.tenant_code ?? ''}`.toLowerCase().includes(q.toLowerCase())), [data, q])
  // 專櫃：依專櫃代碼分列；欄＝MGL／MEL（電錶）與水（水錶）
  const tenantRows: TenantRow[] = useMemo(() => {
    const out: TenantRow[] = []; const byCode = new Map<string, TenantRow>()
    meters.forEach(m => {
      if (!m.tenant_code) return
      let t = byCode.get(m.tenant_code)
      if (!t) { t = { code: m.tenant_code, brand: m.brand_name, byS: {} }; byCode.set(m.tenant_code, t); out.push(t) }
      t.byS[suffixOf(m)] = m
    })
    return out
  }, [meters])
  const suffixes: string[] = useMemo(() => {
    const set = new Set(meters.filter(m => m.tenant_code).map(suffixOf))
    return [...set].sort((a, b) => suffixRank(a) - suffixRank(b) || a.localeCompare(b))
  }, [meters])

  const cellOf = (r: ViewRow, mid: number): MatrixCell | undefined =>
    r.isStart ? data?.start?.cells[String(mid)] : (r.orig ? rowCells[r.orig]?.[String(mid)] : undefined)
  const editOf = (r: ViewRow, mid: number): CellEdit | undefined => edits[r.key]?.[String(mid)]
  const faceOf = (r: ViewRow, mid: number): number | null => {
    const e = editOf(r, mid)
    if (e !== undefined) return e === null ? null : e.face
    return cellOf(r, mid)?.face ?? null
  }
  const setCell = (r: ViewRow, mid: number, v: CellEdit) => setEdits(prev => ({ ...prev, [r.key]: { ...(prev[r.key] ?? {}), [String(mid)]: v } }))
  const baseEdit = (r: ViewRow, mid: number): MatrixCellInput => {
    const e = editOf(r, mid); const c = cellOf(r, mid)
    if (e) return e
    return { face: c?.face ?? null, rollover: c?.rollover ?? false, unreadable_reason: c?.unreadable_reason ?? null, note: c?.note ?? null }
  }

  // 區間用量（×倍率）與天數：天數＝本筆日期 − 基準日期（基準＝上一筆有值的列；都沒有則為上月最後）
  // 日均＝區間用量 ÷ 天數（與後端 R06 同一定義）。已存檔的格子用累計值（含錶頭歸零換算）；尚未存檔的編輯只能用面值暫算
  const diffInfo = (idx: number, m: MatrixMeter): { d: number; days: number } | null => {
    const cur = faceOf(rows[idx], m.id)
    if (cur === null) return null
    const curSaved = editOf(rows[idx], m.id) === undefined
    const curDate = rows[idx].date
    for (let j = idx - 1; j >= 0; j--) {
      const p = faceOf(rows[j], m.id)
      if (p !== null) {
        const prevSaved = editOf(rows[j], m.id) === undefined
        const cc = cellOf(rows[idx], m.id)?.cumulative ?? null
        const pc = cellOf(rows[j], m.id)?.cumulative ?? null
        const days = dayjs(curDate).diff(dayjs(rows[j].date), 'day')
        if (curSaved && prevSaved && cc !== null && pc !== null) return { d: (cc - pc) * m.multiplier, days }
        return { d: (cur - p) * m.multiplier, days }
      }
    }
    const stCell = data?.start?.cells[String(m.id)]
    const stDate = data?.start?.date ?? dayjs(`${data?.period}-01`).subtract(1, 'day').format('YYYY-MM-DD')
    const days = dayjs(curDate).diff(dayjs(stDate), 'day')
    if (curSaved && stCell?.cumulative != null && cellOf(rows[idx], m.id)?.cumulative != null)
      return { d: (cellOf(rows[idx], m.id)!.cumulative! - stCell.cumulative) * m.multiplier, days }
    const st = stCell?.face
    return st == null ? null : { d: (cur - st) * m.multiplier, days }
  }
  const monthUsage = (m: MatrixMeter): { v: number | null; partial: boolean } => {
    const valAt = (r: ViewRow): number | null => {
      const e = editOf(r, m.id); const c = cellOf(r, m.id)
      return e !== undefined ? (e === null ? null : e.face) : (c?.cumulative ?? null)
    }
    const body = rows.filter(r => !r.isStart)
    const startRow = rows.find(r => r.isStart)
    const st = data?.start?.cells[String(m.id)]?.cumulative ?? (startRow ? valAt(startRow) : null)
    let last: number | null = null; let first: number | null = null
    for (let j = body.length - 1; j >= 0; j--) { const v = valAt(body[j]); if (v !== null) { last = v; break } }
    for (let j = 0; j < body.length; j++) { const v = valAt(body[j]); if (v !== null) { first = v; break } }
    if (last === null) return { v: null, partial: false }
    if (st !== null) return { v: (last - st) * m.multiplier, partial: false }
    return { v: first === null ? null : (last - first) * m.multiplier, partial: true }
  }
  const usageText = (m: MatrixMeter) => {
    const u = monthUsage(m)
    if (u.v === null) return <Text type="secondary">—</Text>
    return u.partial
      ? <Tooltip title="缺上月月底起算值：暫以本月第一筆到最後一筆計算，補上起算值後才是正確月用量"><Text type="warning">{fmt(u.v, 1)}*</Text></Tooltip>
      : <Text strong>{fmt(u.v, 1)}</Text>
  }

  // ── 鍵盤：Enter／↓ 往下一格、↑ 往上一格（全棟＝下一個日期；轉置＝下一支錶） ─────────
  const keyOf = (rk: RowKey, mid: number) => `${rk}|${mid}`
  const move = (rk: RowKey, mid: number, dir: 1 | -1) => {
    if (tenantGrid) {   // 專櫃：Enter／↓↑ 換到下一個／上一個專櫃（同一種電錶欄）
      const mt = meters.find(x => x.id === mid); const sx = mt ? suffixOf(mt) : ''
      const i = tenantRows.findIndex(t => t.byS[sx]?.id === mid); const nm = tenantRows[i + dir]?.byS[sx]
      if (nm) inputs.current[keyOf(rk, nm.id)]?.focus()
      return
    }
    if (!transposed) {
      const i = rows.findIndex(r => r.key === rk); const nx = rows[i + dir]
      if (nx) inputs.current[keyOf(nx.key, mid)]?.focus()
    } else {
      const i = meters.findIndex(m => m.id === mid); const nx = meters[i + dir]
      if (nx) inputs.current[keyOf(rk, nx.id)]?.focus()
    }
  }

  const readOnly = !data || data.closed

  // 直接在格子 Ctrl+V（2026-11-30 15:48）：複製 Excel 一長條（或一塊）數字，從這一格往下（往右）依畫面順序填入
  // 專櫃貼上：往下＝下一個專櫃、往右＝同一抄表日的 MGL→MEL→水，再下一個抄表日（與 Excel 欄序一致）
  const pasteTenantGrid = (ev: ReactClipboardEvent, r: ViewRow, m: MatrixMeter) => {
    const text = ev.clipboardData.getData('text/plain')
    if (!/[\t\n]/.test(text.trim())) return   // 單一值：交給輸入框原本的貼上
    ev.preventDefault()
    const grid = text.replace(/\r/g, '').replace(/\n+$/, '').split('\n').map(l => l.split('\t'))
    const s0 = suffixOf(m)
    const ti = tenantRows.findIndex(t => t.byS[s0]?.id === m.id)
    const cols = rows.flatMap(x => suffixes.map(sx => ({ rk: x.key as RowKey, s: sx })))
    const ci = cols.findIndex(c => c.rk === r.key && c.s === s0)
    if (ti < 0 || ci < 0) return
    let filled = 0, skipped = 0, overflow = 0
    const patch: Record<RowKey, Record<string, CellEdit>> = {}
    grid.forEach((cells, i) => cells.forEach((raw, j) => {
      const t = raw.replace(/,/g, '').trim()
      if (!t) return
      const n = Number(t)
      if (!Number.isFinite(n)) { skipped++; return }
      const tr = tenantRows[ti + i]; const c = cols[ci + j]
      if (!tr || !c) { overflow++; return }
      const mt = tr.byS[c.s]
      if (!mt) { skipped++; return }   // 這個專櫃沒有這種錶
      const row = rows.find(x => x.key === c.rk)!
      ;(patch[c.rk] ??= {})[String(mt.id)] = { ...baseEdit(row, mt.id), face: n }
      filled++
    }))
    setEdits(prev => {
      const nx = { ...prev }
      Object.entries(patch).forEach(([k, cells]) => { nx[k] = { ...(nx[k] ?? {}), ...cells } })
      return nx
    })
    const tail = [skipped && `${skipped} 格不是數字或該專櫃沒有此錶，已略過`, overflow && '超出畫面（專櫃或抄表日不夠）'].filter(Boolean).join('；')
    ;(overflow || skipped ? msg.warning : msg.success)(`已貼上 ${filled} 格（尚未存檔）${tail ? '；' + tail : ''}`)
  }
  const pasteIntoCell = (ev: ReactClipboardEvent, r: ViewRow, m: MatrixMeter) => {
    if (tenantGrid) return pasteTenantGrid(ev, r, m)
    const text = ev.clipboardData.getData('text/plain')
    if (!/[\t\n]/.test(text.trim())) return            // 單一值：交給輸入框原本的貼上
    ev.preventDefault()
    const lines = text.replace(/\r/g, '').replace(/\n+$/, '').split('\n')
    const grid = lines.map(l => l.split('\t'))
    const down: (string | number)[] = transposed ? meters.map(x => x.id) : rows.map(x => x.key)    // 往下的順序
    const right: (string | number)[] = transposed ? rows.map(x => x.key) : meters.map(x => x.id)   // 往右的順序
    const d0 = transposed ? down.indexOf(m.id) : down.indexOf(r.key)
    const r0 = transposed ? right.indexOf(r.key) : right.indexOf(m.id)
    let filled = 0, skipped = 0, overflow = 0
    const patch: Record<RowKey, Record<string, CellEdit>> = {}
    grid.forEach((cols, i) => cols.forEach((raw, j) => {
      const t = raw.replace(/,/g, '').trim()
      if (!t) return
      const n = Number(t)
      if (!Number.isFinite(n)) { skipped++; return }
      const dk = down[d0 + i]; const rk2 = right[r0 + j]
      if (dk === undefined || rk2 === undefined) { overflow++; return }
      const rowKey = (transposed ? rk2 : dk) as RowKey
      const mid = String(transposed ? dk : rk2)
      const row = rows.find(x => x.key === rowKey)!
      const base = baseEdit(row, Number(mid))
      ;(patch[rowKey] ??= {})[mid] = { ...base, face: n }
      filled++
    }))
    setEdits(prev => {
      const n = { ...prev }
      Object.entries(patch).forEach(([k, cells]) => { n[k] = { ...(n[k] ?? {}), ...cells } })
      return n
    })
    const tail = [skipped && `${skipped} 格不是數字已略過`, overflow && `${overflow} 格超出畫面（${transposed ? '電錶' : '日期'}不夠，請先「＋抄表日」）`].filter(Boolean).join('；')
    ;(overflow || skipped ? msg.warning : msg.success)(`已貼上 ${filled} 格（尚未存檔）${tail ? '；' + tail : ''}`)
  }
  const renderCell = (r: ViewRow, m: MatrixMeter, idx: number, part: 'both' | 'value' | 'diff' = 'both') => {
    const c = cellOf(r, m.id); const e = editOf(r, m.id)
    const st = e !== undefined ? null : (c?.status ?? null)
    const meta = st ? STATUS_META[st] : null
    const unread = e !== undefined ? e?.unreadable_reason : c?.unreadable_reason
    const info = diffInfo(idx, m)
    const d = info?.d ?? null
    const dayAvg = info && info.days > 0 ? info.d / info.days : null
    const avgTip = info ? (info.days > 0 ? `日均 = 區間用量 ÷ 天數：${fmt(info.d, 1)} ÷ ${info.days} 天` : '同日（天數為 0），不計算日均') : undefined
    // 空白且可輸入的格子：淡藍底＋內框，並顯示「輸入」提示；已有值或已編輯的格子維持原樣
    const blank = !readOnly && !unread && e === undefined && faceOf(r, m.id) == null && !meta
    if (part === 'diff') {
      // 日用量欄：起算列以 ✕ 表示不計，其餘為日均（區間用量 ÷ 天數）
      return (
        <div title={avgTip} style={{ textAlign: 'right', lineHeight: '26px', color: d !== null && d < 0 ? '#cf1322' : undefined }}>
          {r.isStart ? <Text type="secondary">✕</Text> : dayAvg === null ? <Text type="secondary">—</Text> : fmt(dayAvg, 1)}
        </div>
      )
    }
    const tip = [c?.warn_text, unread && `無法抄讀：${unread}`, (e?.note ?? c?.note) && `備註：${e?.note ?? c?.note}`, e !== undefined && '未存檔'].filter(Boolean).join('；')
    return (
      <Tooltip key={keyOf(r.key, m.id)} title={tip || undefined} mouseEnterDelay={0.4}>
        <div onDoubleClick={() => setCellOpen({ row: r, meter: m })} onPaste={ev => !readOnly && pasteIntoCell(ev, r, m)}
          style={{ background: e !== undefined ? '#e6f4ff' : meta?.bg ?? (blank ? '#f0f7ff' : undefined), boxShadow: blank ? 'inset 0 0 0 1px #91caff' : undefined, borderLeft: `3px solid ${e !== undefined ? ACCENT : meta?.border ?? 'transparent'}`, padding: '1px 2px' }}>
          {unread ? <Tag color="purple" style={{ margin: 0, fontSize: 11 }}>無法抄讀</Tag> : (
            <InputNumber {...thousandsProps} ref={el => { inputs.current[keyOf(r.key, m.id)] = el as unknown as HTMLInputElement }} size="small" variant="borderless"
              controls={false} disabled={readOnly} value={faceOf(r, m.id)} placeholder={blank ? '輸入' : undefined} style={{ width: '100%' }} precision={cellPrecision(m)}
              onChange={v => setCell(r, m.id, { ...baseEdit(r, m.id), face: v === null || v === undefined ? null : Number(v) })}
              onPressEnter={() => move(r.key, m.id, 1)}
              onKeyDown={ev => { if (ev.key === 'ArrowDown') { ev.preventDefault(); move(r.key, m.id, 1) } if (ev.key === 'ArrowUp') { ev.preventDefault(); move(r.key, m.id, -1) } }} />
          )}
          {part === 'both' && (
          <div title={avgTip} style={{ fontSize: 10, color: d !== null && d < 0 ? '#cf1322' : '#999', textAlign: 'right', lineHeight: '12px', minHeight: 12 }}>
            {d === null ? '' : dayAvg === null ? '—' : fmt(dayAvg, 1)}
            {(c?.note || e?.note) && <span style={{ color: ACCENT, marginLeft: 3 }}>●</span>}
          </div>
          )}
        </div>
      </Tooltip>
    )
  }

  // ── 日期操作 ─────────────────────────────────────────────────────────────
  const periodStart = ps.period ? dayjs(`${ps.period}-01`) : dayjs()
  const usedDates = new Set(rows.map(r => r.date))
  // 2026-12-13：Samuel 決定允許未來日期（2027-01 可先登打）；原規則 d.isAfter(dayjs(), 'day') 已移除
  const disabledDate = (d: dayjs.Dayjs) => d.format('YYYY-MM') !== ps.period || usedDates.has(d.format('YYYY-MM-DD'))
  const addDate = (d: string) => {
    if (usedDates.has(d)) { msg.info(`${d} 已在表上`); return }
    setAdded(a => [...a, d])
    setTimeout(() => { const m0 = meters[0]; if (m0) inputs.current[keyOf(`new:${d}`, m0.id)]?.focus() }, 200)
  }
  const defaultNewDate = () => {
    const t = isoToday()
    if (t.startsWith(ps.period) && !usedDates.has(t)) return dayjs(t)
    return undefined
  }
  const changeDate = (r: ViewRow, to: string) => {
    if (r.isNew) { setAdded(a => a.map(x => (x === r.date ? to : x))); setEdits(e => { if (!e[r.key]) return e; const n = { ...e }; n[`new:${to}`] = n[r.key]; delete n[r.key]; return n }) }
    else setMoves(m => ({ ...m, [r.orig!]: to }))
  }
  const removeRow = (r: ViewRow) => {
    if (r.isNew) { setAdded(a => a.filter(x => x !== r.date)); setEdits(e => { const n = { ...e }; delete n[r.key]; return n }); return }
    modal.confirm({ title: `刪除 ${r.date} 這一天的全部讀數？`, content: '存檔後才會真的刪除，並留異動紀錄。', getContainer: popupRoot,
      okButtonProps: { danger: true }, onOk: () => setDeletes(d => [...d, r.orig!]) })
  }
  const renderHead = (m: MatrixMeter) => (
    <div style={{ lineHeight: 1.2, background: m.code === focusMeter ? '#fff7e6' : undefined }}>
      <Tooltip title="看歷史度數"><a onClick={() => setHist(m)} style={{ fontWeight: 600, color: ACCENT }}>{m.code}</a></Tooltip>
      {/* 欄位後面的「?」：最近一期現行 Excel 的檔名、路徑與儲存格（2026-11-30 16:50） */}
      <span style={{ marginLeft: 4 }}><ExcelRefTag link={m.excel_ref} /></span>
      <div style={{ fontSize: 11, color: '#666', fontWeight: 400, whiteSpace: 'normal' }}>{m.brand_name ? `${m.brand_name} ` : ''}{m.name}</div>
      {m.multiplier !== 1 && <div style={{ fontSize: 10, color: '#999', fontWeight: 400 }}>×{m.multiplier}</div>}
    </div>
  )

  // ── 存檔 ─────────────────────────────────────────────────────────────────
  const doSave = async () => {
    if (!data || !dirtyCount) return
    // 新增的抄表日即使沒有讀數也送出（keep），存檔後保留（2026-12-28）
    const body: MatrixSaveBody = {
      moves: Object.entries(moves).map(([from, to]) => ({ from, to })), deletes,
      rows: rows.filter(r => (r.isNew && !r.isStart) || Object.keys(edits[r.key] ?? {}).length > 0)
        .map(r => ({ date: r.date, cells: edits[r.key] ?? {}, ...(r.isNew && !r.isStart ? { keep: true } : {}) })),
    }
    setSaving(true)
    try {
      const res = await saveMatrix(ps.period, task, body)
      setData(res.matrix); reset()
      const bad = res.matrix.rows.flatMap(r => Object.values(r.cells)).filter(c => c.status === 'warn' || c.status === 'error').length
      const s = res.stat
      const txt = `已存檔：${s.set} 格${s.cleared ? `、清除 ${s.cleared}` : ''}${s.moved ? `、改日期 ${s.moved}` : ''}${s.deleted ? `、刪除 ${s.deleted} 天` : ''}`
      const all = s.blank ? `${txt}、空白抄表日 ${s.blank} 天` : txt
      bad ? msg.warning(`${all}；本月有 ${bad} 格需確認（黃／紅底）`) : msg.success(all)
    } catch (e) { msg.error(errMsg(e, '存檔失敗')) } finally { setSaving(false) }
  }

  // ── 表格欄位 ─────────────────────────────────────────────────────────────
  const groupedMeterCols = (render: (m: MatrixMeter) => ColumnType<any>): ColumnsType<any> => {
    const out: ColumnsType<any> = []
    let cur: { key: string; children: ColumnType<any>[] } | null = null
    meters.forEach(m => {
      const g = GROUP_LABEL[m.group_key ?? ''] ?? (m.kind === 'water' ? '水錶' : '')
      if (!g) { cur = null; out.push(render(m)); return }
      if (!cur || cur.key !== g) { cur = { key: g, children: [] }; out.push({ title: g, key: `g-${g}-${m.id}`, children: cur.children } as any) }
      cur.children.push(render(m))
    })
    return out
  }

  const buildingColumns: ColumnsType<ViewRow> = [
    { title: '抄表日', key: 'date', fixed: 'left', width: 150, render: (_: unknown, r: ViewRow) => <DateCell r={r} readOnly={readOnly} movedFrom={r.orig && moves[r.orig] ? r.orig : undefined}
        isBillingDay={data?.last_date === r.date && !r.isNew} disabledDate={disabledDate} popupRoot={popupRoot}
        onChange={to => changeDate(r, to)} onRemove={() => removeRow(r)} noRowActions={view === 'building_water'} /> },
    ...groupedMeterCols(m => ({
      title: renderHead(m), key: `m${m.id}`, width: 112,
      render: (_: unknown, r: ViewRow, idx: number) => renderCell(r, m, idx),
    })),
  ]

  // 專櫃欄位：專櫃 | 每個抄表日 → MGL／MEL／水 | 月用量 → MGL／MEL／水
  const tenantColumns: ColumnsType<TenantRow> = [
    { title: '專櫃', key: 'tenant', fixed: 'left', width: 170, render: (_: unknown, t: TenantRow) => {
        const first = Object.values(t.byS)[0]
        // 名稱只在「主檔設定 › 專櫃主檔」修改，月表唯讀顯示
        return (
          <div style={{ lineHeight: 1.2 }}>
            <a onClick={() => first && setHist(first)} style={{ fontWeight: 600, color: ACCENT }}>{t.code}</a>
            {first && <span style={{ marginLeft: 4 }}><ExcelRefTag link={first.excel_ref} /></span>}
            <div style={{ fontSize: 11, color: '#666', whiteSpace: 'normal' }}>{t.brand || '（未命名）'}</div>
          </div>
        ) } },
    ...rows.map((r, idx) => ({
      title: <DateCell r={r} readOnly={readOnly} movedFrom={r.orig && moves[r.orig] ? r.orig : undefined}
        isBillingDay={data?.last_date === r.date && !r.isNew} disabledDate={disabledDate} popupRoot={popupRoot}
        onChange={to => changeDate(r, to)} onRemove={() => removeRow(r)} noRowActions={view === 'building_water'} />,
      key: r.key, align: 'center' as const,
      children: suffixes.map(sx => ({ title: sx, key: `${r.key}|${sx}`, width: 100, align: 'right' as const,
        render: (_: unknown, t: TenantRow) => (t.byS[sx] ? renderCell(r, t.byS[sx], idx) : null) })),
    })),
    { title: '月用量', key: 'usage', align: 'center' as const,
      children: suffixes.map(sx => ({ title: sx, key: `u|${sx}`, width: 100, align: 'right' as const,
        render: (_: unknown, t: TenantRow) => (t.byS[sx] ? usageText(t.byS[sx]) : null) })) },
  ]

  const transposedColumns: ColumnsType<MatrixMeter> = [
    { title: '錶', key: 'meter', fixed: 'left', width: 200, render: (_: unknown, m: MatrixMeter) => renderHead(m) },
    { title: <span>上月最後<br /><Text type="secondary" style={{ fontSize: 11 }}>{data?.start?.date ?? '無'}</Text></span>, key: 'start', width: 110, align: 'right',
      render: (_: unknown, m: MatrixMeter) => <Text type="secondary">{fmt(data?.start?.cells[String(m.id)]?.face ?? null, m.decimals ?? 0)}</Text> },
    ...rows.map((r, idx) => ({
      title: <DateCell r={r} readOnly={readOnly} movedFrom={r.orig && moves[r.orig] ? r.orig : undefined}
        isBillingDay={data?.last_date === r.date && !r.isNew} disabledDate={disabledDate} popupRoot={popupRoot}
        onChange={to => changeDate(r, to)} onRemove={() => removeRow(r)} noRowActions={view === 'building_water'} />, key: r.key, width: 140,
      render: (_: unknown, m: MatrixMeter) => renderCell(r, m, idx),
    })),
    { title: '月用量', key: 'usage', width: 110, align: 'right', fixed: 'right',
      render: (_: unknown, m: MatrixMeter) => usageText(m) },
  ]

  const splitColumns: ColumnsType<ViewRow> = [
    buildingColumns[0],
    ...meters.map(m => ({
      title: renderHead(m), key: `g${m.id}`, width: 220,
      children: [
        { title: '讀數', key: `v${m.id}`, width: 110, align: 'right' as const,
          render: (_: unknown, r: ViewRow, idx: number) => renderCell(r, m, idx, 'value') },
        { title: `${task === 'external' ? '月用量' : '日用量'}(${unitLabel})`, key: `d${m.id}`, width: 110, align: 'right' as const,
          render: (_: unknown, r: ViewRow, idx: number) => renderCell(r, m, idx, 'diff') },
      ],
    })),
  ]
  const splitSummary = () => (
    <Table.Summary fixed="top">
      <Table.Summary.Row style={{ background: '#f6ffed' }}>
        <Table.Summary.Cell index={0}><Text strong style={{ color: BRAND }}>月用量</Text></Table.Summary.Cell>
        {meters.flatMap((m, i) => [
          <Table.Summary.Cell key={`v${m.id}`} index={1 + 2 * i} align="right"><Text type="secondary">—</Text></Table.Summary.Cell>,
          <Table.Summary.Cell key={`d${m.id}`} index={2 + 2 * i} align="right">{usageText(m)}</Table.Summary.Cell>,
        ])}
      </Table.Summary.Row>
    </Table.Summary>
  )

  // ── 基地台小計（TAB＝基地台）：依電信業者（billing_group）彙總月用量；金額＝合計度數×單價，四捨五入到元 ──
  type ExtRow = { key: string; label: string; kind: 'meter' | 'sub' | 'total'; kwh: number | null; partial: boolean; group?: string }
  const CARRIER: Record<string, string> = { CHT: '中華電信', TWM: '台灣大哥大' }
  const extPriceOf = (g: string): number | null => (g in extDraft ? extDraft[g] : (extPrices[g] ?? null))
  const extRows: ExtRow[] = []
  {
    const order: string[] = []
    const by: Record<string, MatrixMeter[]> = {}
    for (const mt of meters) { const g = mt.billing_group ?? mt.code; if (!by[g]) { by[g] = []; order.push(g) }; by[g].push(mt) }
    for (const g of order) {
      const items = by[g].map(mt => ({ mt, u: monthUsage(mt) }))
      items.forEach(({ mt, u }) => extRows.push({ key: `m-${mt.id}`, kind: 'meter', label: mt.name, kwh: u.v, partial: u.partial }))
      const vals = items.map(x => x.u.v).filter((v): v is number => v !== null)
      extRows.push({ key: `sub-${g}`, kind: 'sub', group: g, label: `${CARRIER[g] ?? g} 小計`,
        kwh: vals.length ? vals.reduce((a, b) => a + b, 0) : null, partial: items.some(x => x.u.v === null || x.u.partial) })
    }
  }
  const extAmt = (r: ExtRow): number | null => {
    if (r.group === undefined || r.kwh === null) return null
    const p = extPriceOf(r.group)
    return p === null ? null : Math.round(r.kwh * p)
  }
  const subRows = extRows.filter(r => r.kind === 'sub')
  const subAmts = subRows.map(extAmt)
  const extTotalAmt = subAmts.length && subAmts.every(a => a !== null) ? subAmts.reduce<number>((a, b) => a + (b as number), 0) : null
  const extTotalKwh = subRows.some(r => r.kwh !== null) ? subRows.reduce((a, r) => a + (r.kwh ?? 0), 0) : null
  const extRowsAll: ExtRow[] = [...extRows, { key: 'total', kind: 'total', label: '使用電力合計', kwh: extTotalKwh, partial: subRows.some(r => r.partial) }]
  const saveExtPrices = async () => {
    if (!ps.period) return
    setExtSaving(true)
    try {
      const items = Object.entries(extDraft).map(([g, v]) => ({ key: `ext_price:${g}`, value: v }))
      const x = await saveInputs(ps.period, items)
      setExtPrices(x.ext_prices ?? {}); setExtDraft({}); msg.success('已存單價')
    } catch (e) { msg.error(errMsg(e, '存檔失敗')) } finally { setExtSaving(false) }
  }
  const extCols: ColumnsType<ExtRow> = [
    { title: '項目', key: 'label', render: (_: unknown, r: ExtRow) => r.kind === 'meter' ? <Text style={{ paddingLeft: 12 }}>{r.label}</Text> : <Text strong>{r.label}</Text> },
    { title: '度數（度）', key: 'kwh', width: 150, align: 'right', render: (_: unknown, r: ExtRow) => r.kwh === null
      ? <Text type="secondary">—</Text> : <Text strong={r.kind !== 'meter'}>{fmt(r.kwh, 0)}{r.partial ? '*' : ''}</Text> },
    { title: '單價（元／度）', key: 'price', width: 170, align: 'right', render: (_: unknown, r: ExtRow) => r.kind !== 'sub' || r.group === undefined ? null : (
      <InputNumber {...thousandsProps} size="small" min={0} step={0.01} precision={2} style={{ width: 130 }} placeholder="手動輸入"
        value={extPriceOf(r.group)} disabled={!!data?.closed || extClosed}
        onChange={v => setExtDraft(d => ({ ...d, [r.group as string]: typeof v === 'number' ? v : null }))} />) },
    { title: '金額（元）', key: 'amt', width: 140, align: 'right', render: (_: unknown, r: ExtRow) => {
      const a = r.kind === 'total' ? extTotalAmt : extAmt(r)
      return a === null ? <Text type="secondary">—</Text> : <Text strong>{`$${a.toLocaleString('en-US')}`}</Text>
    } },
  ]

  // 充電椿：每日用電量（資料與抄表矩陣不同，獨立面板；不呼叫 matrix API）
  if (task === 'ev') return (
    <ConfigProvider getPopupContainer={popupRoot}>
      <div ref={wrapRef} style={{ position: 'relative' }}>
        {msgCtx}
        <UtilityHeader title="抄表工作台" sub="充電椿：每日用電量（源點平台）；存檔即寫入" periodState={ps} />
        <Card size="small" bodyStyle={{ paddingBottom: 8 }}>
          <Space wrap style={{ marginBottom: 8 }}>
            <Segmented value={view} onChange={v => setTask(v as TaskType)} options={TASKS} />
          </Space>
          <Alert type="info" showIcon style={{ marginBottom: 8 }}
            message="充電椿每月自動抓取 CPMS 數值：同步排程（sync_tool）每日從 CPMS 分析工具下載 CSV，存到同步 Server；到「主檔設定 → 同步充電樁」預覽差異後寫入本頁。以下為每日用電量，合計即當月總度數。" />
          <EvPanel period={ps.period} onDirtyChange={setEvDirty} />
        </Card>
      </div>
    </ConfigProvider>
  )

  const startRow = data?.start
  const headerExtra: ReactNode = (
    <Space wrap>
      <Button icon={isFs ? <FullscreenExitOutlined /> : <FullscreenOutlined />} onClick={toggleFs}>{isFs ? '離開全畫面' : '全畫面'}</Button>
    </Space>
  )

  return (
    <ConfigProvider getPopupContainer={popupRoot}>
      <div ref={wrapRef} style={isFs ? { background: '#f0f4f8', padding: 16, overflow: 'auto', height: '100vh', ...(pseudoFs ? { position: 'fixed', inset: 0, zIndex: 1000 } : {}) } : { position: 'relative' }}>
        {msgCtx}{modalCtx}
        <UtilityHeader title="抄表工作台" sub="依日期登打：＋抄表日、從 Excel 貼上或匯入抄錶 Sheet；存檔即驗證" periodState={ps} extra={headerExtra} />
        <Card size="small" bodyStyle={{ paddingBottom: 8 }}>
          <Space wrap style={{ marginBottom: 8, width: '100%', justifyContent: 'space-between' }}>
            <Space wrap>
              <Segmented value={view} onChange={v => setTask(v as TaskType)} options={TASKS} />
              <Input.Search allowClear size="middle" placeholder="錶號／名稱／品牌" style={{ width: 200 }} onSearch={setQ} onChange={e => !e.target.value && setQ('')} />
            </Space>
            {!readOnly && (
              <Space wrap>
                <Popover trigger="click" title="新增抄表日" content={
                  <DatePicker open={undefined} disabledDate={disabledDate} defaultValue={defaultNewDate()} defaultPickerValue={periodStart}
                    getPopupContainer={() => wrapRef.current ?? document.body} placeholder="選日期"
                    onChange={d => d && addDate(d.format('YYYY-MM-DD'))} />}>
                  <Button icon={<PlusOutlined />}>抄表日</Button>
                </Popover>
                <Button icon={<SnippetsOutlined />} onClick={() => setPasteOpen(true)}>從 Excel 貼上</Button>
                {task === 'building' && <Button icon={<FileExcelOutlined />} onClick={() => guard(() => setImportOpen(true))}>匯入抄錶 Sheet</Button>}
                <Button type="primary" icon={<SaveOutlined />} loading={saving} disabled={!dirtyCount} onClick={doSave}>存檔{dirtyCount ? `（${dirtyCount}）` : ''}</Button>
              </Space>
            )}
          </Space>
          {data && (
            <Space wrap size={[6, 4]} style={{ marginBottom: 8 }}>
              <Text type="secondary"><CalendarOutlined /> 建議抄表日：</Text>
              {data.suggested.length === 0 && <Text type="secondary">—</Text>}
              {data.suggested.map(s => (
                <Tag key={s.date} color={s.done ? 'success' : s.due ? 'warning' : 'default'} style={{ cursor: !s.done && !readOnly && s.due ? 'pointer' : undefined }}
                  onClick={() => !s.done && !readOnly && s.due && addDate(s.date)}>
                  {s.date.slice(5).replace('-', '/')} {s.done ? '✓' : s.due ? '未抄（點我新增）' : ''}
                </Tag>
              ))}
              <Text type="secondary" style={{ fontSize: 12 }}>（主檔設定 › 計算參數可改）</Text>
            </Space>
          )}
          {data?.closed && <Alert type="info" showIcon style={{ marginBottom: 8 }} message="本月已月結，唯讀。需修改請到「月結與請款」解鎖。" />}
          {data?.month_end_missing && task === 'building' && (
            <Alert type="warning" showIcon style={{ marginBottom: 8 }} message={`本月最後一筆是 ${data.last_date}，不是月底（${data.last_day}）；月用量以最後一筆計算，若應抄到月底請補登。`} />
          )}
          <Spin spinning={loading}>
            {!data ? <Empty /> : !transposed ? (
              <Table<ViewRow> size="small" bordered rowKey="key" pagination={false} dataSource={rows} columns={splitGrid ? splitColumns : buildingColumns}
                scroll={{ x: 'max-content', y: isFs ? 'calc(100vh - 330px)' : 'calc(100vh - 440px)' }}
                locale={{ emptyText: <Empty description="本月尚無抄表資料：按「＋抄表日」、從 Excel 貼上或匯入抄錶 Sheet" /> }}
                title={() => startRow ? (
                  <Text type="secondary" style={{ fontSize: 12 }}>起算值＝上月最後一筆 {startRow.date}{splitGrid ? '（日用量欄＝日均＝區間用量÷天數）' : '（每格下方小字＝日均＝與上一筆的區間用量÷天數，滑過格子可看區間與天數）'}。可在任一格直接 Ctrl+V 貼上 Excel 的一長條或一塊數字，從該格往下／往右填。</Text>
                ) : <Text type="warning" style={{ fontSize: 12 }}>上月沒有資料：請在最上面「上月月底起算」列輸入（或 Ctrl+V 貼上 Excel 上月月底那一列）；月用量後面有 * 表示暫以本月首末筆計算。</Text>}
                summary={splitGrid ? splitSummary : () => (
                  <Table.Summary fixed="top">
                    {startRow && !rows.some(r => r.isStart) && (
                      <Table.Summary.Row style={{ background: '#fafafa' }}>
                        <Table.Summary.Cell index={0}><Text type="secondary">{startRow.date.slice(5).replace('-', '/')} 上月最後</Text></Table.Summary.Cell>
                        {meters.map((m, i) => <Table.Summary.Cell key={m.id} index={i + 1} align="right">
                          <Text type="secondary" style={{ fontSize: 12 }}>{fmt(startRow.cells[String(m.id)]?.face ?? null, m.decimals ?? 0)}</Text></Table.Summary.Cell>)}
                      </Table.Summary.Row>
                    )}
                    <Table.Summary.Row style={{ background: '#f6ffed' }}>
                      <Table.Summary.Cell index={0}><Text strong style={{ color: BRAND }}>月用量</Text></Table.Summary.Cell>
                      {meters.map((m, i) => <Table.Summary.Cell key={m.id} index={i + 1} align="right">{usageText(m)}</Table.Summary.Cell>)}
                    </Table.Summary.Row>
                  </Table.Summary>
                )} />
            ) : tenantGrid ? (
              <Table<TenantRow> size="small" bordered rowKey="code" pagination={false} dataSource={tenantRows} columns={tenantColumns}
                scroll={{ x: 'max-content', y: isFs ? 'calc(100vh - 330px)' : 'calc(100vh - 440px)' }}
                locale={{ emptyText: <Empty description="沒有專櫃電錶" /> }} />
            ) : (
              <Table<MatrixMeter> size="small" bordered rowKey="id" pagination={false} dataSource={meters} columns={transposedColumns}
                scroll={{ x: 'max-content', y: isFs ? 'calc(100vh - 330px)' : 'calc(100vh - 440px)' }}
                locale={{ emptyText: <Empty description="沒有電錶" /> }} />
            )}
          </Spin>
          {task === 'external' && data && (
            <div style={{ marginTop: 12 }}>
              <Space style={{ marginBottom: 8 }} wrap>
                <Text strong style={{ color: BRAND }}>基地台小計（依電信業者）</Text>
                <Button type="primary" size="small" disabled={!Object.keys(extDraft).length || !!data.closed || extClosed} loading={extSaving} onClick={saveExtPrices}>存單價</Button>
                <Text type="secondary" style={{ fontSize: 12 }}>單價先手動輸入（每月每業者一個值）；金額＝度數×單價，四捨五入到元。</Text>
              </Space>
              <Table<ExtRow> size="small" bordered pagination={false} rowKey="key" dataSource={extRowsAll} columns={extCols} />
            </div>
          )}
        </Card>

        <MeterHistoryDrawer meterId={hist?.id ?? null} taskType={task} onClose={() => setHist(null)} getContainer={popupRoot} />
        <CellDrawer open={cellOpen} onClose={() => setCellOpen(null)} getContainer={popupRoot} readOnly={readOnly}
          cell={cellOpen ? cellOf(cellOpen.row, cellOpen.meter.id) : undefined}
          edit={cellOpen ? baseEdit(cellOpen.row, cellOpen.meter.id) : null}
          onApply={v => { if (cellOpen) setCell(cellOpen.row, cellOpen.meter.id, v); setCellOpen(null) }} />
        <PasteModal open={pasteOpen} onClose={() => setPasteOpen(false)} getContainer={popupRoot} task={task} period={ps.period}
          meters={data?.meters ?? []} rows={rows}
          onApply={(byDate) => {
            const newDates: string[] = []
            setEdits(prev => {
              const n = { ...prev }
              Object.entries(byDate).forEach(([d, cells]) => {
                const r = rows.find(x => x.date === d)
                const key = r ? r.key : `new:${d}`
                if (!r) newDates.push(d)
                n[key] = { ...(n[key] ?? {}), ...Object.fromEntries(Object.entries(cells).map(([mid, face]) => [mid, { face }])) }
              })
              return n
            })
            setAdded(a => [...a, ...newDates.filter(d => !a.includes(d))])
            setPasteOpen(false)
            msg.info(`已帶入 ${Object.values(byDate).reduce((a, c) => a + Object.keys(c).length, 0)} 格（${Object.keys(byDate).length} 天），按「存檔」才會寫入與驗證`)
          }} />
        {ps.period && <ImportSheetModal open={importOpen} period={ps.period} getContainer={popupRoot} meters={data?.meters ?? []}
          onClose={() => setImportOpen(false)} onDone={() => { setImportOpen(false); load() }} />}
      </div>
    </ConfigProvider>
  )
}

// ── 日期列（改日期／刪除） ─────────────────────────────────────────────────────
function DateCell({ r, readOnly, movedFrom, isBillingDay, disabledDate, popupRoot, onChange, onRemove, noRowActions }: {
  r: ViewRow; readOnly: boolean; movedFrom?: string; isBillingDay: boolean; disabledDate: (d: dayjs.Dayjs) => boolean
  popupRoot: () => HTMLElement; onChange: (to: string) => void; onRemove: () => void; noRowActions?: boolean
}) {
  const [editing, setEditing] = useState(false)
  return (
    <Space size={2} wrap={false}>
      {editing ? (
        <DatePicker size="small" autoFocus open defaultPickerValue={dayjs(r.date)} disabledDate={disabledDate} getPopupContainer={popupRoot}
          onOpenChange={o => { if (!o) setEditing(false) }} onChange={d => { if (d) onChange(d.format('YYYY-MM-DD')); setEditing(false) }} style={{ width: 120 }} />
      ) : (
        <div style={{ whiteSpace: 'nowrap' }}>
          <Text strong style={{ color: r.isNew ? ACCENT : undefined }}>{r.date.slice(5).replace('-', '/')}</Text>
          <Text type="secondary" style={{ fontSize: 12, marginLeft: 4 }}>{wd(r.date)}</Text>
          {r.isStart && <Tooltip title="上月月底讀數缺漏：在這列補上缺的電錶讀數當起算值，存檔會寫入上月"><Tag color="gold" style={{ marginLeft: 4, fontSize: 10 }}>上月月底起算</Tag></Tooltip>}
          {r.isNew && !r.isStart && <Tag color="blue" style={{ marginLeft: 4, fontSize: 10 }}>新</Tag>}
          {movedFrom && <Tag color="orange" style={{ marginLeft: 4, fontSize: 10 }}>改自 {movedFrom.slice(5)}</Tag>}
          {isBillingDay && <Tooltip title="本月最後一筆＝計費用的月底讀數"><Tag style={{ marginLeft: 4, fontSize: 10 }}>計費</Tag></Tooltip>}
        </div>
      )}
      {!readOnly && !editing && !r.isStart && !noRowActions && (
        <Dropdown trigger={['click']} getPopupContainer={popupRoot} menu={{ items: [
          { key: 'mv', icon: <EditOutlined />, label: '改日期', onClick: () => setEditing(true) },
          { key: 'rm', icon: <DeleteOutlined />, danger: true, label: r.isNew ? '移除（未存檔）' : '刪除這一天', onClick: onRemove },
        ] }}>
          <Button size="small" type="text" icon={<MoreOutlined />} />
        </Dropdown>
      )}
    </Space>
  )
}

// ── 格子明細 ─────────────────────────────────────────────────────────────────
function CellDrawer({ open, onClose, getContainer, cell, edit, onApply, readOnly }: {
  open: { row: ViewRow; meter: MatrixMeter } | null; onClose: () => void; getContainer: () => HTMLElement
  cell?: MatrixCell; edit: MatrixCellInput | null; onApply: (v: MatrixCellInput | null) => void; readOnly: boolean
}) {
  const [v, setV] = useState<MatrixCellInput>({ face: null })
  useEffect(() => { if (edit) setV(edit) }, [edit, open])
  if (!open) return null
  return (
    <Drawer open width={420} onClose={onClose} getContainer={getContainer} title={`${open.meter.code}　${open.row.date}`}
      extra={!readOnly && <Space>
        <Button danger onClick={() => onApply(null)}>清除這格</Button>
        <Button type="primary" onClick={() => onApply(v)}>套用（存檔才寫入）</Button></Space>}>
      <Descriptions size="small" column={1} bordered style={{ marginBottom: 12 }}>
        <Descriptions.Item label="電錶">{open.meter.name}{open.meter.multiplier !== 1 ? `（×${open.meter.multiplier}）` : ''}</Descriptions.Item>
        <Descriptions.Item label="驗證">{cell ? <Space direction="vertical" size={0}><StatusTag s={cell.status} />{cell.warn_text && <Text type="secondary" style={{ fontSize: 12 }}>{cell.warn_text}</Text>}</Space> : '—'}</Descriptions.Item>
        <Descriptions.Item label="來源">{cell?.source ? <Space><ExcelRefTag link={cell.source} withText /></Space> : '—'}</Descriptions.Item>
        <Descriptions.Item label="輸入">{cell?.entered_by ? `${cell.entered_by}　${String(cell.entered_at ?? '').replace('T', ' ').slice(0, 16)}` : '—'}</Descriptions.Item>
      </Descriptions>
      <Space direction="vertical" style={{ width: '100%' }}>
        <div>讀數<InputNumber {...thousandsProps} disabled={readOnly || !!v.unreadable_reason} style={{ width: '100%' }} value={v.face} controls={false}
          onChange={x => setV({ ...v, face: x === null ? null : Number(x) })} /></div>
        <Checkbox disabled={readOnly} checked={!!v.rollover} onChange={e => setV({ ...v, rollover: e.target.checked })}>錶頭已歸零（依主檔最大值換算累計）</Checkbox>
        <div>無法抄讀<Select allowClear disabled={readOnly} style={{ width: '100%' }} value={v.unreadable_reason ?? undefined} options={UNREADABLE.map(x => ({ value: x, label: x }))}
          onChange={x => setV({ ...v, unreadable_reason: x ?? null, face: x ? null : v.face })} /></div>
        <div>備註<Input.TextArea disabled={readOnly} rows={3} value={v.note ?? ''} onChange={e => setV({ ...v, note: e.target.value || null })} maxLength={500} /></div>
      </Space>
    </Drawer>
  )
}

// ── 從 Excel 貼上整塊 ────────────────────────────────────────────────────────
type PasteMode = 'sheet' | 'acbox' | 'screen'
function excelCol(m: MatrixMeter): { sheet: 'main' | 'acbox'; col: string } | null {
  const t = m.excel_ref?.text ?? ''
  const mm = t.match(/!([A-Z]{1,3})\d/)
  if (!mm) return null
  return { sheet: t.includes('空調箱') ? 'acbox' : 'main', col: mm[1] }
}
const colLetter = (i: number) => { let s = ''; let n = i + 1; while (n > 0) { const r = (n - 1) % 26; s = String.fromCharCode(65 + r) + s; n = Math.floor((n - 1) / 26) } return s }
const toNum = (s: string) => { const t = s.replace(/,/g, '').trim(); if (!t) return null; const n = Number(t); return Number.isFinite(n) ? n : null }
// 格子小數位數：錶頭最大值有小數（如 99999.9）→ 允許該位數（可輸入整數或小數）；否則依電錶 decimals（預設整數）
const cellPrecision = (m: MatrixMeter): number => {
  const mx = m.max_reading
  if (mx !== null && mx !== undefined) {
    const frac = (String(mx).split('.')[1] ?? '').replace(/0+$/, '').length
    if (frac > 0) return frac
  }
  return m.decimals ?? 0
}

function PasteModal({ open, onClose, getContainer, task, period, meters, rows, onApply }: {
  open: boolean; onClose: () => void; getContainer: () => HTMLElement; task: TaskType; period: string
  meters: MatrixMeter[]; rows: ViewRow[]; onApply: (byDate: Record<string, Record<string, number>>) => void
}) {
  const [mode, setMode] = useState<PasteMode>(task === 'building' ? 'sheet' : 'screen')
  const [text, setText] = useState('')
  const [colDate, setColDate] = useState<string | undefined>()
  useEffect(() => { setMode(task === 'building' ? 'sheet' : 'screen') }, [task])
  const parseDate = (s: string): string | null => {
    const t = s.trim()
    if (/^\d{1,2}$/.test(t)) { const d = dayjs(`${period}-${t.padStart(2, '0')}`); return d.isValid() && d.format('YYYY-MM') === period ? d.format('YYYY-MM-DD') : null }
    const m = t.match(/^(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})$/) ?? t.match(/^(\d{1,2})[/\-.](\d{1,2})$/)
    if (!m) return null
    const [y, mo, d] = m.length === 4 ? [m[1], m[2], m[3]] : [period.slice(0, 4), m[1], m[2]]
    const dd = dayjs(`${y}-${mo.padStart(2, '0')}-${d.padStart(2, '0')}`)
    return dd.isValid() ? dd.format('YYYY-MM-DD') : null
  }
  const parsed = useMemo(() => {
    const byDate: Record<string, Record<string, number>> = {}
    const skipped: string[] = []
    const lines = text.replace(/\r/g, '').split('\n').filter(l => l.trim())
    if (task !== 'building') {
      // 轉置：一欄數字，依畫面錶的順序帶入指定日期
      if (!colDate) return { byDate, skipped, cells: 0 }
      const vals = text.replace(/\r/g, '').split('\n')
      meters.forEach((m, i) => { const n = toNum(vals[i] ?? ''); if (n !== null) (byDate[colDate] ??= {})[String(m.id)] = n })
    } else if (mode === 'screen') {
      lines.forEach(l => {
        const c = l.split('\t'); const d = parseDate(c[0] ?? '')
        if (!d || !d.startsWith(period)) { skipped.push(c[0] ?? ''); return }
        meters.forEach((m, i) => { const n = toNum(c[i + 1] ?? ''); if (n !== null) (byDate[d] ??= {})[String(m.id)] = n })
      })
    } else {
      const map: Record<string, MatrixMeter> = {}
      meters.forEach(m => { const x = excelCol(m); if (x && x.sheet === (mode === 'acbox' ? 'acbox' : 'main')) map[x.col] = m })
      lines.forEach(l => {
        const c = l.split('\t'); const d = parseDate(c[0] ?? '')
        if (!d || !d.startsWith(period)) { if ((c[0] ?? '').trim()) skipped.push(c[0]); return }
        c.forEach((v, i) => { const m = map[colLetter(i)]; if (!m) return; const n = toNum(v); if (n !== null) (byDate[d] ??= {})[String(m.id)] = n })
      })
    }
    return { byDate, skipped, cells: Object.values(byDate).reduce((a, r) => a + Object.keys(r).length, 0) }
  }, [text, mode, period, meters, task, colDate])
  return (
    <Modal open={open} onCancel={onClose} getContainer={getContainer} width={760} title="從 Excel 貼上" okText="帶入（尚未存檔）"
      okButtonProps={{ disabled: !parsed.cells }} onOk={() => { onApply(parsed.byDate); setText('') }}>
      {task === 'building' ? (
        <>
          <Segmented value={mode} onChange={v => setMode(v as PasteMode)} style={{ marginBottom: 8 }} options={[
            { label: '抄錶 Sheet 原樣（從 A 欄開始選）', value: 'sheet' }, { label: '空調箱電表 Sheet 原樣', value: 'acbox' }, { label: '依畫面欄序（第一欄日期）', value: 'screen' }]} />
          <Alert type="info" showIcon style={{ marginBottom: 8 }} message={mode === 'screen'
            ? '每列：日期、接著依畫面錶的順序（MOF、ACB3、ACB1…）的讀數；空白略過。'
            : '在 Excel 從 A 欄（日期）選到最後一欄，含「日用量」欄也沒關係，系統只取讀數欄；表頭、上月起算列、Total 列會自動略過。日期可用 1、7/1 或 2026/7/1。'} />
        </>
      ) : (
        <Space style={{ marginBottom: 8 }} wrap>
          <Text>帶入日期</Text>
          <Select style={{ width: 160 }} value={colDate} onChange={setColDate} placeholder="選畫面上的日期"
            options={rows.map(r => ({ value: r.date, label: r.date }))} />
          <Text type="secondary">（先按「＋抄表日」加日期）一列一個數字，依畫面錶的順序</Text>
        </Space>
      )}
      <Input.TextArea rows={12} value={text} onChange={e => setText(e.target.value)} placeholder="在 Excel 選取 → 複製 → 貼到這裡" style={{ fontFamily: 'monospace', fontSize: 12 }} />
      <div style={{ marginTop: 8 }}>
        {parsed.cells > 0
          ? <Text>可帶入 <Text strong>{parsed.cells}</Text> 格：{Object.keys(parsed.byDate).sort().map(d => <Tag key={d}>{d.slice(5)}（{Object.keys(parsed.byDate[d]).length}）</Tag>)}</Text>
          : <Text type="secondary">尚無可帶入的資料</Text>}
        {parsed.skipped.length > 0 && <div><Text type="secondary" style={{ fontSize: 12 }}>略過（非本月日期或表頭）：{parsed.skipped.slice(0, 8).join('、')}{parsed.skipped.length > 8 ? '…' : ''}</Text></div>}
      </div>
    </Modal>
  )
}
