/**
 * 商場週期巡檢／全棟週期巡檢（共用頁面，以 site 區分）
 *   /mall-periodic-inspection/dashboard           site = mall
 *   /full-building-periodic-inspection/dashboard  site = full
 *
 * TAB：Dashboard → 週期巡檢表 → 樓層巡檢圖 → 各母項（樓層＋項目(主)，由後端提供）
 * 統計依「當月應檢項目」（2026-12-24 Samuel 裁示），不用每日缺漏天數。
 * URL query：?tab=summary|items|floor-map|{樓層}|{項目(主)}&month=YYYY-MM
 */
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Alert, Breadcrumb, Button, Card, Col, DatePicker, Drawer, Progress, Row, Space, Statistic, Tabs, Tag, Typography,
} from 'antd'
import {
  CalendarOutlined, CheckCircleOutlined, ClockCircleOutlined, EnvironmentOutlined, FileTextOutlined,
  HomeOutlined, LinkOutlined, ReloadOutlined, ScheduleOutlined, WarningOutlined,
} from '@ant-design/icons'
import dayjs from 'dayjs'
import {
  fetchPeriodicInspDashboard, fetchPeriodicInspItems,
  type PeriodicInspDashboard, type PeriodicInspItem, type PeriodicInspSite,
} from '@/api/periodicInspection'
import FloorMapWorkspace from '@/components/FloorPlanMap/FloorMapWorkspace'
import MonthlyCalendarGrid, { DEFAULT_LEGEND } from '@/components/MonthlyCalendarGrid'
import { NAV_GROUP } from '@/constants/navLabels'
import ItemDrawer from './ItemDrawer'
import ItemTableTab, { InspItemTable } from './ItemTable'
import { SITE_CONFIG } from './constants'

const { Title, Text } = Typography

const LEGEND = DEFAULT_LEGEND.map((l) => {
  if (l.dot === '⚠') return { ...l, label: '有異常' }
  if (l.dot === '●') return { ...l, label: '未完成（顯示完成率）' }
  if (l.dot === '—') return { ...l, label: '無排定' }
  return l
})

function SummaryTab({ site, month, data, loading, error, onMonthChange, onReload, onOpenGroup }: {
  site: PeriodicInspSite; month: string; data: PeriodicInspDashboard | null; loading: boolean; error: string | null
  onMonthChange: (m: string) => void; onReload: () => void; onOpenGroup: (key: string) => void
}) {
  const [cell,      setCell]      = useState<{ title: string; ids: string[] } | null>(null)
  const [cellItems, setCellItems] = useState<PeriodicInspItem[]>([])
  const [cellBusy,  setCellBusy]  = useState(false)
  const [cellError, setCellError] = useState(false)
  const [itemId,    setItemId]    = useState<string | null>(null)

  useEffect(() => {
    setCellItems([])
    setCellError(false)
    if (!cell) return
    let alive = true
    setCellBusy(true)
    fetchPeriodicInspItems(site, month)
      .then((d) => { if (alive) setCellItems(d.filter((i) => cell.ids.includes(i.ragic_id))) })
      .catch(() => { if (alive) setCellError(true) })
      .finally(() => { if (alive) setCellBusy(false) })
    return () => { alive = false }
  }, [cell, site, month])

  const kpi        = data?.kpi
  const monthLabel = dayjs(month, 'YYYY-MM').format('YYYY年M月')
  const [year, mon] = month.split('-').map(Number)
  // 本月沒有排程時，指向最近一個有排程的月份
  const nearest = data?.months.length
    ? [...data.months].sort((a, b) => Math.abs(dayjs(a).diff(month, 'month')) - Math.abs(dayjs(b).diff(month, 'month')))[0]
    : null

  const cards = [
    { title: '當月應檢項目', value: kpi?.due ?? 0,       suffix: `／${kpi?.total_items ?? 0} 項`, color: '#1B3A5C', icon: <ScheduleOutlined /> },
    { title: '已檢項目',     value: kpi?.completed ?? 0, suffix: `項（${kpi?.completion_rate ?? 0}%）`, color: '#52C41A', icon: <CheckCircleOutlined /> },
    { title: '逾期項目',     value: kpi?.overdue ?? 0,   suffix: '項', color: kpi?.overdue ? '#FF4D4F' : '#52C41A', icon: <ClockCircleOutlined /> },
    { title: '異常項目',     value: kpi?.abnormal ?? 0,  suffix: '項', color: kpi?.abnormal ? '#FF4D4F' : '#52C41A', icon: <WarningOutlined /> },
  ]

  return (
    <div>
      <Space style={{ marginBottom: 16 }} wrap>
        <Text strong>排程月份：</Text>
        <DatePicker picker="month" value={dayjs(month, 'YYYY-MM')} format="YYYY/MM" allowClear={false}
                    onChange={(d) => { if (d) onMonthChange(d.format('YYYY-MM')) }} />
        <Button icon={<ReloadOutlined />} onClick={onReload} loading={loading}>重新整理</Button>
        {data && <a href={data.ragic_url} target="_blank" rel="noreferrer"><LinkOutlined /> Ragic 主管排定表</a>}
      </Space>

      {error && <Alert type="error" message={error} style={{ marginBottom: 16 }} />}
      {data && kpi?.total_items === 0 && (
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
               message={nearest ? `${monthLabel}沒有排程` : '尚無排程資料，請先執行資料同步'}
               action={nearest && <Button size="small" onClick={() => onMonthChange(nearest)}>查看 {nearest.replace('-', '/')}</Button>} />
      )}

      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        {cards.map((c) => (
          <Col xs={12} md={6} key={c.title}>
            <Card size="small" loading={loading} style={{ height: '100%' }}>
              <Statistic title={c.title} value={c.value}
                         suffix={<span style={{ fontSize: 13 }}>{c.suffix}</span>}
                         prefix={<span style={{ color: c.color }}>{c.icon}</span>}
                         valueStyle={{ color: c.color, fontSize: 26 }} />
            </Card>
          </Col>
        ))}
      </Row>

      <Row gutter={[16, 16]}>
        {(data?.groups ?? []).map((g) => (
          <Col xs={24} sm={12} lg={8} key={g.key}>
            <Card size="small" hoverable loading={loading} onClick={() => onOpenGroup(g.key)}
                  title={<span style={{ color: '#1B3A5C' }}>{g.label}</span>}
                  extra={g.frequencies.map((f) => <Tag key={f} style={{ marginRight: 0 }}>{f}</Tag>)}>
              {g.due === 0 ? <Text type="secondary">本月無應檢項目（排程內 {g.total_items} 項）</Text> : (
                <>
                  <Progress percent={g.completion_rate} size="small" />
                  <Space size={16} wrap>
                    <Text>應檢 {g.due}</Text>
                    <Text>已檢 {g.completed}</Text>
                    <Text type={g.overdue ? 'danger' : 'secondary'}>逾期 {g.overdue}</Text>
                    <Text type={g.abnormal ? 'danger' : 'secondary'}>異常 {g.abnormal}</Text>
                  </Space>
                  <div style={{ marginTop: 8, color: '#64748b', fontSize: 12 }}>最近巡檢：{g.latest_date || '尚無記錄'}</div>
                </>
              )}
            </Card>
          </Col>
        ))}
      </Row>

      <Card size="small" style={{ marginTop: 16 }} loading={loading}
            title={<Space><CalendarOutlined /><Text strong>{SITE_CONFIG[site].title}狀況</Text><Text type="secondary" style={{ fontSize: 12 }}>（{monthLabel}）</Text></Space>}>
        {data && (
          <MonthlyCalendarGrid
            year={year} month={mon} maxDay={data.calendar.max_day} rows={data.calendar.rows}
            rowHeaderLabel="巡檢母項" wrapRowLabel legend={LEGEND}
            onCellClick={(day, key) => {
              const row = data.calendar.rows.find((r) => r.key === key)
              if (row) setCell({ title: `${row.label}　${month.replace('-', '/')}/${String(day).padStart(2, '0')}`, ids: row.daily[String(day)].item_ids })
            }}
          />
        )}
        <Text type="secondary" style={{ fontSize: 11, display: 'block', marginTop: 4 }}>
          應檢項目顯示在排定日期與實際巡檢日期；點格子查看當日項目
        </Text>
      </Card>

      <Drawer open={!!cell} onClose={() => setCell(null)} width={960} title={cell?.title}>
        {cellError
          ? <Alert type="error" message="取得當日項目失敗，請稍後再試" />
          : <InspItemTable items={cellItems} loading={cellBusy} onOpen={setItemId} />}
      </Drawer>
      <ItemDrawer site={site} itemId={itemId} onClose={() => setItemId(null)} />
    </div>
  )
}

export default function PeriodicInspectionPage({ site }: { site: PeriodicInspSite }) {
  const [params, setParams] = useSearchParams()
  const tab      = params.get('tab') || 'summary'
  const rawMonth = params.get('month') ?? ''
  const month    = /^\d{4}-(0[1-9]|1[0-2])$/.test(rawMonth) ? rawMonth : dayjs().format('YYYY-MM')
  const [data,    setData]    = useState<PeriodicInspDashboard | null>(null)
  const [loading, setLoading] = useState(false)
  const [error,   setError]   = useState<string | null>(null)
  const [reload,  setReload]  = useState(0)

  const setParam = (key: string, value: string) => setParams((prev) => {
    const next = new URLSearchParams(prev)
    next.set(key, value)
    return next
  }, { replace: true })

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(null)
    fetchPeriodicInspDashboard(site, month)
      .then((d) => { if (alive) setData(d) })
      .catch(() => { if (alive) { setData(null); setError('取得統計資料失敗，請稍後再試') } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [site, month, reload])

  const cfg   = SITE_CONFIG[site]
  const table = (groupKey?: string) => (
    <ItemTableTab site={site} month={month} groupKey={groupKey} onMonthChange={(m) => setParam('month', m)} />
  )

  return (
    <div style={{ padding: '0 4px' }}>
      <Breadcrumb style={{ marginBottom: 12 }} items={[{ title: <HomeOutlined /> }, { title: NAV_GROUP.mall }, { title: cfg.title }]} />
      <Title level={4} style={{ margin: '0 0 16px', color: '#1B3A5C' }}><ScheduleOutlined /> {cfg.title}</Title>
      <Tabs
        type="card"
        activeKey={tab}
        onChange={(k) => setParam('tab', k)}
        destroyInactiveTabPane
        items={[
          {
            key: 'summary', label: 'Dashboard',
            children: <SummaryTab site={site} month={month} data={data} loading={loading} error={error}
                                  onMonthChange={(m) => setParam('month', m)} onReload={() => setReload((n) => n + 1)}
                                  onOpenGroup={(k) => setParam('tab', k)} />,
          },
          { key: 'items',     label: <span><FileTextOutlined /> 週期巡檢表</span>, children: table() },
          { key: 'floor-map', label: <span><EnvironmentOutlined /> 樓層巡檢圖</span>, children: <FloorMapWorkspace module={cfg.floorMapModule} /> },
          ...(data?.groups ?? []).map((g) => ({ key: g.key, label: g.label, children: table(g.key) })),
        ]}
      />
    </div>
  )
}
