/**
 * 週期巡檢 — 子項清單。「週期巡檢表」依母項分組可展開；母項 TAB 直接列子項。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Col, DatePicker, Row, Select, Space, Switch, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ReloadOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import {
  fetchPeriodicInspItems, type PeriodicInspItem, type PeriodicInspSite,
} from '@/api/periodicInspection'
import ItemDrawer from './ItemDrawer'
import { RESULT_COLOR, STATUS_COLOR } from './constants'

const { Text } = Typography

type TreeRow = Partial<PeriodicInspItem> & { rowKey: string; children?: TreeRow[] }

const COLUMN_COUNT = 9

const toRow = (i: PeriodicInspItem): TreeRow => ({ ...i, rowKey: i.ragic_id })

export function InspItemTable({ items, loading, grouped, onOpen }: {
  items: PeriodicInspItem[]; loading?: boolean; grouped?: boolean; onOpen: (id: string) => void
}) {
  const [expanded, setExpanded] = useState<React.Key[]>([])

  const rows = useMemo<TreeRow[]>(() => {
    if (!grouped) return items.map(toRow)
    const map = new Map<string, TreeRow>()
    items.forEach((i) => {
      const key = `group:${i.group_key}`
      if (!map.has(key)) map.set(key, { rowKey: key, group_label: i.group_label, children: [] })
      map.get(key)!.children!.push(toRow(i))
    })
    return [...map.values()]
  }, [items, grouped])

  useEffect(() => { setExpanded(rows.filter((r) => r.children).map((r) => r.rowKey)) }, [rows])

  const baseColumns: ColumnsType<TreeRow> = [
    {
      title: '項目(主)／項目(子)', key: 'name', width: 280,
      render: (_, r) => {
        if (!r.children) return r.child_item
        const due  = r.children.filter((c) => c.status !== 'not_due')
        const done = due.filter((c) => c.status === 'completed').length
        return <Text strong>{r.group_label}<Text type="secondary" style={{ marginLeft: 8, fontWeight: 400 }}>已檢 {done}／應檢 {due.length}</Text></Text>
      },
      onCell: (r) => ({ colSpan: r.children ? COLUMN_COUNT : 1 }),
    },
    { title: '頻率', dataIndex: 'frequency', width: 60 },
    { title: '執行月份', dataIndex: 'exec_months', width: 110, render: (v?: number[]) => (v?.length ? `${v.join('、')} 月` : '—') },
    { title: '排定日期', dataIndex: 'scheduled_date', width: 105, render: (v?: string) => v || '—' },
    { title: '排定人員', dataIndex: 'scheduler_name', width: 100, render: (v?: string) => v || '—' },
    { title: '巡檢人員', dataIndex: 'inspector_name', width: 100, render: (v?: string) => v || '—' },
    { title: '狀態', dataIndex: 'status', width: 85, render: (_, r) => r.status && <Tag color={STATUS_COLOR[r.status]}>{r.status_label}</Tag> },
    {
      title: '運轉狀況(結果)', key: 'result', width: 160,
      render: (_, r) => {
        const readings = [r.temperature && `度數 ${r.temperature}`, r.humidity && `濕數 ${r.humidity}`].filter(Boolean).join('、')
        if (!r.result_raw && !readings) return '—'
        return <Space size={4} wrap>{r.result_raw && <Tag color={RESULT_COLOR[r.result_status ?? '']}>{r.result_raw}</Tag>}{readings && <Text type="secondary">{readings}</Text>}</Space>
      },
    },
    { title: '工時', dataIndex: 'actual_minutes', width: 80, render: (v?: number) => (v ? `${v} 分鐘` : '—') },
  ]
  // 母項列的第一欄橫跨整列，其餘欄位不顯示
  const columns = baseColumns.map((c, i) => (i === 0 ? c : { ...c, onCell: (r: TreeRow) => ({ colSpan: r.children ? 0 : 1 }) }))

  return (
    <Table<TreeRow>
      dataSource={rows}
      rowKey="rowKey"
      columns={columns}
      loading={loading}
      size="middle"
      scroll={{ x: 1080 }}
      pagination={false}
      expandable={grouped ? { expandedRowKeys: expanded, onExpandedRowsChange: (k) => setExpanded([...k]) } : undefined}
      onRow={(r) => (r.children ? {} : { onClick: () => onOpen(r.rowKey), style: { cursor: 'pointer' } })}
      locale={{ emptyText: '此條件下沒有巡檢項目' }}
    />
  )
}

export default function ItemTableTab({ site, month, onMonthChange, groupKey }: {
  site: PeriodicInspSite; month: string; onMonthChange: (m: string) => void; groupKey?: string
}) {
  const [items,   setItems]   = useState<PeriodicInspItem[]>([])
  const [loading, setLoading] = useState(false)
  const [error,   setError]   = useState<string | null>(null)
  const [freq,    setFreq]    = useState<string | undefined>()
  const [dueOnly, setDueOnly] = useState(true)
  const [reload,  setReload]  = useState(0)
  const [itemId,  setItemId]  = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(null)
    fetchPeriodicInspItems(site, month)
      .then((d) => { if (alive) setItems(d) })
      .catch(() => { if (alive) { setItems([]); setError('取得巡檢項目失敗，請稍後再試') } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [site, month, reload])

  const inGroup = useMemo(() => items.filter((i) => !groupKey || i.group_key === groupKey), [items, groupKey])
  const freqs   = [...new Set(inGroup.map((i) => i.frequency).filter(Boolean))]
  const shown   = useMemo(
    () => inGroup.filter((i) => (!dueOnly || i.status !== 'not_due') && (!freq || i.frequency === freq)),
    [inGroup, dueOnly, freq],
  )

  return (
    <div>
      {error && <Alert type="error" message={error} style={{ marginBottom: 16 }} />}
      <Row gutter={[8, 8]} style={{ marginBottom: 16 }} align="middle">
        <Col>
          <DatePicker picker="month" value={dayjs(month, 'YYYY-MM')} format="YYYY/MM" allowClear={false}
                      onChange={(d) => { if (d) onMonthChange(d.format('YYYY-MM')) }} />
        </Col>
        <Col>
          <Select allowClear placeholder="全部頻率" style={{ width: 120 }} value={freq} onChange={setFreq}
                  options={freqs.map((f) => ({ value: f, label: f }))} />
        </Col>
        <Col><Space><Switch checked={dueOnly} onChange={setDueOnly} /><Text>只看當月應檢</Text></Space></Col>
        <Col><Button icon={<ReloadOutlined />} onClick={() => setReload((n) => n + 1)} loading={loading}>重新整理</Button></Col>
        <Col flex="auto" style={{ textAlign: 'right' }}>
          <Text type="secondary" style={{ fontSize: 12 }}>顯示 {shown.length}／{inGroup.length} 項，點擊子項查看明細</Text>
        </Col>
      </Row>
      <InspItemTable items={shown} loading={loading} grouped={!groupKey} onOpen={setItemId} />
      <ItemDrawer site={site} itemId={itemId} onClose={() => setItemId(null)} />
    </div>
  )
}
