/**
 * 戰情 KPI —「排班執行表」TAB（2026-12-21 新增，Samuel 裁示；格式依「商場工作.xlsx」）
 *
 * 上半部＝班表：人員×日。飯店班表＋商場班表，同一人合併成一列、飯／商並存；
 *          格內為班別代碼（班別顏色），下方小字「執N」＝當天實際執行件數。
 *          有執行紀錄但不在班表的人另列（灰色標籤）。
 * 下半部＝子項×日：每格「排：排定人員／執：執行人員」，綠＝已完成、黃＝未完成、紅＝逾期。
 *          排定人員：週期保養取 Ragic 36／35／33 主管排定（pm_plan_item），交辦／緊急取交辦主管，其餘留空。
 * 資料來源：GET /war-room/work-table?month=YYYY-MM（後端 5 分鐘快取；重新整理會重新計算）
 * 匯出：GET /war-room/work-table/export?month=YYYY-MM
 *
 * 2026-12-21 二版（Samuel）：子項編號用各模組自己的「項目(子)」；點日期格開工作日誌同款明細 Drawer
 * （JournalRowDrawer，標題列保留 Ragic 連結）；「模組」欄前加五大類圖示；本 TAB 可單獨全螢幕。
 *
 * ★ 共用聲明（2026-12-22 Samuel 裁示）：本元件同時供「戰情 KPI」（apiBase="war-room"，預設）與
 *   「集團決策 Dashboard」（ExecWorkDashboard/index.tsx，apiBase="exec-work-dashboard"）使用。
 *   兩邊同一份程式、同一份後端服務，改一處兩邊同步；兩邊各自只差權限與 API 前綴。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Button, Card, Collapse, ConfigProvider, DatePicker, Empty, Input, Progress, Segmented, Select, Space, Spin, Table, Tag, Tooltip, Typography, message } from 'antd'
import {
  DownloadOutlined, DownOutlined, FullscreenExitOutlined, FullscreenOutlined, MinusSquareOutlined, PlusSquareOutlined, ReloadOutlined, RightOutlined,
  QuestionCircleOutlined, SafetyCertificateOutlined, SettingOutlined, SolutionOutlined, ThunderboltOutlined, ToolOutlined,
} from '@ant-design/icons'
import dayjs, { type Dayjs } from 'dayjs'

import JournalRowDrawer from '@/components/WorkJournal/JournalRowDrawer'
import { CATEGORY_COLOR, type JournalRow } from '@/api/workJournal'

import {
  downloadWarRoomWorkTable, fetchWarRoomWorkTable, fetchWarRoomWorkTableCell,
  type WtApiBase, type WtCell, type WtGroup, type WtPerson, type WtRow, type WtStatus, type WtWorkTable,
} from '@/api/warRoom'

const { Text } = Typography

const STATUS_STYLE: Record<WtStatus, { bg: string; border: string; label: string }> = {
  done:    { bg: '#d1fae5', border: '#10b981', label: '已完成' },
  open:    { bg: '#fef3c7', border: '#f59e0b', label: '未完成' },
  overdue: { bg: '#E8E8E8', border: '#595959', label: '逾期' },   // 深灰（與異常紅區隔）
  abnormal: { bg: '#fecaca', border: '#b91c1c', label: '異常' },   // 整棟巡檢子項結果為異常
}
const VENUE_TAG: Record<string, string> = { 飯: 'blue', 商: 'orange', 全: 'purple' }
const DAY_W_ROSTER = 46
const DAY_W_ITEM = 96

type VenueFilter = '全部' | '飯店' | '商場'
/** 場域篩選：「商場」包含場域為全棟的列與卡片（商場＋全棟） */
const matchVenue = (v: string, f: VenueFilter) =>
  f === '全部' || (f === '商場' ? v === '商場' || v === '全棟' : v === f)

/** 模組小計卡合併設定：同一張卡、數字相加；點卡＝篩選 keys 內全部模組（前端層合併，後端 groups 不合併） */
const CARD_MERGE: { keys: string[]; label: string }[] = [
  { keys: ['mall_pm', 'full_bldg_pm'], label: '例行維護' },
  { keys: ['mall_fi', 'full_bi'], label: '每日巡檢' },
]

/** 項目（父列）的子列扁平化後的列：父列 isGroup；aggByDay 為當天子項彙總（完成數/子項數＋最差狀態） */
type TRow = WtRow & {
  isGroup?: boolean
  groupCount?: number
  aggByDay?: Record<string, { done: number; total: number; status: WtStatus }>
}
const STATUS_RANK: Record<WtStatus, number> = { done: 0, open: 1, overdue: 2, abnormal: 3 }

/** 項目父列的日期格：完成數/子項數，底色為當天子項最差狀態 */
function GroupDayCell({ agg, missing }: { agg?: { done: number; total: number; status: WtStatus }; missing?: boolean }) {
  if (!agg) return missing
    ? <Tooltip title="區間內這天沒有巡檢場次（缺漏）"><div style={{ border: '1px dashed #dc2626', background: '#fef2f2', borderRadius: 3, minHeight: 19 }} /></Tooltip>
    : null
  const st = STATUS_STYLE[agg.status]
  return (
    <Tooltip title={`${agg.done}/${agg.total} 完成（最差：${st.label}）；點子項可看明細`}>
      <div style={{ background: st.bg, borderLeft: `3px solid ${st.border}`, borderRadius: 3, padding: '1px 4px',
                    fontSize: 12, lineHeight: '17px', fontWeight: 600, textAlign: 'center', color: '#111827' }}>
        {agg.done}/{agg.total}
      </div>
    </Tooltip>
  )
}

/** 模組小計卡版面（2026-12-22，relay 11:59）：A 欄一張「合計」跨兩列；B～G 欄依類別對齊，
 *  row 1＝商場＋全棟，row 2＝飯店；沒有資料的位置留空框保持對齊。緊急事件與 IHG 暫放獨立卡（之後可調整）。 */
const SUMMARY_CELLS: { row: 1 | 2; col: number; keys: string[]; label?: string }[] = [
  { row: 1, col: 2, keys: ['mall_pm', 'full_bldg_pm'] },                   // 例行維護
  { row: 1, col: 3, keys: ['mall_fi', 'full_bi'] },                         // 每日巡檢
  { row: 1, col: 4, keys: ['luqun'] },                                      // 現場報修
  { row: 1, col: 5, keys: ['mall_assign', 'mall_urgent'], label: '上級交辦／緊急' },
  { row: 2, col: 2, keys: ['hotel_pm', 'ihg'], label: '例行維護' },          // IHG 併入（不計預排）
  { row: 2, col: 3, keys: ['hotel_di'] },                                   // 每日巡檢
  { row: 2, col: 4, keys: ['dazhi'], label: '現場報修' },
  { row: 2, col: 5, keys: ['hotel_assign', 'hotel_urgent'], label: '上級交辦／緊急' },
]
const SUMMARY_COLS = 'repeat(4, 1fr)'   // 4 欄 × 2 列滿版（已移除合計卡）

/** 被選中的小計卡名稱（含場域，如「商場｜每日巡檢」）：卡內所有模組都在篩選內才算選中；多張以「、」串接 */
function selectedCardNames(selected: string[], groups: WtGroup[]): string[] {
  const byKey = new Map(groups.map(g => [g.key, g] as const))
  const names: string[] = []
  for (const c of SUMMARY_CELLS) {
    const present = c.keys.map(k => byKey.get(k)).filter((g): g is WtGroup => !!g)
    if (!present.length || !present.every(g => selected.includes(g.key))) continue
    const merge = c.keys.length > 1 ? CARD_MERGE.find(m => m.keys.includes(c.keys[0])) : undefined
    const label = c.label ?? merge?.label ?? present[0].label
    names.push(label)
  }
  return names
}

/** 場域顯示順序 */
const VENUE_ORDER = ['商場', '全棟', '飯店']

/** 子項標題的篩選說明：（每日巡檢｜已篩選：商場 + 全棟）。
 *  卡名：選中的組合剛好等於某些卡 → 卡名；否則（用模組下拉篩選）→ 模組名稱；場域：所選模組的聯集，依 VENUE_ORDER。沒有篩選時不顯示。 */
function filterTitle(selected: string[], groups: WtGroup[]): string {
  if (!selected.length) return ''
  const chosen = groups.filter(g => selected.includes(g.key))
  const cards = [...new Set(selectedCardNames(selected, groups))]
  const cardKeys = new Set<string>()
  for (const c of SUMMARY_CELLS) {
    const present = c.keys.map(k => groups.find(g => g.key === k)).filter((g): g is WtGroup => !!g)
    if (present.length && present.every(g => selected.includes(g.key))) present.forEach(g => cardKeys.add(g.key))
  }
  const exact = cards.length > 0 && cardKeys.size === selected.length
  const names = exact ? cards : [...new Set(chosen.map(g => g.label))]
  const venues = VENUE_ORDER.filter(v => chosen.some(g => g.venue === v))
    .concat([...new Set(chosen.map(g => g.venue))].filter(v => v && !VENUE_ORDER.includes(v)))
  return `（${names.join('、')}｜已篩選：${venues.join(' + ')}）`
}

/** 沒有資料的版面位置：淡灰虛線框（保持上下對齊，不補位） */
function EmptySlot() {
  return <div style={{ minHeight: 84, border: '1px dashed #e5e7eb', borderRadius: 8, background: '#fafafa' }} />
}

/** 把多個模組小計加總成一張（完成率＝合計已完成÷合計工項） */
/** 完成率公式說明（卡片「?」與 Excel 模組小計共用，後端 RATE_FORMULA_NOTES 同步） */
const RATE_FORMULA_TEXT: Record<'planned' | 'days' | 'items', string> = {
  planned: '完成率＝已完成件數 ÷ 預排數（整月，以最新狀態為準）。IHG 無排定人員，不計入。',
  days: '完成率＝實際巡檢項目 ÷（項目數量 × 天數）。項目數量＝頁籤數（1F ~ 4F配電室算 1 個）；天數＝本月 1 日至今天（過去月份整月），每天都算。',
  items: '完成率＝已完成件數 ÷ 案件數（整月，以最新狀態為準）。',
}

/** 巡檢卡 Tooltip：公式＋各場域的頁籤有執行日期（商場（23）／• 頁籤：5 天（1、7…）） */
function dayBreakdownText(g: WtGroup): string {
  const venues: string[] = []
  for (const t of g.tab_days ?? []) { const v = t.venue ?? g.venue; if (!venues.includes(v)) venues.push(v) }
  return venues.map(v => {
    const tabs = (g.tab_days ?? []).filter(t => (t.venue ?? g.venue) === v)
    const total = tabs.reduce((a, t) => a + t.days.length, 0)
    return [`${v}（${total}）`, ...tabs.map(t => `• ${t.name}：${t.days.length ? `${t.days.length} 天（${t.days.join('、')}）` : '0 天'}`)].join('\n')
  }).join('\n\n')
}

/** 小計卡「?」內容：完成率公式；巡檢卡另列各頁籤執行日期 */
function rateTooltip(g: WtGroup): React.ReactNode {
  const formula = RATE_FORMULA_TEXT[g.rate_basis ?? 'items']
  if (g.tab_days?.length) {
    return (
      <div style={{ width: 520, whiteSpace: 'pre-wrap', maxHeight: '70vh', overflowY: 'auto' }}>
        {`${formula}\n\n${dayBreakdownText(g)}\n\n合計 ${g.done} ÷（${g.tab_count ?? 0} × ${g.days ?? 0}）＝ ${g.rate.toFixed(1)}%`}
      </div>
    )
  }
  if (g.rate_basis === 'planned') {
    return <div style={{ width: 520, whiteSpace: 'pre-wrap' }}>{`${formula}\n\n本月：已完成 ${g.rate_done ?? g.done} ÷ 預排 ${g.planned ?? 0} ＝ ${g.rate.toFixed(1)}%`}</div>
  }
  return <div style={{ width: 520, whiteSpace: 'pre-wrap' }}>{formula}</div>
}

function mergeGroups(gs: WtGroup[], label: string): WtGroup {
  const sum = (f: (g: WtGroup) => number) => gs.reduce((a, g) => a + f(g), 0)
  const items = sum(g => g.items)
  const done = sum(g => g.done)
  const withPlan = gs.filter(g => g.planned !== null)
  // 例行維護合併卡含 IHG（無預排）：基準看有預排的模組；分子／分母只計有預排的模組
  const basis: 'planned' | 'days' | 'items' = gs.some(g => g.rate_basis === 'planned') ? 'planned'
    : gs.every(g => g.rate_basis === gs[0].rate_basis) ? (gs[0].rate_basis ?? 'items') : 'items'
  const rateDone = gs.filter(g => g.rate_basis === 'planned').reduce((a, g) => a + g.done, 0)
  const plannedTotal = withPlan.reduce((a, g) => a + (g.planned ?? 0), 0)
  const rate = basis === 'planned'
    ? (plannedTotal ? Math.round(rateDone / plannedTotal * 1000) / 10 : 0)
    : (items ? Math.round(done / items * 1000) / 10 : 0)
  return {
    key: gs.map(g => g.key).join('+'), venue: '', label, category: gs[0].category,
    unit: new Set(gs.map(g => g.unit)).size === 1 ? gs[0].unit : '項',   // 單位混合（如 項＋間）顯示「項」
    rows: sum(g => g.rows), items, done, open: sum(g => g.open), overdue: sum(g => g.overdue), abnormal: sum(g => g.abnormal),
    planned: withPlan.length ? plannedTotal : null,
    rate_done: basis === 'planned' ? rateDone : null,
    rate_basis: basis,
    mismatch: withPlan.reduce((a, g) => a + (g.mismatch ?? 0), 0),
    unscheduled: sum(g => g.unscheduled),
    rate,
    work_min: sum(g => g.work_min),
    sessions: gs.some(g => g.sessions != null) ? sum(g => g.sessions ?? 0) : undefined,
    tab_days: gs.flatMap(g => (g.tab_days ?? []).map(t => ({ ...t, venue: t.venue ?? g.venue }))),
    tab_count: gs.some(g => g.tab_count != null) ? sum(g => g.tab_count ?? 0) : undefined,
    days: gs[0].days,
  }
}

/** 工作日誌五大類圖示（「模組」欄前，顏色同工作日誌 CATEGORY_COLOR） */
const CATEGORY_ICON: Record<string, React.ReactNode> = {
  現場報修: <ToolOutlined />,
  上級交辦: <SolutionOutlined />,
  緊急事件: <ThunderboltOutlined />,
  例行維護: <SettingOutlined />,
  每日巡檢: <SafetyCertificateOutlined />,
}

const fmt = (n: number) => n.toLocaleString('en-US')

/** 欄標題兩行（第二行為單位），不換行斷字 */
const twoLine = (a: string, b?: string) => (
  <div style={{ whiteSpace: 'nowrap', lineHeight: '14px', textAlign: 'right' }}>{a}{b && <><br />{b}</>}</div>
)

/** 模組整月小計卡（口徑參考 mall/overview 工作類別卡）；點卡片＝只看該模組；Ctrl/Shift＋點＝多選 */
function GroupSummaryCard({ g, venues, active, onClick, plannedNote, large, fill }: {
  g: WtGroup; venues?: string[]; active: boolean; onClick?: (e: React.MouseEvent) => void; plannedNote?: string
  large?: boolean; fill?: boolean   // fill：撐滿所在格子高度，內容垂直置中
}) {
  // large：合計卡放大（標題與數字加大）
  const fsTitle = large ? 17 : 13
  const fsNum = large ? 22 : 15
  const fsRow = large ? 14 : 12
  const color = CATEGORY_COLOR[g.category as keyof typeof CATEGORY_COLOR] ?? '#1B3A5C'
  const rateColor = g.rate >= 80 ? '#10b981' : g.rate >= 50 ? '#f59e0b' : '#ef4444'
  // 未選中一律灰色外框，只保留上方 3px 類別色條；選中才用類別色整圈框＋淡色外框陰影
  const frame = active ? color : '#e5e7eb'
  return (
    <div onClick={onClick}
         style={{
           borderStyle: 'solid', borderWidth: 1, borderColor: frame, borderTopWidth: 3, borderTopColor: color,
           borderRadius: 8, padding: '8px 10px', background: active ? '#f8fafc' : '#fff',
           cursor: onClick ? 'pointer' : undefined,
           boxShadow: active ? `0 0 0 2px ${color}33` : undefined,
           ...(fill ? { height: '100%', boxSizing: 'border-box' as const, display: 'flex', flexDirection: 'column' as const, justifyContent: 'center' } : {}),
         }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 4, marginBottom: 4, minHeight: 22 }}>
        {g.category && <CategoryIcon category={g.category} />}
        {(venues ?? [g.venue]).filter(Boolean).map(v => (
          <Tag key={v} color={v === '飯店' ? 'blue' : v === '全棟' ? 'purple' : 'orange'} style={{ marginInlineEnd: 4, fontSize: 11, lineHeight: '16px', padding: '0 4px' }}>{v.slice(0, 1)}</Tag>
        ))}
        <Text strong ellipsis style={{ fontSize: fsTitle, flex: 1, minWidth: 0 }}>{g.label}</Text>
        <Tooltip title={rateTooltip(g)} styles={{ root: { maxWidth: 580 } }}>
          <QuestionCircleOutlined onClick={e => e.stopPropagation()}
            style={{ color: '#9ca3af', fontSize: large ? 16 : 13, flexShrink: 0, cursor: 'help' }} />
        </Tooltip>
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: fsRow }}>
        <span style={{ whiteSpace: 'nowrap' }}>{g.sessions != null ? '應巡' : '工項/案件數'} <b style={{ fontSize: fsNum }}>{fmt(g.items)}</b> {g.unit}</span>
        <span style={{ whiteSpace: 'nowrap' }}>已完成 <b style={{ fontSize: fsNum, color: '#10b981' }}>{fmt(g.done)}</b></span>
      </div>
      <Progress percent={g.rate} size="small" strokeColor={rateColor} strokeWidth={large ? 12 : undefined}
                format={p => `${(p ?? 0).toFixed(1)}%`} style={{ margin: '2px 0' }} />
      <div style={{ display: 'flex', flexWrap: 'wrap', columnGap: 10, fontSize: 11, color: '#6b7280' }}>
        <Tooltip title={plannedNote ?? (g.planned === null ? '此模組沒有排定人員欄位' : '有主管排定人員的工項數')}>
          <span>預排 <b style={{ color: '#374151' }}>{g.planned === null ? '—' : fmt(g.planned)}</b></span>
        </Tooltip>
        {g.rate_basis === 'planned' && <span>已完成 <b style={{ color: '#10b981' }}>{fmt(g.rate_done ?? g.done)}</b></span>}
        {g.overdue > 0 && <span style={{ color: '#595959' }}>逾期 <b>{fmt(g.overdue)}</b></span>}
        {g.abnormal > 0 && <span style={{ color: '#b91c1c' }}>異常 <b>{fmt(g.abnormal)}</b></span>}
        {!!g.mismatch && (
          <Tooltip title="有排定人員 ≠ 執行人員">
            <span style={{ color: '#b45309' }}>排≠執 <b>{fmt(g.mismatch)}</b></span>
          </Tooltip>
        )}
        {g.sessions != null && <Tooltip title="完成率＝實際巡檢項目 ÷（項目數量 × 天數）"><span>巡檢場次 <b style={{ color: '#374151' }}>{fmt(g.sessions)}</b></span></Tooltip>}
        <Tooltip title="工作日誌工時加總（分鐘）"><span>工時 <b style={{ color: '#374151' }}>{fmt(g.work_min)}</b> 分</span></Tooltip>
      </div>
    </div>
  )
}

function CategoryIcon({ category }: { category: string }) {
  const icon = CATEGORY_ICON[category]
  if (!icon) return null
  return (
    <Tooltip title={category}>
      <span style={{ color: CATEGORY_COLOR[category as keyof typeof CATEGORY_COLOR], fontSize: 14, marginInlineEnd: 6 }}>{icon}</span>
    </Tooltip>
  )
}

/** 點格子要開的明細：當日工作日誌中符合的幾筆（同一格可能多筆，例如同日兩場巡檢） */
interface CellPick {
  row: WtRow
  day: number
  candidates: JournalRow[]
  current: JournalRow
}

function VenueTags({ venues }: { venues: string[] }) {
  return (
    <>
      {venues.map(v => (
        <Tag key={v} color={VENUE_TAG[v]} style={{ marginInlineEnd: 2, paddingInline: 4, fontSize: 11, lineHeight: '16px' }}>{v}</Tag>
      ))}
    </>
  )
}

function RosterCell({ cell, multi }: { cell?: WtPerson['cells'][string]; multi: boolean }) {
  if (!cell) return null
  const tip = [
    ...cell.shifts.map(s => `${s.venue}　${s.code}${s.name ? ` ${s.name}` : ''}${s.start ? `　${s.start}-${s.end}` : ''}`),
    cell.exec ? `實際執行 ${cell.exec} 件` : '',
    cell.work_min ? `工時 ${cell.work_min.toLocaleString('en-US')} 分（工作日誌）` : '',
  ].filter(Boolean).join('\n')
  return (
    <Tooltip title={<span style={{ whiteSpace: 'pre-line' }}>{tip}</span>}>
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
        {cell.shifts.map(s => (
          <span key={s.venue} style={{
            display: 'inline-block', minWidth: 30, padding: '0 3px', borderRadius: 4, fontSize: 11, lineHeight: '18px',
            color: s.working ? '#fff' : '#9ca3af', background: s.working ? (s.color || '#6b7280') : 'transparent',
            border: s.working ? 'none' : '1px dashed #d1d5db', textAlign: 'center', whiteSpace: 'nowrap',
          }}>
            {multi ? `${s.venue}${s.code}` : s.code}
          </span>
        ))}
        {cell.exec > 0 && <span style={{ fontSize: 10, color: '#1B3A5C', lineHeight: '12px' }}>執{cell.exec}</span>}
        {cell.work_min > 0 && <span style={{ fontSize: 9, color: '#6b7280', lineHeight: '11px' }}>{cell.work_min.toLocaleString('en-US')}分</span>}
      </div>
    </Tooltip>
  )
}

function ItemCell({ cell }: { cell?: WtCell }) {
  if (!cell) return null
  const st = STATUS_STYLE[cell.status] ?? STATUS_STYLE.open
  const planned = cell.planned.join('、')
  const execs = cell.executors.join('、') || '－'
  return (
    <Tooltip title={<span style={{ whiteSpace: 'pre-line' }}>{`${st.label}\n排：${planned || '（無排定欄位）'}\n執：${execs}`}</span>}>
      <div style={{
        background: st.bg, borderLeft: `3px solid ${st.border}`, borderRadius: 3, padding: '1px 4px',
        fontSize: 11, lineHeight: '15px', overflow: 'hidden', cursor: 'pointer',
      }}>
        {planned && <div style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: '#374151' }}>排：{planned}</div>}
        <div style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: '#111827' }}>執：{execs}</div>
        {cell.status === 'abnormal' && <div style={{ whiteSpace: 'nowrap', fontWeight: 600, color: '#b91c1c' }}>異常</div>}
        {!!cell.text?.length && <div style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', fontWeight: 600, color: '#1d4ed8' }}>值：{cell.text.join('、')}</div>}
      </div>
    </Tooltip>
  )
}

export default function WorkTableTab({ getContainer: parentContainer, apiBase = 'war-room' }: {
  getContainer?: () => HTMLElement
  /** 呼叫哪一組 API：戰情 KPI 'war-room'（預設）／集團決策 Dashboard 'exec-work-dashboard' */
  apiBase?: WtApiBase
} = {}) {
  const [month, setMonth] = useState<Dayjs>(dayjs())
  const [data, setData] = useState<WtWorkTable | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [venue, setVenue] = useState<VenueFilter>('全部')
  const [groups, setGroups] = useState<string[]>([])
  const [keyword, setKeyword] = useState('')
  const [pick, setPick] = useState<CellPick | null>(null)
  const [expanded, setExpanded] = useState<Set<string>>(new Set())   // 展開的項目父列 key；預設全部收合（只看到項目列）
  const [nameOpen, setNameOpen] = useState<Set<string>>(new Set())    // 項目名稱已展開全文的父列 key；預設 2 行
  const [cellLoading, setCellLoading] = useState(false)
  const itemsRef = useRef<HTMLDivElement>(null)

  // 點模組小計卡：一般點擊只看該模組（再點同一張取消）；Ctrl（Mac 為 Cmd）＋點＝多選切換；點後不捲動，維持原位置
  // keys 為一張卡包含的模組（合併卡為多個）；選中＝全部 keys 都在 groups 內
  const pickGroup = (keys: string[], e: React.MouseEvent) => {
    const all = keys.every(k => groups.includes(k))
    if (e.ctrlKey || e.metaKey) {
      setGroups(all ? groups.filter(k => !keys.includes(k)) : [...new Set([...groups, ...keys])])
    } else {
      setGroups(all && groups.length === keys.length ? [] : keys)
    }
  }

  // 本 TAB 全螢幕（Drawer／彈出層掛在全螢幕元素內才看得到）
  const rootRef = useRef<HTMLDivElement>(null)
  const [isFs, setIsFs] = useState(false)
  useEffect(() => {
    const on = () => setIsFs(!!rootRef.current && document.fullscreenElement === rootRef.current)
    document.addEventListener('fullscreenchange', on)
    return () => document.removeEventListener('fullscreenchange', on)
  }, [])
  const toggleFs = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => undefined)
    else rootRef.current?.requestFullscreen().catch(() => undefined)
  }
  const fsContainer = useCallback(() => rootRef.current ?? document.body, [])
  const getContainer = isFs ? fsContainer : parentContainer

  const openCell = async (r: WtRow, day: number) => {
    const cell = r.cells[String(day)]
    if (!cell) return
    setCellLoading(true)
    try {
      // 後端依來源直接組工作日誌同格式的列（週期保養有維修記錄時日期不同，也找得到）
      const found = await fetchWarRoomWorkTableCell(r.source, month.date(day).format('YYYY-MM-DD'), cell.ids ?? [], apiBase)
      if (!found.length) {
        message.info('這一格的原始紀錄已不存在（可能已在 Ragic 刪除），請按「重新整理」')
        return
      }
      setPick({ row: r, day, candidates: found, current: found[0] })
    } catch {
      message.error('明細載入失敗')
    } finally {
      setCellLoading(false)
    }
  }

  const load = useCallback((refresh = false) => {
    setLoading(true)
    setError(null)
    fetchWarRoomWorkTable(month.format('YYYY-MM'), refresh, apiBase)
      .then(setData)
      .catch(e => setError(e?.response?.data?.detail || '載入失敗'))
      .finally(() => setLoading(false))
  }, [month, apiBase])

  useEffect(() => { load(false) }, [load])

  const onExport = async () => {
    setExporting(true)
    try {
      await downloadWarRoomWorkTable(month.format('YYYY-MM'), apiBase, { venue, groups, q: keyword.trim() })
    } catch {
      message.error('匯出失敗')
    } finally {
      setExporting(false)
    }
  }

  const kw = keyword.trim()
  const venueFlag = venue === '飯店' ? '飯' : venue === '商場' ? '商' : ''

  const roster = useMemo(() => (data?.roster ?? []).filter(p =>
    (!venueFlag || p.venues.includes(venueFlag)) && (!kw || p.name.includes(kw)),
  ), [data, venueFlag, kw])

  const rows = useMemo(() => (data?.rows ?? []).filter(r => {
    if (!matchVenue(r.venue, venue)) return false
    if (groups.length && !groups.includes(r.group)) return false
    if (kw) {
      const names = Object.values(r.cells).flatMap(c => [...c.planned, ...c.executors]).concat(r.planned_only ?? [])
      const text = `${r.parent_name} ${r.child_no} ${r.child_name}`
      if (!names.some(n => n.includes(kw)) && !text.includes(kw)) return false
    }
    return true
  }), [data, venue, groups, kw])

  const days = data?.days ?? []

  // 子項依「項目」分組（group＋母項編號＋母項名稱）；無母項名稱的列維持平鋪。收合狀態；關鍵字命中時全部展開
  const { flatRows, groupKeys } = useMemo(() => {
    type Entry = { kind: 'row'; row: WtRow } | { kind: 'group'; key: string; head: WtRow; children: WtRow[] }
    const entries: Entry[] = []
    const byKey = new Map<string, Extract<Entry, { kind: 'group' }>>()
    for (const r of rows) {
      if (!r.parent_name) { entries.push({ kind: 'row', row: r }); continue }
      const key = `G|${r.group}|${r.parent_no}|${r.parent_name}`
      let g = byKey.get(key)
      if (!g) { g = { kind: 'group', key, head: r, children: [] }; byKey.set(key, g); entries.push(g) }
      g.children.push(r)
    }
    const flat: TRow[] = []
    for (const e of entries) {
      if (e.kind === 'row') { flat.push(e.row); continue }
      const aggByDay: NonNullable<TRow['aggByDay']> = {}
      for (const c of e.children) {
        for (const [dk, cell] of Object.entries(c.cells)) {
          const a = aggByDay[dk] ?? (aggByDay[dk] = { done: 0, total: 0, status: 'done' })
          a.total += 1
          if (cell.status === 'done') a.done += 1
          if (STATUS_RANK[cell.status] > STATUS_RANK[a.status]) a.status = cell.status
        }
      }
      flat.push({
        ...e.head, key: e.key, isGroup: true, groupCount: e.children.length, aggByDay,
        child_no: '', child_name: '', ragic_url: '', unscheduled: false, planned_only: [], cells: {},
      })
      if (kw || expanded.has(e.key)) flat.push(...e.children)
    }
    return { flatRows: flat, groupKeys: [...byKey.keys()] }
  }, [rows, expanded, kw])

  const allExpanded = groupKeys.length > 0 && groupKeys.every(k => expanded.has(k))

  const toggleGroup = (k: string) => setExpanded(s => {
    const n = new Set(s)
    if (n.has(k)) n.delete(k)
    else n.add(k)
    return n
  })

  // 模組下拉選項：依場域過濾，用 useMemo 穩定參考，避免每次 render 重建
  const groupOptions = useMemo(() => (data?.groups ?? [])
    .filter(g => matchVenue(g.venue, venue))
    .map(g => ({ value: g.key, label: `${g.venue}｜${g.label}（${g.rows}）` })), [data, venue])

  // 模組小計：依場域篩選，只列本月有工作的模組；第一張為合計
  const summaryGroups = useMemo(() => (data?.groups ?? []).filter(g =>
    g.items > 0 && matchVenue(g.venue, venue)), [data, venue])

  const rosterColumns = useMemo(() => [
    {
      title: '班表人員', key: 'name', fixed: 'left' as const, width: 150,
      render: (_: unknown, p: WtPerson) => (
        <Space size={2} wrap>
          <Text strong style={{ fontSize: 13 }}>{p.name}</Text>
          <VenueTags venues={p.venues} />
          {!p.in_roster && <Tag style={{ fontSize: 11, paddingInline: 4 }}>不在班表</Tag>}
        </Space>
      ),
    },
    ...days.map(d => ({
      title: <div style={{ textAlign: 'center', lineHeight: '14px', color: d.is_weekend ? '#dc2626' : undefined }}>{d.day}<br /><span style={{ fontSize: 11 }}>{d.weekday}</span></div>,
      key: `d${d.day}`, width: DAY_W_ROSTER, align: 'center' as const,
      onCell: () => ({ style: { padding: 2, background: d.is_today ? '#eff6ff' : d.is_weekend ? '#f9fafb' : undefined } }),
      render: (_: unknown, p: WtPerson) => <RosterCell cell={p.cells[String(d.day)]} multi={p.venues.length > 1} />,
    })),
    { title: '出勤天數', dataIndex: 'work_days', key: 'wd', fixed: 'right' as const, width: 88, align: 'right' as const,
      render: (v: number) => `${v} 天` },
    { title: twoLine('班表工時', '(h)'), dataIndex: 'work_minutes', key: 'wm', fixed: 'right' as const, width: 90, align: 'right' as const,
      render: (v: number) => (v / 60).toFixed(1) },
    { title: '執行件數', dataIndex: 'exec_total', key: 'ex', fixed: 'right' as const, width: 88, align: 'right' as const },
    { title: twoLine('平均工時', '(分/日)'), key: 'avg', fixed: 'right' as const, width: 96, align: 'right' as const,
      render: (_: unknown, p: WtPerson) => (
        <Tooltip title={p.work_days > 0
          ? `平均＝總工時÷出勤天數（${p.work_days} 天）`
          : `出勤 0 天（不在班表），改除以有工時的天數（${p.journal_days} 天）`}>
          <span>{p.avg_minutes ? fmt(p.avg_minutes) : '—'}</span>
        </Tooltip>
      ) },
    { title: twoLine('總工時', '(分)'), dataIndex: 'journal_minutes', key: 'jm', fixed: 'right' as const, width: 90, align: 'right' as const,
      render: (v: number) => fmt(v) },
  ], [days])

  // 本日排班人員：每天班表中 working 班別的人（依場域篩選；同一人同日只列一次）
  // 本日排班人員：依班別所屬班表（shift.venue：飯／商）分開計算，不看人員的 venues 清單
  type StaffFlag = '飯' | '商'
  const staffByFlag = useMemo(() => {
    const m: Record<StaffFlag, Record<number, { name: string; tip: string }[]>> = { 飯: {}, 商: {} }
    for (const p of data?.roster ?? []) {
      for (const [dk, cell] of Object.entries(p.cells)) {
        for (const s of cell.shifts) {
          if (!s.working) continue
          if (s.venue !== '飯' && s.venue !== '商') continue
          const f = s.venue as StaffFlag
          const d = Number(dk)
          const list = m[f][d] ?? (m[f][d] = [])
          if (list.some(x => x.name === p.name)) continue
          list.push({ name: p.name, tip: `${p.name}　${s.venue}${s.code}${s.start ? `　${s.start}-${s.end}` : ''}` })
        }
      }
    }
    return m
  }, [data])

  // 要顯示哪些班表：場域選飯店／商場→該班表；全部＋有選卡→依所選模組的場域；全部＋沒選卡→兩段
  const staffFlags = useMemo<StaffFlag[]>(() => {
    if (venue === '飯店') return ['飯']
    if (venue === '商場') return ['商']
    if (groups.length) {
      const vs = (data?.groups ?? []).filter(g => groups.includes(g.key)).map(g => g.venue)
      const f: StaffFlag[] = []
      if (vs.includes('飯店')) f.push('飯')
      if (vs.some(v => v !== '飯店')) f.push('商')
      return f.length ? f : ['飯', '商']
    }
    return ['飯', '商']
  }, [venue, groups, data])

  const dayStaffTitle = (day: number) => {
    const split = staffFlags.length > 1
    const tipText = staffFlags
      .map(f => (staffByFlag[f][day] ?? []).map(x => (split ? `[${f}] ` : '') + x.tip).join('\n'))
      .filter(Boolean).join('\n')
    return (
      <Tooltip title={tipText ? <span style={{ whiteSpace: 'pre-line' }}>{tipText}</span> : '本日無排班'}>
        <div style={{ fontSize: 10, lineHeight: '13px', color: '#374151', textAlign: 'center', maxHeight: 84, overflow: 'hidden', wordBreak: 'break-all' }}>
          {staffFlags.map(f => {
            const list = staffByFlag[f][day] ?? []
            return (
              <div key={f} style={{ marginBottom: split ? 2 : 0 }}>
                <div style={{ color: '#1B3A5C', fontWeight: 600 }}>
                  {split && <Tag color={f === '飯' ? 'blue' : 'orange'} style={{ marginInlineEnd: 3, fontSize: 10, lineHeight: '14px', padding: '0 3px' }}>{f}</Tag>}
                  {list.length} 人
                </div>
                {list.length ? list.map(x => x.name).join('、') : '—'}
              </div>
            )
          })}
        </div>
      </Tooltip>
    )
  }

  // 模組欄已隱藏：類別圖示移到母項欄前，Tooltip 顯示「類別｜模組名稱」
  const itemColumns = useMemo(() => [
    {
      title: '本日排班人員',
      key: 'left-grp',
      children: [
        { title: '場域', dataIndex: 'venue', key: 'venue', fixed: 'left' as const, width: 52 },
        { title: (
            <Space size={4} wrap={false}>
              <span>項目／子項</span>
              {groupKeys.length > 0 && (
                <Tooltip title={allExpanded ? '全部收合' : '全部展開'}>
                  <Button size="small" type="text" style={{ padding: '0 4px', color: '#1B3A5C' }}
                          icon={allExpanded ? <MinusSquareOutlined /> : <PlusSquareOutlined />}
                          aria-label={allExpanded ? '全部收合' : '全部展開'}
                          onClick={e => { e.stopPropagation(); setExpanded(allExpanded ? new Set() : new Set(groupKeys)) }} />
                </Tooltip>
              )}
            </Space>
          ), key: 'parent', fixed: 'left' as const, width: 320,
          render: (_: unknown, r: TRow) => {
            // 子列：子項縮排顯示在項目之下（展開才看得到）
            if (!r.isGroup) {
              // 有母項的子列縮排、不顯示類別圖示；沒有母項的平鋪列（巡檢、交辦、緊急）顯示類別圖示
              const flat = !r.parent_name
              const label = <>{r.child_no && <Text type="secondary" style={{ fontSize: 12 }}>{r.child_no} </Text>}{r.child_name}</>
              const full = `${r.child_no} ${r.child_name}`.trim()
              return (
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 4, paddingLeft: flat ? 0 : 24, fontSize: 12, lineHeight: '16px' }}>
                  {flat && CATEGORY_ICON[r.category] && (
                    <Tooltip title={`${r.category}｜${r.module}`}>
                      <span style={{ color: CATEGORY_COLOR[r.category as keyof typeof CATEGORY_COLOR], fontSize: 14, flexShrink: 0, paddingTop: 1 }}>
                        {CATEGORY_ICON[r.category]}
                      </span>
                    </Tooltip>
                  )}
                  <Tooltip title={full}>
                    <div style={{ flex: 1, minWidth: 0, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' as const, overflow: 'hidden' }}>
                      {r.ragic_url ? <a href={r.ragic_url} target="_blank" rel="noreferrer">{label}</a> : label}
                      {r.unscheduled && <Tag color="default" style={{ marginInlineStart: 4, fontSize: 10, paddingInline: 3 }}>未排定日期</Tag>}
                      {r.unscheduled && r.planned_only && r.planned_only.length > 0 && (
                        <div><Text type="secondary" style={{ fontSize: 11 }}>排：{r.planned_only.join('、')}</Text></div>
                      )}
                    </div>
                  </Tooltip>
                </div>
              )
            }
            // 項目（父列）：點列收合／展開；名稱預設 2 行，點名稱展開全文
            const isOpen = kw || expanded.has(r.key)
            const full = nameOpen.has(r.key)
            return (
              <span onClick={() => toggleGroup(r.key)} title={isOpen ? '點擊收合' : '點擊展開'}
                    style={{ display: 'flex', alignItems: 'flex-start', gap: 4, width: '100%', cursor: kw ? 'default' : 'pointer' }}>
                <span style={{ paddingTop: 3, flexShrink: 0 }}>
                  {isOpen ? <DownOutlined style={{ fontSize: 10, color: '#6b7280' }} /> : <RightOutlined style={{ fontSize: 10, color: '#6b7280' }} />}
                </span>
                {CATEGORY_ICON[r.category] && (
                  <Tooltip title={`${r.category}｜${r.module}`}>
                    <span style={{ color: CATEGORY_COLOR[r.category as keyof typeof CATEGORY_COLOR], fontSize: 14, flexShrink: 0, paddingTop: 1 }}>
                      {CATEGORY_ICON[r.category]}
                    </span>
                  </Tooltip>
                )}
                <Tooltip title={`${r.parent_no} ${r.parent_name}`.trim()}>
                  <span
                    onClick={e => {
                      e.stopPropagation()
                      setNameOpen(s => { const n = new Set(s); if (n.has(r.key)) n.delete(r.key); else n.add(r.key); return n })
                    }}
                    title={full ? '點擊收合名稱' : '點擊展開全文'}
                    style={{
                      flex: 1, minWidth: 0, fontSize: 12, fontWeight: 600, lineHeight: '17px', wordBreak: 'break-all',
                      ...(full ? {} : { display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' as const, overflow: 'hidden' }),
                    }}>
                    {r.parent_no && <span style={{ color: '#6b7280', fontWeight: 400 }}>{r.parent_no} </span>}{r.parent_name}
                  </span>
                </Tooltip>
                <Tag style={{ marginInlineStart: 0, fontSize: 10, lineHeight: '14px', paddingInline: 4, flexShrink: 0 }}>{r.groupCount} 子項</Tag>
              </span>
            )
          } },
      ],
    },
    ...days.map(d => ({
      title: dayStaffTitle(d.day),
      key: `g${d.day}`,
      children: [{
        title: <div style={{ textAlign: 'center', lineHeight: '14px', color: d.is_weekend ? '#dc2626' : undefined }}>{d.day}<br /><span style={{ fontSize: 11 }}>{d.weekday}</span></div>,
        key: `d${d.day}`, width: DAY_W_ITEM,
        onCell: (r: WtRow) => ({
          style: { padding: 2, background: d.is_today ? '#eff6ff' : d.is_weekend ? '#f9fafb' : undefined },
          onClick: () => { if (r.cells[String(d.day)]) openCell(r, d.day) },
        }),
        render: (_: unknown, r: TRow) => (r.isGroup ? <GroupDayCell agg={r.aggByDay?.[String(d.day)]} missing={!!r.tab_missing_days?.includes(d.day)} /> : <ItemCell cell={r.cells[String(d.day)]} />),
      }],
    })),
  ], [days, month, staffByFlag, staffFlags, expanded, kw, groupKeys, nameOpen, allExpanded])

  const rosterWidth = 150 + days.length * DAY_W_ROSTER + 88 + 90 + 88 + 96 + 90
  const itemWidth = 372 + days.length * DAY_W_ITEM   // 模組欄與子項欄已隱藏／併入項目：left 兩欄 52+320
  const tableY = isFs ? 'calc(100vh - 360px)' : 640

  const pickCell = pick ? pick.row.cells[String(pick.day)] : undefined
  const drawerExtra = pick ? [
    { label: '排班執行表', value: `${month.format('YYYY/MM')}/${String(pick.day).padStart(2, '0')}　${pick.row.venue}｜${pick.row.module}` },
    { label: '排定人員', value: pickCell?.planned.join('、') || '—' },
    { label: '執行人員', value: pickCell?.executors.join('、') || '—' },
    ...(pick.candidates.length > 1 ? [{
      label: `同格紀錄（${pick.candidates.length}）`,
      value: (
        <Space size={4} wrap>
          {pick.candidates.map(c => (
            <Button key={c.ragic_id} size="small" type={c === pick.current ? 'primary' : 'default'}
                    onClick={() => setPick({ ...pick, current: c })}>
              {c.task || c.ragic_id}
            </Button>
          ))}
        </Space>
      ),
    }] : []),
  ] : undefined

  return (
    <div ref={rootRef} style={isFs ? { background: '#f0f4f8', height: '100vh', overflowY: 'auto', padding: 16 } : undefined}>
    <ConfigProvider getPopupContainer={getContainer}>
    <Space direction="vertical" style={{ width: '100%' }} size={12}>
      <Card size="small">
        <Space wrap size={12} style={{ width: '100%', justifyContent: 'space-between' }}>
          <Space wrap size={8}>
            <DatePicker picker="month" allowClear={false} value={month} onChange={v => v && setMonth(v)} />
            <Segmented<VenueFilter> options={['全部', '飯店', '商場']} value={venue} onChange={setVenue} />
            <Select
              mode="multiple" allowClear placeholder="全部模組" style={{ width: 200 }}
              maxTagCount={0} maxTagPlaceholder={(omitted) => `已選 ${omitted.length} 個模組`}
              popupMatchSelectWidth={false}
              value={groups} onChange={setGroups} options={groupOptions}
            />
            <Input.Search allowClear placeholder="人員或項目" style={{ width: 180 }} onSearch={setKeyword}
                          onChange={e => { if (!e.target.value) setKeyword('') }} />
          </Space>
          <Space wrap size={8}>
            {data?.generated_at && <Text type="secondary" style={{ fontSize: 12 }}>資料時間 {data.generated_at}</Text>}
            <Button icon={<ReloadOutlined />} onClick={() => load(true)} loading={loading}>重新整理</Button>
            <Button type="primary" icon={<DownloadOutlined />} onClick={onExport} loading={exporting}>匯出 Excel</Button>
            <Button icon={isFs ? <FullscreenExitOutlined /> : <FullscreenOutlined />} onClick={toggleFs}>
              {isFs ? '離開全螢幕' : '全螢幕'}
            </Button>
          </Space>
        </Space>
        <Space wrap size={12} style={{ marginTop: 8 }}>
          {(Object.keys(STATUS_STYLE) as WtStatus[]).map(k => (
            <Space key={k} size={4}>
              <span style={{ display: 'inline-block', width: 14, height: 14, background: STATUS_STYLE[k].bg, borderLeft: `3px solid ${STATUS_STYLE[k].border}` }} />
              <Text style={{ fontSize: 12 }}>{STATUS_STYLE[k].label}</Text>
            </Space>
          ))}
          {Object.keys(CATEGORY_ICON).map(c => (
            <Space key={c} size={2}><CategoryIcon category={c} /><Text style={{ fontSize: 12 }}>{c}</Text></Space>
          ))}
          <Text type="secondary" style={{ fontSize: 12 }}>
            點日期格可看明細；排＝主管排定人員（週期保養取 Ragic 主管排定表、交辦／緊急取交辦主管，其餘沒有排定欄位）；執＝實際執行人員（同工作日誌口徑）；週期保養排定日期不在本月的子項不列出
          </Text>
        </Space>
      </Card>

      {error && <Alert type="error" showIcon message={error} />}

      <Spin spinning={loading} tip="整月資料計算中，第一次載入約需數十秒…">
        {/* 班表預設收合，點標題才展開 */}
        <Collapse
          size="small" style={{ marginBottom: 12, background: '#fff' }}
          defaultActiveKey={[]}
          items={[{
            key: 'roster',
            label: <Text strong>{`班表（飯店＋商場，同一人合併）— ${month.format('YYYY 年 M 月')}`}</Text>,
            extra: <Text type="secondary" style={{ fontSize: 12 }}>{roster.length} 人</Text>,
            children: roster.length ? (
              <Table<WtPerson>
                size="small" bordered rowKey="name" pagination={false}
                columns={rosterColumns} dataSource={roster}
                scroll={{ x: rosterWidth, y: 420 }}
              />
            ) : <Empty description={data ? '本月沒有班表資料' : ''} />,
          }]}
        />

        {summaryGroups.length > 0 && (
          <Card size="small" style={{ marginBottom: 12 }}
                title={`模組小計（${month.format('YYYY 年 M 月')}整月）`}
                extra={<Text type="secondary" style={{ fontSize: 12 }}>點卡片＝只看該模組；Ctrl＋點＝多選；再點一次取消</Text>}>
            {/* 4 欄 × 2 列；row 1 商場＋全棟、row 2 飯店；場域篩選時只顯示對應列 */}
            {(() => {
              const byKey = new Map(summaryGroups.map(g => [g.key, g] as const))
              const showMall = venue !== '飯店'
              const showHotel = venue === '全部' || venue === '飯店'
              return (
                <div style={{ overflowX: 'auto' }}>
                  {/* 寬度 ≥1100px 滿版；更窄時橫向捲動，不換行亂掉 */}
                  <div style={{ display: 'grid', gridTemplateColumns: SUMMARY_COLS, gap: 8, width: '100%', minWidth: 1100 }}>
                    {SUMMARY_CELLS.filter(c => (c.row === 1 ? showMall : showHotel)).map(c => {
                      const present = c.keys.map(k => byKey.get(k)).filter((g): g is WtGroup => !!g)
                      const pos = { gridRow: c.row, gridColumn: c.col - 1 }   // 合計卡已移除，卡片左移一欄
                      if (!present.length) return null   // 沒有資料的位置不保留空框
                      const merge = c.keys.length > 1 ? CARD_MERGE.find(m => m.keys.includes(c.keys[0])) : undefined
                      const label = c.label ?? merge?.label
                      const g = label ? mergeGroups(present, label) : present[0]
                      const pk = present.map(x => x.key)
                      return (
                        <div key={pk.join('+')} style={pos}>
                          <GroupSummaryCard g={g} venues={[...new Set(present.map(x => x.venue))]}
                            active={pk.every(k => groups.includes(k))} onClick={e => pickGroup(pk, e)}
                            plannedNote={c.keys.includes('ihg') ? 'IHG 無排定人員，不計預排' : undefined} />
                        </div>
                      )
                    })}
                  </div>
                </div>
              )
            })()}
          </Card>
        )}

        <div ref={itemsRef} style={{ scrollMarginTop: 8 }}>
          <Card size="small"
                title={`工作子項 × 日（${rows.length} 列）${groups.length ? filterTitle(groups, data?.groups ?? []) : ''}`}
                extra={
                  <Space size={6}>
                    {groupKeys.length > 0 && <Button size="small" onClick={() => setExpanded(new Set(groupKeys))}>全部展開</Button>}
                    {groupKeys.length > 0 && <Button size="small" onClick={() => setExpanded(new Set())}>全部收合</Button>}
                    {groups.length > 0 && <Button size="small" onClick={() => setGroups([])}>清除篩選</Button>}
                  </Space>
                }>
            {rows.length ? (
              <Table<TRow>
                size="small" bordered rowKey="key" pagination={false} virtual loading={cellLoading}
                columns={itemColumns} dataSource={flatRows}
                scroll={{ x: itemWidth, y: tableY }}
              />
            ) : <Empty description={data ? '沒有符合條件的工作' : ''} />}
          </Card>
        </div>
      </Spin>
    </Space>
    <JournalRowDrawer
      row={pick?.current ?? null}
      onClose={() => setPick(null)}
      extra={drawerExtra}
      getContainer={getContainer}
    />
    </ConfigProvider>
    </div>
  )
}
