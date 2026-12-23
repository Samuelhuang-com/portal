/**
 * 戰情 KPI — 「巡檢城市」TAB（2026-12-23 新增；規格 docs/SPEC_war_room.md §2）
 *
 * 中文名稱：巡檢城市　英文名稱：Inspection City
 * 前端路由：/war-room（TAB key：city）　後端：GET /war-room/overview（沿用值班總覽）＋ /war-room/city-people
 *
 * 巡檢模組（列）× 近 7 日（欄），每格一棟建築：
 *   - 高度＝該日「異常＋未填」點位數（可切換只看異常）；越高越需要處理，全部正常＝平地
 *   - 紅＝異常（疊在最上層，附警示燈）、橘＝未填、藍＝今日尚未到截止時間的待巡檢、公園＝全部正常、斜線空地＝無應巡檢紀錄
 *   - 點建築開明細抽屜（該日異常／未填點位），點點位開設備履歷；拖曳可旋轉
 *   - 可切換 2D 表格（手機寬度預設 2D）
 *   - 人偶＝當天在工作日誌有該模組紀錄的具名人員（GET /war-room/city-people，2026-12-23）；明細抽屜列姓名與工時
 * 3D 場景在 cityEngine.ts（WebGL2，不新增套件）；瀏覽器不支援時自動改用本檔的 SVG 版（CitySvg）。口徑與「值班總覽」完全相同。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Button, DatePicker, Drawer, Empty, Segmented, Space, Spin, Table, Tag, Typography } from 'antd'
import { LeftOutlined, ReloadOutlined, RightOutlined } from '@ant-design/icons'
import dayjs, { type Dayjs } from 'dayjs'

import {
  fetchWarRoomCityPeople, fetchWarRoomOverview, type WrCityPeople, type WrCityPerson, type WrOverview, type WrOverviewItem, type WrOverviewModule, type WrOverviewTrendDay,
} from '@/api/warRoom'
import { fetchLastUpdated, type LastUpdatedResult } from '@/api/ragic'
import { useIsMobile } from '@/hooks/useIsMobile'
import { AssetHistoryDrawer, type AssetTarget } from './AssetHistory'
import { createCityEngine, pointsPerFloor, type CityEngine } from './cityEngine'
import { FRESH_SOURCES, STATUS_TEXT } from './OverviewTab'

const { Text } = Typography

/** 今天的畫面每 5 分鐘自動更新（overview 需重算 7 天點位，不宜太頻繁） */
const AUTO_REFRESH_MS = 5 * 60 * 1000
const CHART_H = 540
const MAX_H = 2.3          // 最高建築（格為單位）
const MIN_H = 0.14         // 有件數時的最低高度，避免 1 件看不到
const FLAT_H = 0.05        // 全部正常的平地厚度
const CELL_X = 1.2
const CELL_Z = 1.3
const HALF = 0.42          // 建築半寬
const PITCH = 0.62
const YAW_LIMIT = 1.05

const COLOR = { abnormal: '#e74c3c', unchecked: '#faad14', pending: '#4BA8E8', ok: '#52c41a', none: '#bfbfbf' }

type Metric = 'all' | 'abnormal'
type CellState = 'none' | 'ok' | 'issue'

interface Cell {
  key: string
  module: WrOverviewModule
  day: WrOverviewTrendDay
  mi: number
  di: number
  state: CellState
  abnormal: number
  unchecked: number
  /** 依目前指標計入高度的件數 */
  count: number
  /** 今日尚未到截止時間：未填屬「待巡檢」，不算逾時 */
  pending: boolean
  /** 當天在工作日誌有此模組紀錄的人 */
  people: WrCityPerson[]
}

function shade(hex: string, k: number): string {
  const n = parseInt(hex.slice(1), 16)
  const c = [n >> 16, (n >> 8) & 255, n & 255].map(v => Math.round(Math.min(255, v * k)))
  return `rgb(${c.join(',')})`
}

const openColor = (c: Cell) => (c.pending ? COLOR.pending : COLOR.unchecked)
const openText = (c: Cell) => (c.pending ? '待巡檢' : '未填')

const hours = (min: number) => (min ? `${(min / 60).toFixed(1)} 小時` : '—')

function peopleText(list: WrCityPerson[]): string {
  if (!list.length) return ''
  const names = list.slice(0, 4).map(p => p.name).join('、')
  return `｜人員：${names}${list.length > 4 ? ` 等 ${list.length} 人` : ''}`
}

function describe(c: Cell): string {
  if (c.state === 'none') return `無應巡檢紀錄${peopleText(c.people)}`
  const cov = c.day.coverage === null ? '—' : `${c.day.coverage}%`
  return `異常 ${c.abnormal}、${openText(c)} ${c.unchecked}、涵蓋率 ${cov}${peopleText(c.people)}`
}

function buildCells(data: WrOverview, metric: Metric, people: WrCityPeople | null): Cell[] {
  const beforeDeadline = data.is_today && data.generated_at.slice(11, 16) < data.deadline
  return data.modules.flatMap((m, mi) => m.trend.map((day, di) => {
    const judged = day.normal + day.abnormal + day.unchecked
    const count = metric === 'all' ? day.abnormal + day.unchecked : day.abnormal
    return {
      key: `${m.module}|${day.date}`, module: m, day, mi, di,
      state: (!judged ? 'none' : count ? 'issue' : 'ok') as CellState,
      abnormal: day.abnormal, unchecked: day.unchecked, count,
      pending: beforeDeadline && day.date === data.date,
      people: people?.days[day.date]?.[m.module] ?? [],
    }
  }))
}

/** 高度由目前值補間到目標值；使用者設定「減少動態效果」時直接到位 */
function useAnimatedHeights(target: Record<string, number>): Record<string, number> {
  const [now, setNow] = useState<Record<string, number>>({})
  const ref = useRef(now)
  useEffect(() => {
    const from = ref.current
    const apply = (k: number) => {
      const next: Record<string, number> = {}
      Object.keys(target).forEach(key => {
        const a = from[key] ?? 0
        next[key] = a + (target[key] - a) * k
      })
      ref.current = next
      setNow(next)
    }
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) { apply(1); return }
    const t0 = performance.now()
    let raf = 0
    const step = (t: number) => {
      const p = Math.min(1, Math.max(0, (t - t0) / 700))
      apply(1 - (1 - p) ** 3)
      if (p < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [target])
  return now
}

/** 備援：瀏覽器不支援 WebGL2 時使用 */
function CitySvg({ data, cells, onOpen }: { data: WrOverview; cells: Cell[]; onOpen: (c: Cell) => void }) {
  const boxRef = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [yaw, setYaw] = useState(-0.5)
  const [hover, setHover] = useState<Cell | null>(null)
  const drag = useRef<{ x: number; yaw: number; moved: boolean } | null>(null)
  const suppressClick = useRef(false)

  useEffect(() => {
    const el = boxRef.current
    if (!el) return
    const ro = new ResizeObserver(es => setWidth(es[0].contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const target = useMemo(() => {
    const max = Math.max(1, ...cells.map(c => c.count))
    return Object.fromEntries(cells.map(c => [
      c.key,
      c.state === 'none' ? 0 : c.state === 'ok' ? FLAT_H : Math.max(MIN_H, (c.count / max) * MAX_H),
    ]))
  }, [cells])
  const heights = useAnimatedHeights(target)

  const nd = data.trend_days.length
  const nm = data.modules.length
  const gx = (nd * CELL_X) / 2
  const gz = (nm * CELL_Z) / 2

  const cos = Math.cos(yaw), sin = Math.sin(yaw), sp = Math.sin(PITCH), cp = Math.cos(PITCH)
  const raw = (x: number, y: number, z: number): [number, number] => [x * cos - z * sin, (x * sin + z * cos) * sp - y * cp]

  // 依目前角度把整個模型（含最高建築）縮放到畫面內；兩側留給文字標籤
  const padX = Math.min(150, width * 0.16), padTop = 24, padBottom = 44
  const ext = [-gx, gx].flatMap(x => [-gz, gz].flatMap(z => [raw(x, 0, z), raw(x, MAX_H, z)]))
  const x0 = Math.min(...ext.map(p => p[0])), x1 = Math.max(...ext.map(p => p[0]))
  const y0 = Math.min(...ext.map(p => p[1])), y1 = Math.max(...ext.map(p => p[1]))
  const s = Math.max(1, Math.min((width - padX * 2) / (x1 - x0), (CHART_H - padTop - padBottom) / (y1 - y0)))
  const ox = width / 2 - ((x0 + x1) / 2) * s
  const oy = padTop + (CHART_H - padTop - padBottom - (y1 - y0) * s) / 2 - y0 * s
  const P = (x: number, y: number, z: number): [number, number] => {
    const [a, b] = raw(x, y, z)
    return [ox + a * s, oy + b * s]
  }
  const poly = (...pts: [number, number, number][]) => pts.map(p => P(...p).map(v => v.toFixed(1)).join(',')).join(' ')

  const cx = (di: number) => (di + 0.5) * CELL_X - gx
  const cz = (mi: number) => (mi + 0.5) * CELL_Z - gz
  // 由遠到近繪製，近的建築蓋住遠的
  const ordered = [...cells].sort((a, b) =>
    (cx(a.di) * sin + cz(a.mi) * cos) - (cx(b.di) * sin + cz(b.mi) * cos))

  const faces = (x: number, z: number, lo: number, hi: number, color: string) => {
    const sx = sin >= 0 ? x + HALF : x - HALF
    return (
      <>
        <polygon points={poly([sx, lo, z - HALF], [sx, lo, z + HALF], [sx, hi, z + HALF], [sx, hi, z - HALF])} fill={shade(color, 0.66)} />
        <polygon points={poly([x - HALF, lo, z + HALF], [x + HALF, lo, z + HALF], [x + HALF, hi, z + HALF], [x - HALF, hi, z + HALF])} fill={shade(color, 0.84)} />
      </>
    )
  }

  const building = (c: Cell) => {
    const x = cx(c.di), z = cz(c.mi), h = heights[c.key] ?? 0
    const top = (y: number, props: React.SVGProps<SVGPolygonElement>) => (
      <polygon points={poly([x - HALF, y, z - HALF], [x + HALF, y, z - HALF], [x + HALF, y, z + HALF], [x - HALF, y, z + HALF])} {...props} />
    )
    const [tx, ty] = P(x, h, z)
    const label = `${c.module.label} ${c.day.date}：${describe(c)}`
    // 上段＝異常（紅，含屋頂，才不會被前排擋住）、下段＝未填（橘／藍）；比例依件數，異常段至少留可辨識的厚度
    const open = c.count - c.abnormal
    const cut = !c.count || !open ? 0 : c.abnormal ? h - Math.max(h * (c.abnormal / c.count), Math.min(h * 0.5, 0.12)) : h
    const roof = c.state === 'ok' ? COLOR.ok : c.abnormal ? COLOR.abnormal : openColor(c)
    const active = hover?.key === c.key
    const common = { stroke: active ? '#1B3A5C' : 'rgba(255,255,255,0.55)', strokeWidth: active ? 2 : 0.8, strokeLinejoin: 'round' as const }
    return (
      <g
        key={c.key} role="button" tabIndex={0} aria-label={label}
        style={{ cursor: 'pointer', outline: 'none' }}
        onPointerEnter={() => setHover(c)} onPointerLeave={() => setHover(null)}
        onFocus={() => setHover(c)} onBlur={() => setHover(null)}
        onClick={() => { if (!suppressClick.current) onOpen(c) }}
        onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpen(c) } }}
      >
        {c.state === 'none' ? (
          top(0, { fill: '#e8ecf1', stroke: active ? '#1B3A5C' : COLOR.none, strokeWidth: active ? 2 : 1, strokeDasharray: '4 3' })
        ) : (
          <>
            {c.state === 'ok' && faces(x, z, 0, h, COLOR.ok)}
            {c.state === 'issue' && open > 0 && faces(x, z, 0, cut, openColor(c))}
            {c.state === 'issue' && c.abnormal > 0 && faces(x, z, cut, h, COLOR.abnormal)}
            {top(h, { fill: roof, ...common })}
            {c.state === 'issue' && (
              <text x={tx} y={ty} dy="0.35em" textAnchor="middle" fontSize={Math.max(12, Math.min(20, s * 0.24))} fontWeight={700}
                    fill={roof === COLOR.unchecked ? '#3d2c00' : roof === COLOR.pending ? '#0b2740' : '#fff'} pointerEvents="none">
                {c.count}
              </text>
            )}
          </>
        )}
      </g>
    )
  }

  const labelLeft = sin <= 0
  const shown = hover ? cells.find(c => c.key === hover.key) ?? null : null

  return (
    <div ref={boxRef} style={{ position: 'relative', background: '#fff', border: '1px solid #e6eaf0', borderRadius: 8, overflow: 'hidden' }}>
      <div style={{ position: 'absolute', top: 10, left: 14, right: 14, fontSize: 13, pointerEvents: 'none', color: '#1B3A5C', minHeight: 20 }}>
        {shown
          ? <><b>{shown.module.label}　{dayjs(shown.day.date).format('MM/DD')}</b>　{describe(shown)}</>
          : <span style={{ color: '#888' }}>點建築看明細，左右拖曳可旋轉</span>}
      </div>
      <svg
        width="100%" height={CHART_H} role="group" aria-label="巡檢城市：巡檢模組乘以近 7 日"
        style={{ display: 'block', touchAction: 'pan-y', userSelect: 'none' }}
        onPointerDown={e => {
          suppressClick.current = false
          if (e.button === 0) drag.current = { x: e.clientX, yaw, moved: false }
        }}
        onPointerMove={e => {
          const d = drag.current
          if (!d) return
          const dx = e.clientX - d.x
          if (!d.moved && Math.abs(dx) > 5) {
            d.moved = true
            suppressClick.current = true
            e.currentTarget.setPointerCapture(e.pointerId)
          }
          if (d.moved) setYaw(Math.max(-YAW_LIMIT, Math.min(YAW_LIMIT, d.yaw - dx * 0.006)))
        }}
        onPointerUp={() => { drag.current = null }}
        onPointerCancel={() => { drag.current = null }}
        onPointerLeave={() => { if (!drag.current?.moved) drag.current = null }}
      >
        {width > 0 && (
          <>
            <polygon points={poly([-gx, 0, -gz], [gx, 0, -gz], [gx, 0, gz], [-gx, 0, gz])} fill="#f0f4f8" stroke="#d5dde6" />
            {Array.from({ length: nd - 1 }, (_, i) => {
              const x = (i + 1) * CELL_X - gx
              return <polyline key={`x${i}`} points={poly([x, 0, -gz], [x, 0, gz])} stroke="#dde4ec" fill="none" />
            })}
            {Array.from({ length: Math.max(0, nm - 1) }, (_, i) => {
              const z = (i + 1) * CELL_Z - gz
              return <polyline key={`z${i}`} points={poly([-gx, 0, z], [gx, 0, z])} stroke="#dde4ec" fill="none" />
            })}
            {data.trend_days.map((d, i) => {
              const [x, y] = P(cx(i), 0, gz + 0.32)
              const isBase = d === data.date
              return (
                <text key={d} x={x} y={y} dy="0.5em" textAnchor="middle" fontSize={13} fontWeight={isBase ? 700 : 400} fill={isBase ? '#1B3A5C' : '#5b6675'}>
                  {dayjs(d).format('MM/DD')}
                </text>
              )
            })}
            {data.modules.map((m, i) => {
              const [x, y] = P(labelLeft ? -gx - 0.14 : gx + 0.14, 0, cz(i))
              return (
                <text key={m.module} x={x} y={y} dy="0.35em" textAnchor={labelLeft ? 'end' : 'start'} fontSize={13} fontWeight={600} fill="#1B3A5C">
                  {m.label}
                </text>
              )
            })}
            {ordered.map(building)}
          </>
        )}
      </svg>
    </div>
  )
}

/** WebGL 3D 城市；建立失敗或繪圖環境遺失時呼叫 onFail 改用 SVG 版 */
function City3D({ data, cells, onOpen, onFail }: { data: WrOverview; cells: Cell[]; onOpen: (c: Cell) => void; onFail: () => void }) {
  const hostRef = useRef<HTMLDivElement>(null)
  const engine = useRef<CityEngine | null>(null)
  const [hover, setHover] = useState<string | null>(null)
  const live = useRef({ cells, onOpen, onFail })
  live.current = { cells, onOpen, onFail }

  useEffect(() => {
    if (!hostRef.current) return
    try {
      engine.current = createCityEngine(hostRef.current, {
        onHover: setHover,
        onPick: k => { const c = live.current.cells.find(x => x.key === k); if (c) live.current.onOpen(c) },
        onLost: () => live.current.onFail(),
      })
    } catch (e) {
      console.warn('[巡檢城市] 無法使用 WebGL，改用 SVG 版', e)
      live.current.onFail()
    }
    return () => { engine.current?.destroy(); engine.current = null }
  }, [])

  useEffect(() => {
    engine.current?.setScene({
      modules: data.modules.map(m => m.label),
      days: data.trend_days.map(d => dayjs(d).format('MM/DD')),
      baseDay: data.trend_days.indexOf(data.date),
      cells: cells.map(c => ({ key: c.key, mi: c.mi, di: c.di, state: c.state, abnormal: c.abnormal, count: c.count, openColor: openColor(c), people: c.people.length })),
    })
  }, [data, cells])

  const shown = cells.find(c => c.key === hover)
  const pill: React.CSSProperties = {
    position: 'absolute', background: 'rgba(255,255,255,0.92)', color: '#1B3A5C', borderRadius: 16, padding: '5px 12px', fontSize: 13, pointerEvents: 'none',
  }
  return (
    <div style={{ position: 'relative', height: 'clamp(440px, 68vh, 820px)', borderRadius: 10, overflow: 'hidden', background: '#24505f' }}>
      <div ref={hostRef} style={{ position: 'absolute', inset: 0 }} />
      <div style={{ ...pill, top: 12, left: 12 }}>
        {shown
          ? <><b>{shown.module.label}　{dayjs(shown.day.date).format('MM/DD')}</b>　{describe(shown)}</>
          : '點建築看明細｜拖曳旋轉｜Ctrl＋滾輪縮放'}
      </div>
      <Button size="small" style={{ position: 'absolute', right: 12, top: 14 }} onClick={() => engine.current?.resetView()}>重設視角</Button>
    </div>
  )
}

function CityTable({ data, cells, onOpen }: { data: WrOverview; cells: Cell[]; onOpen: (c: Cell) => void }) {
  const byKey = new Map(cells.map(c => [c.key, c] as const))
  return (
    <Table<WrOverviewModule>
      size="small" rowKey="module" dataSource={data.modules} pagination={false} scroll={{ x: 'max-content' }}
      columns={[
        { title: '巡檢模組', dataIndex: 'label', fixed: 'left', width: 140 },
        ...data.trend_days.map(d => ({
          title: dayjs(d).format('MM/DD'), key: d, align: 'center' as const, width: 84,
          render: (_: unknown, m: WrOverviewModule) => {
            const c = byKey.get(`${m.module}|${d}`)
            if (!c) return <Text type="secondary">無紀錄</Text>
            const who = c.people.length ? <Text type="secondary" style={{ fontSize: 12, marginLeft: 4 }}>{c.people.length} 人</Text> : null
            if (c.state === 'none') {
              return who
                ? <Button type="text" size="small" title={describe(c)} onClick={() => onOpen(c)}><Text type="secondary">無紀錄</Text>{who}</Button>
                : <Text type="secondary">無紀錄</Text>
            }
            const color = c.state === 'ok' ? 'green' : c.abnormal ? 'red' : c.pending ? 'blue' : 'orange'
            return (
              <Button type="text" size="small" title={describe(c)} aria-label={`${m.label} ${d}：${describe(c)}`} onClick={() => onOpen(c)}>
                <Tag color={color} style={{ margin: 0 }}>{c.state === 'ok' ? '正常' : c.count}</Tag>{who}
              </Button>
            )
          },
        })),
      ]}
    />
  )
}

/** 該日明細：基準日直接用畫面資料；其他日期以該日重新查詢同一支 API */
function DayDrawer({ sel, data, onClose, onPoint, getContainer }: {
  sel: Cell | null; data: WrOverview | null; onClose: () => void
  onPoint: (r: WrOverviewItem) => void; getContainer?: () => HTMLElement
}) {
  const [other, setOther] = useState<WrOverview | null>(null)
  const [failed, setFailed] = useState(false)
  const day = sel?.day.date
  const isBase = !!day && day === data?.date

  useEffect(() => {
    setOther(null); setFailed(false)
    if (!day || isBase) return
    let alive = true
    fetchWarRoomOverview(day)
      .then(d => { if (alive) setOther(d) })
      .catch(() => { if (alive) setFailed(true) })
    return () => { alive = false }
  }, [day, isBase])

  const m = (isBase ? data : other)?.modules.find(x => x.module === sel?.module.module)
  return (
    <Drawer
      open={!!sel} width={560} onClose={onClose} getContainer={getContainer}
      title={sel && <Space size={6} wrap><Tag color="blue">巡檢城市</Tag><span>{sel.module.label}：{sel.day.date}</span></Space>}
    >
      {sel && <div style={{ marginBottom: 12 }}>{describe(sel)}</div>}
      {sel && (
        <Table<WrCityPerson>
          size="small" rowKey="name" dataSource={sel.people} pagination={false} style={{ marginBottom: 16 }}
          locale={{ emptyText: '工作日誌沒有該日此模組的具名紀錄' }}
          columns={[
            { title: '人員（工作日誌）', dataIndex: 'name' },
            { title: '筆數', dataIndex: 'rows', width: 70, align: 'right' },
            { title: '工時', dataIndex: 'work_min', width: 100, align: 'right', render: hours },
          ]}
        />
      )}
      {failed ? <Alert type="error" showIcon message="連線失敗，無法取得該日明細" /> : (
        <Table<WrOverviewItem>
          size="small" rowKey="id" loading={!!sel && !m} dataSource={m?.items ?? []} pagination={false}
          locale={{ emptyText: m ? '該日沒有異常或未填的點位' : '載入中' }}
          onRow={r => ({ onClick: () => onPoint(r), style: { cursor: 'pointer' } })}
          columns={[
            { title: '樓層', dataIndex: 'floor_key', width: 70, render: (v: string) => v.toUpperCase() },
            { title: '點位', dataIndex: 'label' },
            { title: '群組', dataIndex: 'group_label', ellipsis: true },
            { title: '狀態', dataIndex: 'status', width: 80, render: (v: string) => <Tag color={STATUS_TEXT[v]?.color}>{STATUS_TEXT[v]?.text ?? v}</Tag> },
          ]}
        />
      )}
      {m && m.items_total > m.items.length && (
        <Text type="secondary" style={{ fontSize: 12 }}>僅顯示前 {m.items.length} 筆，共 {m.items_total} 筆</Text>
      )}
    </Drawer>
  )
}

export default function InspectionCityTab({ getContainer }: { getContainer?: () => HTMLElement }) {
  const isMobile = useIsMobile()
  const [viewPick, setViewPick] = useState<'3d' | '2d' | null>(null)
  const view = viewPick ?? (isMobile ? '2d' : '3d')
  const [metric, setMetric] = useState<Metric>('all')
  const [noGl, setNoGl] = useState(false)
  const [date, setDate] = useState<Dayjs>(dayjs())
  const [data, setData] = useState<WrOverview | null>(null)
  const [people, setPeople] = useState<WrCityPeople | null>(null)
  const [peopleFailed, setPeopleFailed] = useState(false)
  const [fresh, setFresh] = useState<LastUpdatedResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(false)
  const [sel, setSel] = useState<Cell | null>(null)
  const [point, setPoint] = useState<AssetTarget | null>(null)
  const reqId = useRef(0)

  const isToday = date.isSame(dayjs(), 'day')

  const load = useCallback(() => {
    const id = ++reqId.current      // 快速切換日期時，只採用最後一次查詢的結果
    setLoading(true)
    fetchWarRoomOverview(date.format('YYYY-MM-DD'))
      .then(d => { if (id === reqId.current) { setData(d); setError(false) } })
      .catch(() => { if (id === reqId.current) setError(true) })
      .finally(() => { if (id === reqId.current) setLoading(false) })
    // 人員另外查：查不到不影響城市本身
    fetchWarRoomCityPeople(date.format('YYYY-MM-DD'))
      .then(p => { if (id === reqId.current) { setPeople(p); setPeopleFailed(false) } })
      .catch(() => { if (id === reqId.current) { setPeople(null); setPeopleFailed(true) } })
    fetchLastUpdated(FRESH_SOURCES).then(setFresh).catch(() => setFresh(null))
  }, [date])
  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (!isToday) return
    const t = window.setInterval(() => { if (document.visibilityState === 'visible') load() }, AUTO_REFRESH_MS)
    return () => window.clearInterval(t)
  }, [isToday, load])

  const cells = useMemo(() => (data ? buildCells(data, metric, people) : []), [data, metric, people])
  const legend: [string, string][] = [
    [COLOR.abnormal, '異常'],
    ...(metric === 'all' ? [[COLOR.unchecked, '未填'], [COLOR.pending, '今日待巡檢']] as [string, string][] : []),
    [COLOR.ok, metric === 'all' ? '全部正常' : '無異常'],
    [COLOR.none, '無紀錄'],
  ]

  return (
    <div>
      <Space align="center" style={{ width: '100%', justifyContent: 'space-between', marginBottom: 12 }} wrap>
        <Space wrap>
          <Button icon={<LeftOutlined />} aria-label="前一天" onClick={() => setDate(d => d.subtract(1, 'day'))} />
          <DatePicker value={date} allowClear={false} onChange={d => d && setDate(d)} style={{ width: 150 }}
                      disabledDate={d => d.isAfter(dayjs(), 'day')} />
          <Button icon={<RightOutlined />} aria-label="後一天" disabled={!date.isBefore(dayjs(), 'day')} onClick={() => setDate(d => d.add(1, 'day'))} />
          <Button onClick={() => setDate(dayjs())}>今天</Button>
          <Text type="secondary" style={{ fontSize: 12 }}>
            截至所選日期的 7 天
            {fresh?.last_updated && `｜巡檢資料寫入 ${dayjs(fresh.last_updated).format('MM/DD HH:mm')}`}
          </Text>
        </Space>
        <Space wrap>
          <Segmented value={metric} onChange={v => setMetric(v as Metric)}
                     options={[{ label: '異常＋未填', value: 'all' }, { label: '只看異常', value: 'abnormal' }]} />
          <Segmented value={view} onChange={v => setViewPick(v as '3d' | '2d')}
                     options={[{ label: '3D 城市', value: '3d' }, { label: '2D 表格', value: '2d' }]} />
          <Button icon={<ReloadOutlined />} onClick={load}>重新整理</Button>
        </Space>
      </Space>

      {error && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }}
               message={data ? `連線失敗，目前顯示 ${data.date}（${data.generated_at} 產生）的資料` : '連線失敗，無法取得資料，請重新整理'} />
      )}
      {peopleFailed && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="工作日誌人員讀取失敗，畫面暫時不顯示人偶" />}
      <Spin spinning={loading && !data}>
        <div style={{ minHeight: 200, opacity: loading && data && data.date !== date.format('YYYY-MM-DD') ? 0.5 : 1 }}>
          {data && !data.modules.length && <Empty description="目前沒有巡檢模組" />}
          {!!data?.modules.length && (view === '3d'
            ? (noGl
              ? <CitySvg data={data} cells={cells} onOpen={setSel} />
              : <City3D data={data} cells={cells} onOpen={setSel} onFail={() => setNoGl(true)} />)
            : <CityTable data={data} cells={cells} onOpen={setSel} />)}
        </div>
      </Spin>
      <Space wrap size={16} style={{ marginTop: 10, fontSize: 12, color: '#5b6675' }}>
        {legend.map(([c, t]) => (
          <span key={t}><span style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 2, background: c, marginRight: 5 }} />{t}</span>
        ))}
        <span>
          數字＝點位數；越高越需要處理｜人數＝當天工作日誌具名人員
          {view === '3d' && !noGl && '（人偶最多 4 個，其餘以 +N 表示）'}
          {view === '3d' && !noGl && `｜每層樓＝${pointsPerFloor(Math.max(1, ...cells.map(c => c.count)))} 個點位｜車、樹與屋頂設備為裝飾`}
        </span>
      </Space>

      <DayDrawer sel={sel} data={data} onClose={() => setSel(null)} getContainer={getContainer}
                 onPoint={r => setPoint({ type: 'point', id: r.id, label: r.label })} />
      <AssetHistoryDrawer target={point} date={sel?.day.date ?? date.format('YYYY-MM-DD')} onClose={() => setPoint(null)} getContainer={getContainer} />
    </div>
  )
}
