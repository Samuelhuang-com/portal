/**
 * 戰情KPI v2（2026-11-25 新增）
 *
 * 路由：/war-room-v2　權限：war_room_v2_view ＋ .env WAR_ROOM_ALLOWED_EMAILS 白名單（同 v1，/war-room/access 判定）
 * 資料：唯讀共用既有 /api/v1/war-room/overview、/floors、/alerts（不改後端，不複製告警服務）
 * 範圍：只做畫面。告警「寄送」功能不在本頁（不呼叫 /alerts/send）。
 * 設計：重新設計版面（深色指揮艙風），數據流以 SVG 動態流線呈現；不使用 Ant Design。
 *      違反 CLAUDE.md 受保護色票／版型，已依使用者 2026-11-25 指示限定於 v2。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import dayjs from 'dayjs'

import {
  fetchWarRoomAccess,
  fetchWarRoomAlerts,
  fetchWarRoomFloors,
  fetchWarRoomOverview,
  type OverviewLevel,
  type WrAlert,
  type WrFloors,
  type WrOverview,
  type WrOverviewModule,
} from '@/api/warRoom'

import './WarRoomV2.css'

const REFRESH_MS = 60_000

const LEVEL_COLOR: Record<OverviewLevel, string> = {
  critical: '#ff4d6d',
  warning: '#ffb020',
  ok: '#22e4a0',
  none: '#7c8db5',
}
const LEVEL_LABEL: Record<OverviewLevel, string> = {
  critical: '嚴重',
  warning: '注意',
  ok: '正常',
  none: '無資料',
}
const ALERT_RANK: Record<string, number> = { critical: 0, warning: 1, info: 2 }

type SinkKey = 'abnormal' | 'unchecked' | 'normal' | 'no_record'
const SINKS: { key: SinkKey; label: string; color: string }[] = [
  { key: 'abnormal', label: '異常', color: '#ff4d6d' },
  { key: 'unchecked', label: '未填', color: '#ffb020' },
  { key: 'normal', label: '正常', color: '#22e4a0' },
  { key: 'no_record', label: '無紀錄', color: '#7c8db5' },
]

/** 數字滾動動畫 */
function CountNumber({ value, suffix = '' }: { value: number; suffix?: string }) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    const start = performance.now()
    const from = 0
    let raf = 0
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / 800)
      const eased = 1 - Math.pow(1 - t, 3)
      setShown(Math.round(from + (value - from) * eased))
      if (t < 1) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [value])
  return <>{shown}{suffix}</>
}

/** 趨勢線：null 會斷線；y 為 0～100 */
function sparkPath(values: (number | null)[], w = 220, h = 44): string {
  const n = values.length
  if (n < 2) return ''
  let d = ''
  let pen = false
  values.forEach((v, i) => {
    if (v === null || v === undefined) { pen = false; return }
    const x = (i / (n - 1)) * w
    const y = h - (Math.max(0, Math.min(100, v)) / 100) * h
    d += `${pen ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)} `
    pen = true
  })
  return d.trim()
}

/** 數據流：來源模組 → 結果節點（寬度＝件數，流點速度依件數） */
function FlowField({ modules }: { modules: WrOverviewModule[] }) {
  const W = 960
  const ROW = 58
  const TOP = 56
  const srcX = 300
  const sinkX = 800
  const H = Math.max(280, TOP + modules.length * ROW + 24)
  const srcY = (i: number) => TOP + i * ROW
  const sinkY = (k: number) => 48 + k * ((H - 96) / 3)
  const mx = (srcX + sinkX) / 2

  const totals = SINKS.map(s => modules.reduce((sum, m) => sum + (m.today[s.key] ?? 0), 0))

  const paths: { key: string; d: string; color: string; count: number; dur: number; delay: number; width: number }[] = []
  modules.forEach((m, i) => {
    SINKS.forEach((s, k) => {
      const count = m.today[s.key] ?? 0
      if (count <= 0) return
      const y1 = srcY(i)
      const y2 = sinkY(k)
      paths.push({
        key: `${m.module}-${s.key}`,
        d: `M${srcX} ${y1} C${mx} ${y1}, ${mx} ${y2}, ${sinkX - 10} ${y2}`,
        color: s.color,
        count,
        dur: Math.max(1.6, 4.2 - Math.min(count, 20) * 0.12),
        delay: ((i * 0.37 + k * 0.21) % 2.2),
        width: 1.6 + Math.min(12, Math.sqrt(count) * 1.8),
      })
    })
  })

  return (
    <svg className="wr2-flow-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="各模組巡檢結果數據流">
      <defs>
        <radialGradient id="wr2-glow">
          <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.35" />
          <stop offset="100%" stopColor="#38bdf8" stopOpacity="0" />
        </radialGradient>
      </defs>

      {/* 流線底層（寬度＝件數） */}
      {paths.map(p => (
        <path key={`bg-${p.key}`} d={p.d} fill="none" stroke={p.color} strokeOpacity={0.14} strokeWidth={p.width} strokeLinecap="round" />
      ))}
      {/* 流線動態虛線 */}
      {paths.map(p => (
        <path key={`fl-${p.key}`} className="wr2-flow" d={p.d} fill="none" stroke={p.color} strokeOpacity={0.7} strokeWidth={Math.max(1.4, p.width / 3)} strokeLinecap="round" />
      ))}
      {/* 流點 */}
      {paths.map(p => (
        <circle key={`dot-${p.key}`} r={3.4} fill={p.color} className="wr2-dot">
          <animateMotion dur={`${p.dur.toFixed(2)}s`} repeatCount="indefinite" path={p.d} begin={`-${p.delay.toFixed(2)}s`} />
        </circle>
      ))}

      {/* 來源模組節點 */}
      {modules.map((m, i) => {
        const y = srcY(i)
        const c = LEVEL_COLOR[m.level]
        return (
          <g key={m.module}>
            {m.level === 'critical' && <circle cx={srcX} cy={y} r={14} fill="none" stroke={c} className="wr2-ring" />}
            <circle cx={srcX} cy={y} r={11} fill={c} className="wr2-node-core" />
            <text x={srcX - 24} y={y + 4} textAnchor="end" className="wr2-node-label">{m.label}</text>
            <text x={srcX - 24} y={y + 18} textAnchor="end" className="wr2-node-sub">{m.venue_label}</text>
          </g>
        )
      })}

      {/* 結果節點 */}
      {SINKS.map((s, k) => {
        const y = sinkY(k)
        return (
          <g key={s.key}>
            <circle cx={sinkX} cy={y} r={20} fill={s.color} fillOpacity={0.16} stroke={s.color} strokeWidth={1.5} />
            <text x={sinkX} y={y + 5} textAnchor="middle" className="wr2-sink-num" fill={s.color}>{totals[k]}</text>
            <text x={sinkX + 30} y={y + 5} textAnchor="start" className="wr2-sink-label">{s.label}</text>
          </g>
        )
      })}

      {/* 中心光暈，讓流動更有層次 */}
      <circle cx={mx} cy={H / 2} r={120} fill="url(#wr2-glow)" className="wr2-glow" />
    </svg>
  )
}

function ModuleCard({ m, index }: { m: WrOverviewModule; index: number }) {
  const c = LEVEL_COLOR[m.level]
  const cov = m.today.coverage
  const d = sparkPath(m.trend.map(t => t.coverage))
  return (
    <div className="wr2-card" style={{ '--lv': c, animationDelay: `${index * 70}ms` } as React.CSSProperties}>
      <div className="wr2-card-head">
        <span className="wr2-venue">{m.venue_label}</span>
        <span className="wr2-level">{LEVEL_LABEL[m.level]}</span>
      </div>
      <div className="wr2-card-title">{m.label}</div>
      <div className="wr2-card-headline">{m.headline || '—'}</div>

      <div className="wr2-card-stats">
        <span><b style={{ color: '#ff4d6d' }}>{m.today.abnormal}</b> 異常</span>
        <span><b style={{ color: '#ffb020' }}>{m.today.unchecked}</b> 未填</span>
        <span><b style={{ color: '#22e4a0' }}>{m.today.normal}</b> 正常</span>
      </div>

      <div className="wr2-cov-row">
        <span className="wr2-cov-label">涵蓋率</span>
        <span className="wr2-cov-value">{cov === null ? '—' : `${cov}%`}</span>
      </div>
      <div className="wr2-cov-track">
        <div className="wr2-cov-fill" style={{ width: `${cov ?? 0}%` }} />
      </div>

      {d && (
        <svg className="wr2-spark" viewBox="0 0 220 44" preserveAspectRatio="none" aria-label="近 7 日涵蓋率趨勢">
          <path d={d} pathLength={1} className="wr2-spark-line" fill="none" stroke={c} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      )}
    </div>
  )
}

function FloorHeat({ floors }: { floors: WrFloors }) {
  const items = floors.floors.filter(f => f.kind !== 'none' || f.points.length > 0 || f.repairs_count > 0)
  return (
    <div className="wr2-floor-grid">
      {items.map((f, i) => {
        const score = f.point_status.abnormal * 2 + f.repairs_count + f.point_status.unchecked * 0.2
        const alpha = Math.min(0.85, 0.12 + score / 14)
        return (
          <div
            key={f.key}
            className="wr2-floor"
            style={{ background: `rgba(255, 77, 109, ${alpha.toFixed(2)})`, animationDelay: `${i * 40}ms` }}
            title={`${f.label}｜異常 ${f.point_status.abnormal}、未填 ${f.point_status.unchecked}、未完成報修 ${f.repairs_count}`}
          >
            <div className="wr2-floor-name">{f.label}</div>
            <div className="wr2-floor-meta">人員 {f.people_count}｜工作 {f.work_min} 分</div>
            <div className="wr2-floor-meta">異常 {f.point_status.abnormal}｜報修 {f.repairs_count}</div>
          </div>
        )
      })}
    </div>
  )
}

export default function WarRoomV2Page() {
  const [allowed, setAllowed] = useState<boolean | null>(null)
  const [date, setDate] = useState(dayjs().format('YYYY-MM-DD'))
  const [overview, setOverview] = useState<WrOverview | null>(null)
  const [floors, setFloors] = useState<WrFloors | null>(null)
  const [alerts, setAlerts] = useState<WrAlert[]>([])
  const [alertTotals, setAlertTotals] = useState<{ total: number; critical: number }>({ total: 0, critical: 0 })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [updatedAt, setUpdatedAt] = useState('')

  useEffect(() => {
    fetchWarRoomAccess().then(setAllowed)
  }, [])

  const load = useCallback(async (d: string) => {
    setLoading(true)
    const [ov, fl, al] = await Promise.allSettled([
      fetchWarRoomOverview(d),
      fetchWarRoomFloors(d),
      fetchWarRoomAlerts(d),
    ])
    if (ov.status === 'fulfilled') setOverview(ov.value)
    if (fl.status === 'fulfilled') setFloors(fl.value)
    if (al.status === 'fulfilled') {
      setAlerts(al.value.alerts)
      setAlertTotals({ total: al.value.summary.total, critical: al.value.summary.critical })
    }
    const failed = [ov, fl, al].filter(r => r.status === 'rejected').length
    setError(failed ? `有 ${failed} 項資料載入失敗，畫面可能不完整` : null)
    setUpdatedAt(dayjs().format('HH:mm:ss'))
    setLoading(false)
  }, [])

  useEffect(() => {
    if (allowed !== true) return
    load(date)
    const t = window.setInterval(() => load(date), REFRESH_MS)
    return () => window.clearInterval(t)
  }, [allowed, date, load])

  const modules = overview?.modules ?? []

  const kpi = useMemo(() => {
    const abnormal = modules.reduce((s, m) => s + m.today.abnormal, 0)
    const unchecked = modules.reduce((s, m) => s + m.today.unchecked, 0)
    const covs = modules.map(m => m.today.coverage).filter((c): c is number => c !== null)
    const coverage = covs.length ? Math.round(covs.reduce((a, b) => a + b, 0) / covs.length) : 0
    return {
      abnormal,
      unchecked,
      coverage,
      repairsOpen: floors?.summary.repairs_open ?? 0,
      repairsOver7: floors?.summary.repairs_over_7d ?? 0,
    }
  }, [modules, floors])

  const sortedAlerts = useMemo(
    () => [...alerts].sort((a, b) => (ALERT_RANK[a.level] ?? 9) - (ALERT_RANK[b.level] ?? 9)).slice(0, 8),
    [alerts],
  )

  // 全螢幕：按鈕或 F 鍵切換，Esc 由瀏覽器處理（2026-11-25）
  const rootRef = useRef<HTMLDivElement>(null)
  const [isFull, setIsFull] = useState(false)
  const fullSupported = typeof document !== 'undefined' && !!document.documentElement.requestFullscreen

  const toggleFull = useCallback(() => {
    if (document.fullscreenElement) {
      void document.exitFullscreen()
    } else {
      void rootRef.current?.requestFullscreen?.()
    }
  }, [])

  useEffect(() => {
    const onChange = () => setIsFull(!!document.fullscreenElement)
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'f' || e.key === 'F') toggleFull()
    }
    document.addEventListener('fullscreenchange', onChange)
    window.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('fullscreenchange', onChange)
      window.removeEventListener('keydown', onKey)
      if (document.fullscreenElement) void document.exitFullscreen()
    }
  }, [toggleFull])

  if (allowed === null) {
    return <div className="wr2-root wr2-center"><div className="wr2-spinner" /></div>
  }
  if (allowed === false) {
    return (
      <div className="wr2-root wr2-center">
        <div className="wr2-denied">
          <div className="wr2-denied-title">戰情KPI v2 未開放</div>
          <div className="wr2-denied-sub">此帳號不在戰情 KPI 白名單內，請洽系統管理員。</div>
        </div>
      </div>
    )
  }

  return (
    <div className="wr2-root" ref={rootRef}>
      {/* 標題列 */}
      <header className="wr2-header">
        <div>
          <div className="wr2-title">戰情KPI <span className="wr2-title-v">v2</span></div>
          <div className="wr2-subtitle">唯讀指揮艙｜共用戰情 KPI 既有資料｜本頁不寄信</div>
        </div>
        <div className="wr2-header-right">
          <span className={`wr2-live ${loading ? 'is-loading' : ''}`}>
            <i />{loading ? '同步中' : '即時'}
          </span>
          <span className="wr2-updated">更新 {updatedAt || '—'}</span>
          <input
            type="date"
            className="wr2-date"
            value={date}
            onChange={e => e.target.value && setDate(e.target.value)}
          />
          <button type="button" className="wr2-btn" onClick={toggleFull} disabled={!fullSupported} title="快捷鍵 F">
            {isFull ? "離開全螢幕" : "全螢幕"}
          </button>
          <button type="button" className="wr2-btn" onClick={() => load(date)}>重新整理</button>
        </div>
      </header>

      {error && <div className="wr2-error">{error}</div>}

      {/* KPI 列 */}
      <section className="wr2-kpis">
        <div className="wr2-kpi" style={{ '--lv': '#ff4d6d' } as React.CSSProperties}>
          <div className="wr2-kpi-label">今日異常</div>
          <div className="wr2-kpi-value"><CountNumber value={kpi.abnormal} /></div>
          <div className="wr2-kpi-foot">跨 {modules.length} 個巡檢模組</div>
        </div>
        <div className="wr2-kpi" style={{ '--lv': '#ffb020' } as React.CSSProperties}>
          <div className="wr2-kpi-label">未填</div>
          <div className="wr2-kpi-value"><CountNumber value={kpi.unchecked} /></div>
          <div className="wr2-kpi-foot">截止時限 {overview?.deadline ?? '—'}</div>
        </div>
        <div className="wr2-kpi" style={{ '--lv': '#22e4a0' } as React.CSSProperties}>
          <div className="wr2-kpi-label">平均涵蓋率</div>
          <div className="wr2-kpi-value"><CountNumber value={kpi.coverage} suffix="%" /></div>
          <div className="wr2-kpi-foot">已判定點位比例</div>
        </div>
        <div className="wr2-kpi" style={{ '--lv': '#38bdf8' } as React.CSSProperties}>
          <div className="wr2-kpi-label">未完成報修</div>
          <div className="wr2-kpi-value"><CountNumber value={kpi.repairsOpen} /></div>
          <div className="wr2-kpi-foot">逾 7 日 <b>{kpi.repairsOver7}</b> 件</div>
        </div>
      </section>

      {/* 數據流 */}
      <section className="wr2-panel wr2-flow-panel">
        <div className="wr2-panel-head">
          <span>巡檢結果數據流</span>
          <span className="wr2-panel-hint">流線粗細＝件數；左為模組，右為結果</span>
        </div>
        {modules.length ? <FlowField modules={modules} /> : <div className="wr2-empty">尚無模組資料</div>}
      </section>

      <div className="wr2-grid">
        {/* 模組卡片 */}
        <section className="wr2-panel">
          <div className="wr2-panel-head"><span>模組脈動</span><span className="wr2-panel-hint">近 7 日涵蓋率</span></div>
          <div className="wr2-cards">
            {modules.map((m, i) => <ModuleCard key={m.module} m={m} index={i} />)}
          </div>
        </section>

        <div className="wr2-side">
          {/* 樓層熱度 */}
          <section className="wr2-panel">
            <div className="wr2-panel-head"><span>樓層熱度</span><span className="wr2-panel-hint">紅度＝異常與報修</span></div>
            {floors ? <FloorHeat floors={floors} /> : <div className="wr2-empty">尚無樓層資料</div>}
          </section>

          {/* 告警（只顯示，不寄送） */}
          <section className="wr2-panel">
            <div className="wr2-panel-head">
              <span>告警觀測</span>
              <span className="wr2-panel-hint">共 {alertTotals.total}｜嚴重 {alertTotals.critical}</span>
            </div>
            {sortedAlerts.length ? (
              <ul className="wr2-alerts">
                {sortedAlerts.map((a, i) => (
                  <li key={a.key} style={{ animationDelay: `${i * 60}ms` }}>
                    <span className="wr2-alert-dot" style={{ background: LEVEL_COLOR[a.level === 'critical' ? 'critical' : a.level === 'warning' ? 'warning' : 'none'] }} />
                    <div>
                      <div className="wr2-alert-title">{a.title}</div>
                      <div className="wr2-alert-meta">{a.type_label}｜{a.venue_label}{a.floor ? `｜${a.floor}` : ''}</div>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="wr2-empty">目前沒有告警</div>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
