import { useEffect, useMemo, useState } from 'react'
import { Button, Card, Drawer, Select, Space, Spin, Table, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { DownloadOutlined, LeftOutlined, LinkOutlined } from '@ant-design/icons'
import {
  exportReturnMonthlyExcel, fetchReturnDetail, fetchReturnMatrix,
  type CompanyBlock, type DetailItem, type DetailResult, type MatrixResult, type MonthCell,
} from '@/api/returnDashboard'
import ReturnRecordDrawer from '@/components/ReturnRecordDrawer'

const { Title, Text, Link } = Typography

const RED = '#cf1322'
const MONTH_OPTIONS = Array.from({ length: 12 }, (_, i) => ({ value: i + 1, label: `${i + 1} 月` }))
const FORM_LABEL: Record<string, string> = { purchase: '請購', claim: '請款', seal: '用印' }

const deptShort = (d: string) => (d.endsWith('部') ? d.slice(0, -1) : d)
const pct = (r: number | null) => (r == null ? '—' : `${(r * 100).toFixed(1)}%`)

type MetricKey = 'sent' | 'returned' | 'rate' | 'yearRate'
interface MetricRow { key: MetricKey; label: string }
const METRICS: MetricRow[] = [
  { key: 'sent', label: '送件數' },
  { key: 'returned', label: '退件數' },
  { key: 'rate', label: '退件率' },
  { key: 'yearRate', label: '年度平均退件率' },
]

interface FormGroup { form_name: string; form_type: string; count: number }
interface DrawerState { title: string; company: string; dept: string; kind: 'sent' | 'returned' }

const recordColumns: ColumnsType<DetailItem> = [
  { title: '申請日期', dataIndex: 'apply_date', width: 110, render: (v: string | null) => v ?? '—' },
  { title: '記錄編號', dataIndex: 'ragic_record_id', width: 120 },
  { title: '申請人', dataIndex: 'applicant', width: 100, render: (v: string | null) => v ?? '—' },
  { title: '金額', dataIndex: 'amount', width: 110, align: 'right',
    render: (v: number | null) => (v == null ? '—' : `$${Number(v).toLocaleString()}`) },
  { title: '狀態', dataIndex: 'outcome_label', width: 90 },
  { title: '退件簽核人', dataIndex: 'rejection_approver', width: 110, render: (v: string | null) => v || '—' },
  { title: '退件原因', dataIndex: 'rejection_note', ellipsis: true, render: (v: string | null) => v || '—' },
  { title: '下一位簽核人', dataIndex: 'next_approver', width: 120, render: (v: string | null) => v || '—' },
  { title: 'Ragic', key: 'ragic', width: 90, align: 'center',
    render: (_: unknown, it: DetailItem) => it.ragic_url
      ? <a href={it.ragic_url} target="_blank" rel="noreferrer"><LinkOutlined /> 查看</a> : '—' },
]

interface Props {
  year: number
  formType: string
  companies: string[]
  approver: string
}

export default function MonthlyStatsPage({ year, formType, companies, approver }: Props) {
  const [month, setMonth] = useState<number>(new Date().getMonth() + 1)
  const [data, setData] = useState<MatrixResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState(false)

  const [drawer, setDrawer] = useState<DrawerState | null>(null)
  const [detail, setDetail] = useState<DetailResult | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  // 第二層：選定的表單名稱（null 表示顯示表單列表）
  const [formName, setFormName] = useState<string | null>(null)
  // 第三層：單筆完整明細（與退件明細頁相同）
  const [recordId, setRecordId] = useState<number | null>(null)

  useEffect(() => {
    setLoading(true)
    fetchReturnMatrix(year, formType, companies, approver)
      .then(setData)
      .catch(() => message.error('載入月份統計失敗'))
      .finally(() => setLoading(false))
  }, [year, formType, companies, approver])

  async function openDetail(company: string, dept: string, kind: 'sent' | 'returned') {
    setDrawer({
      title: `${company}／${dept}　${year} 年 ${month} 月　${kind === 'sent' ? '送件' : '退件'}明細`,
      company, dept, kind,
    })
    setFormName(null)
    setDetail(null)
    setDetailLoading(true)
    try {
      setDetail(await fetchReturnDetail({
        year, month, kind, company: [company], dept: [dept],
        form_type: formType, rejection_approver: approver,
      }))
    } catch {
      message.error('載入明細失敗')
    } finally {
      setDetailLoading(false)
    }
  }

  // 第一層：依表單名稱彙總件數
  const formGroups = useMemo<FormGroup[]>(() => {
    const map = new Map<string, FormGroup>()
    detail?.items.forEach(it => {
      const g = map.get(it.form_name) ?? { form_name: it.form_name, form_type: it.form_type, count: 0 }
      g.count += 1
      map.set(it.form_name, g)
    })
    return Array.from(map.values()).sort((a, b) => b.count - a.count)
  }, [detail])

  const formItems = useMemo<DetailItem[]>(
    () => (detail?.items ?? []).filter(it => it.form_name === formName),
    [detail, formName],
  )

  async function exportExcel() {
    setExporting(true)
    try {
      const res = await exportReturnMonthlyExcel(year, month, formType, companies, approver)
      const url = URL.createObjectURL(new Blob([res.data]))
      const a = document.createElement('a')
      a.href = url
      a.download = `退件月份統計_${year}${String(month).padStart(2, '0')}.xlsx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch {
      message.error('匯出失敗（筆數可能超過上限，或沒有權限）')
    } finally {
      setExporting(false)
    }
  }

  const mIdx = month - 1

  const renderCell = (block: CompanyBlock, dept: string, cell: MonthCell | undefined,
                       yearSent: number, yearReturned: number, key: MetricKey) => {
    const sent = cell?.sent ?? 0
    const returned = cell?.returned ?? 0
    switch (key) {
      case 'sent':
        return sent > 0
          ? <Link onClick={() => openDetail(block.company, dept, 'sent')}>{sent}</Link>
          : <span>0</span>
      case 'returned':
        return returned > 0
          ? <Link style={{ color: RED }} onClick={() => openDetail(block.company, dept, 'returned')}>{returned}</Link>
          : <span>0</span>
      case 'rate':
        return <span style={{ color: RED }}>{pct(cell?.rate ?? null)}</span>
      case 'yearRate':
        // 全年加權：全年退件 ÷ 全年送件
        return <span>{yearSent ? pct(yearReturned / yearSent) : '—'}</span>
    }
  }

  const columnsFor = (block: CompanyBlock): ColumnsType<MetricRow> => [
    { title: `${month} 月`, dataIndex: 'label', key: 'label', width: 120 },
    ...block.rows.map(r => ({
      title: deptShort(r.department),
      key: r.department,
      align: 'center' as const,
      render: (_: unknown, metric: MetricRow) =>
        renderCell(block, r.department, r.cells[mIdx], r.year_sent, r.year_returned, metric.key),
    })),
  ]

  const blocks = data?.blocks ?? []

  return (
    <Spin spinning={loading}>
      <Space wrap style={{ marginBottom: 16 }}>
        <Select value={month} onChange={setMonth} options={MONTH_OPTIONS} style={{ width: 110 }} />
        <Button icon={<DownloadOutlined />} loading={exporting} onClick={exportExcel}>匯出 Excel</Button>
      </Space>

      <Title level={3} style={{ color: '#1d4ed8', marginTop: 0 }}>{month}月退件率</Title>

      {!loading && blocks.length === 0 && <Text type="secondary">無資料</Text>}

      {blocks.map(block => (
        <Card key={block.company} size="small" title={block.company} style={{ marginBottom: 16 }}>
          {block.rows.length === 0
            ? <Text type="secondary">無資料</Text>
            : <Table<MetricRow>
                rowKey="key"
                dataSource={METRICS}
                columns={columnsFor(block)}
                pagination={false}
                size="middle"
                tableLayout="fixed"
              />}
        </Card>
      ))}

      <Drawer
        title={drawer?.title}
        open={!!drawer}
        onClose={() => setDrawer(null)}
        width={1200}
        destroyOnClose
      >
        <Spin spinning={detailLoading}>
          {formName === null ? (
            <Table<FormGroup>
              rowKey="form_name"
              dataSource={formGroups}
              pagination={false}
              size="small"
              onRow={g => ({ onClick: () => setFormName(g.form_name), style: { cursor: 'pointer' } })}
              columns={[
                { title: '表單類型', dataIndex: 'form_type', width: 110,
                  render: (v: string) => FORM_LABEL[v] ?? v },
                { title: '表單名稱', dataIndex: 'form_name' },
                { title: '件數', dataIndex: 'count', width: 110, align: 'right' },
              ]}
              footer={() => (
                <Text type="secondary">
                  共 {detail?.total ?? 0} 筆{detail?.truncated ? '（僅載入前 2000 筆，請縮小篩選條件）' : ''}，點選表單可查看各表單明細
                </Text>
              )}
            />
          ) : (
            <>
              <Space style={{ marginBottom: 12 }} wrap>
                <Button type="link" icon={<LeftOutlined />} onClick={() => setFormName(null)}>返回表單列表</Button>
                <Tag color="blue">{FORM_LABEL[formItems[0]?.form_type ?? ''] ?? '表單'}</Tag>
                <Text strong>{formName}</Text>
                <Text type="secondary">共 {formItems.length} 筆</Text>
              </Space>
              <Table<DetailItem>
                rowKey="id"
                dataSource={formItems}
                columns={recordColumns}
                pagination={{ pageSize: 50, showSizeChanger: false }}
                size="small"
                onRow={it => ({ onClick: () => setRecordId(it.id), style: { cursor: 'pointer' } })}
              />
            </>
          )}
        </Spin>
      </Drawer>

      <ReturnRecordDrawer recordId={recordId} onClose={() => setRecordId(null)} />
    </Spin>
  )
}
