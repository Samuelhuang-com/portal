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
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Button, Card, ConfigProvider, DatePicker, Empty, Input, Segmented, Select, Space, Spin, Table, Tag, Tooltip, Typography, message } from 'antd'
import {
  DownloadOutlined, FullscreenExitOutlined, FullscreenOutlined, ReloadOutlined,
  SafetyCertificateOutlined, SettingOutlined, SolutionOutlined, ThunderboltOutlined, ToolOutlined,
} from '@ant-design/icons'
import dayjs, { type Dayjs } from 'dayjs'

import JournalRowDrawer from '@/components/WorkJournal/JournalRowDrawer'
import { CATEGORY_COLOR, fetchWorkJournalDaily, type JournalRow, type WorkJournalDaily } from '@/api/workJournal'

import {
  downloadWarRoomWorkTable, fetchWarRoomWorkTable,
  type WtCell, type WtPerson, type WtRow, type WtStatus, type WtWorkTable,
} from '@/api/warRoom'

const { Text } = Typography

const STATUS_STYLE: Record<WtStatus, { bg: string; border: string; label: string }> = {
  done:    { bg: '#d1fae5', border: '#10b981', label: '已完成' },
  open:    { bg: '#fef3c7', border: '#f59e0b', label: '未完成' },
  overdue: { bg: '#fee2e2', border: '#ef4444', label: '逾期' },
}
const VENUE_TAG: Record<string, string> = { 飯: 'blue', 商: 'orange' }
const DAY_W_ROSTER = 46
const DAY_W_ITEM = 96

type VenueFilter = '全部' | '飯店' | '商場'

/** 工作日誌五大類圖示（「模組」欄前，顏色同工作日誌 CATEGORY_COLOR） */
const CATEGORY_ICON: Record<string, React.ReactNode> = {
  現場報修: <ToolOutlined />,
  上級交辦: <SolutionOutlined />,
  緊急事件: <ThunderboltOutlined />,
  例行維護: <SettingOutlined />,
  每日巡檢: <SafetyCertificateOutlined />,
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
      </div>
    </Tooltip>
  )
}

export default function WorkTableTab({ getContainer: parentContainer }: { getContainer?: () => HTMLElement } = {}) {
  const [month, setMonth] = useState<Dayjs>(dayjs())
  const [data, setData] = useState<WtWorkTable | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [venue, setVenue] = useState<VenueFilter>('全部')
  const [groups, setGroups] = useState<string[]>([])
  const [keyword, setKeyword] = useState('')
  const [pick, setPick] = useState<CellPick | null>(null)
  const [cellLoading, setCellLoading] = useState(false)
  const dailyCache = useRef<Map<string, WorkJournalDaily>>(new Map())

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

  // 月份換了，當日工作日誌快取作廢
  useEffect(() => { dailyCache.current.clear() }, [month])

  const openCell = async (r: WtRow, day: number) => {
    const cell = r.cells[String(day)]
    if (!cell) return
    const key = `${month.format('YYYY-MM')}-${day}`
    setCellLoading(true)
    try {
      let daily = dailyCache.current.get(key)
      if (!daily) {
        daily = await fetchWorkJournalDaily(month.year(), month.month() + 1, day)
        dailyCache.current.set(key, daily)
      }
      const ids = new Set(cell.ids ?? [])
      const seen = new Set<string>()
      const found: JournalRow[] = []
      daily.persons.forEach(p => p.rows.forEach(x => {
        if (x.source !== r.source || !ids.has(x.ragic_id) || seen.has(x.ragic_id)) return
        seen.add(x.ragic_id)
        found.push(x)
      }))
      if (!found.length) {
        message.info('當日工作日誌找不到這筆明細')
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
    fetchWarRoomWorkTable(month.format('YYYY-MM'), refresh)
      .then(setData)
      .catch(e => setError(e?.response?.data?.detail || '載入失敗'))
      .finally(() => setLoading(false))
  }, [month])

  useEffect(() => { load(false) }, [load])

  const onExport = async () => {
    setExporting(true)
    try {
      await downloadWarRoomWorkTable(month.format('YYYY-MM'))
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
    if (venue !== '全部' && r.venue !== venue) return false
    if (groups.length && !groups.includes(r.group)) return false
    if (kw) {
      const names = Object.values(r.cells).flatMap(c => [...c.planned, ...c.executors]).concat(r.planned_only ?? [])
      const text = `${r.parent_name} ${r.child_no} ${r.child_name}`
      if (!names.some(n => n.includes(kw)) && !text.includes(kw)) return false
    }
    return true
  }), [data, venue, groups, kw])

  const days = data?.days ?? []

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
    { title: '出勤天數', dataIndex: 'work_days', key: 'wd', fixed: 'right' as const, width: 70, align: 'right' as const,
      render: (v: number) => `${v} 天` },
    { title: '工時(h)', dataIndex: 'work_minutes', key: 'wm', fixed: 'right' as const, width: 70, align: 'right' as const,
      render: (v: number) => (v / 60).toFixed(1) },
    { title: '執行件數', dataIndex: 'exec_total', key: 'ex', fixed: 'right' as const, width: 70, align: 'right' as const },
  ], [days])

  const itemColumns = useMemo(() => [
    { title: '場域', dataIndex: 'venue', key: 'venue', fixed: 'left' as const, width: 52 },
    { title: '模組', dataIndex: 'module', key: 'module', fixed: 'left' as const, width: 130,
      render: (v: string, r: WtRow) => (
        <span style={{ display: 'inline-flex', alignItems: 'center' }}>
          <CategoryIcon category={r.category} />
          <Text style={{ fontSize: 12 }}>{v}</Text>
        </span>
      ) },
    { title: '母項', key: 'parent', fixed: 'left' as const, width: 150,
      render: (_: unknown, r: WtRow) => (
        <Text style={{ fontSize: 12 }} ellipsis={{ tooltip: `${r.parent_no} ${r.parent_name}`.trim() }}>
          {r.parent_no && <Text type="secondary" style={{ fontSize: 12 }}>{r.parent_no} </Text>}{r.parent_name}
        </Text>
      ) },
    { title: '子項', key: 'child', fixed: 'left' as const, width: 220,
      render: (_: unknown, r: WtRow) => {
        const label = <>{r.child_no && <Text type="secondary" style={{ fontSize: 12 }}>{r.child_no} </Text>}{r.child_name}</>
        return (
          <div style={{ fontSize: 12, lineHeight: '16px' }}>
            {r.ragic_url ? <a href={r.ragic_url} target="_blank" rel="noreferrer">{label}</a> : label}
            {r.unscheduled && <Tag color="default" style={{ marginInlineStart: 4, fontSize: 10, paddingInline: 3 }}>未排定日期</Tag>}
            {r.unscheduled && r.planned_only && r.planned_only.length > 0 && (
              <div><Text type="secondary" style={{ fontSize: 11 }}>排：{r.planned_only.join('、')}</Text></div>
            )}
          </div>
        )
      } },
    ...days.map(d => ({
      title: <div style={{ textAlign: 'center', lineHeight: '14px', color: d.is_weekend ? '#dc2626' : undefined }}>{d.day}<br /><span style={{ fontSize: 11 }}>{d.weekday}</span></div>,
      key: `d${d.day}`, width: DAY_W_ITEM,
      onCell: (r: WtRow) => ({
        style: { padding: 2, background: d.is_today ? '#eff6ff' : d.is_weekend ? '#f9fafb' : undefined },
        onClick: () => { if (r.cells[String(d.day)]) openCell(r, d.day) },
      }),
      render: (_: unknown, r: WtRow) => <ItemCell cell={r.cells[String(d.day)]} />,
    })),
    { title: '完成', key: 'done', fixed: 'right' as const, width: 56, align: 'right' as const,
      render: (_: unknown, r: WtRow) => Object.values(r.cells).filter(c => c.status === 'done').length },
    { title: '未完成', key: 'open', fixed: 'right' as const, width: 64, align: 'right' as const,
      render: (_: unknown, r: WtRow) => {
        const cells = Object.values(r.cells)
        const over = cells.filter(c => c.status === 'overdue').length
        const open = cells.filter(c => c.status === 'open').length
        return <>{open}{over > 0 && <Text type="danger">（逾{over}）</Text>}</>
      } },
  ], [days, month])

  const rosterWidth = 150 + days.length * DAY_W_ROSTER + 210
  const itemWidth = 552 + days.length * DAY_W_ITEM + 120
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
              mode="multiple" allowClear placeholder="模組（全部）" style={{ minWidth: 220 }} maxTagCount="responsive"
              value={groups} onChange={setGroups}
              options={(data?.groups ?? [])
                .filter(g => venue === '全部' || g.venue === venue)
                .map(g => ({ value: g.key, label: `${g.venue}｜${g.label}（${g.rows}）` }))}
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
        <Card size="small" title={`班表（飯店＋商場，同一人合併）— ${month.format('YYYY 年 M 月')}`} style={{ marginBottom: 12 }}>
          {roster.length ? (
            <Table<WtPerson>
              size="small" bordered rowKey="name" pagination={false}
              columns={rosterColumns} dataSource={roster}
              scroll={{ x: rosterWidth, y: 420 }}
            />
          ) : <Empty description={data ? '本月沒有班表資料' : ''} />}
        </Card>

        <Card size="small" title={`工作子項 × 日（${rows.length} 列）`}
              extra={<Space wrap size={4}>{(data?.groups ?? []).filter(g => g.rows && (venue === '全部' || g.venue === venue)).map(g => (
                <Tag key={g.key} color={g.overdue ? 'red' : undefined} style={{ cursor: 'pointer', fontSize: 11 }}
                     onClick={() => setGroups(groups.includes(g.key) ? groups.filter(k => k !== g.key) : [...groups, g.key])}>
                  {g.venue.slice(0, 1)}｜{g.label} {g.done}/{g.done + g.open + g.overdue}{g.overdue ? `・逾${g.overdue}` : ''}
                </Tag>
              ))}</Space>}>
          {rows.length ? (
            <Table<WtRow>
              size="small" bordered rowKey="key" pagination={false} virtual loading={cellLoading}
              columns={itemColumns} dataSource={rows}
              scroll={{ x: itemWidth, y: tableY }}
            />
          ) : <Empty description={data ? '沒有符合條件的工作' : ''} />}
        </Card>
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
