/**
 * 電表請款（月結與請款 → 電表請款 TAB，2026-12-20）
 * 依 2026年電表 的列結構，整年 12 個月；資料來源 GET /utility/claim-meter。
 * 4～10 月用夏季單價（整月切換）；沒有讀數的月份用量補 0；讀數本身的異常（負值、疑似多打）不改，只標示。
 */
import { useEffect, useState } from 'react'
import { Alert, Button, Card, Spin, Table, Tag, Typography, message } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import { errMsg, fetchClaimMeter, fetchClaimMeterExport } from '@/api/utility'

const { Text } = Typography

type Cell = {
  active: boolean
  price?: number | null
  units?: number | null
  fee?: number | null
}

type Row = {
  excel_row: number
  label: string
  season: string
  billing_group: string | null
  status: string
  note: string
  months: Cell[]
}

type Resp = {
  year: number
  rows: Row[]
  totals: Record<string, { fee: number; units: number }>
}

const num = (x: number | null | undefined, digits = 0) =>
  x === null || x === undefined ? '—' : x.toLocaleString('zh-TW', { maximumFractionDigits: digits, minimumFractionDigits: digits })

const negative = (x: number | null | undefined) => typeof x === 'number' && x < 0

export default function ClaimMeterTab({ year = 2026 }: { year?: number }) {
  const [data, setData] = useState<Resp | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setLoading(true)
    setError(null)
    fetchClaimMeter(year)
      .then(setData)
      .catch(e => setError(errMsg(e, '讀取電表請款失敗')))
      .finally(() => setLoading(false))
  }, [year])

  if (loading && !data) return <Spin />
  if (error) return <Alert type="error" showIcon message={error} />
  if (!data) return null

  const months = Array.from({ length: 12 }, (_, i) => i + 1)

  const columns: any[] = [
    { title: '列', dataIndex: 'excel_row', width: 60, fixed: 'left' },
    {
      title: '店名', key: 'label', width: 210, fixed: 'left',
      render: (_: unknown, r: Row) => (
        <span>
          {r.label} <Tag style={{ marginInlineEnd: 0 }}>{r.season}</Tag>
        </span>
      ),
    },
    {
      title: '狀態', key: 'status', width: 90, fixed: 'left',
      render: (_: unknown, r: Row) => (r.status === 'matched' ? <Tag color="green">對上</Tag> : <Tag color="orange">待確認</Tag>),
    },
    ...months.map(m => ({
      title: `${m} 月`,
      key: `m${m}`,
      children: [
        {
          title: '用量(度)', key: `u${m}`, width: 110, align: 'right',
          render: (_: unknown, r: Row) => {
            const c = r.months[m - 1]
            if (!c?.active) return <Text type="secondary">—</Text>
            return <span style={negative(c.units) ? { color: '#cf1322' } : undefined}>{num(c.units, 1)}</span>
          },
        },
        {
          title: '收費(元)', key: `f${m}`, width: 110, align: 'right',
          render: (_: unknown, r: Row) => {
            const c = r.months[m - 1]
            if (!c?.active) return <Text type="secondary">—</Text>
            return <span style={negative(c.fee) ? { color: '#cf1322' } : undefined}>{num(c.fee)}</span>
          },
        },
      ],
    })),
  ]

  const totalFee = months.reduce((s, m) => s + (data.totals[`${year}-${String(m).padStart(2, '0')}`]?.fee ?? 0), 0)

  return (
    <Card size="small" title={`電表請款 ${year} 年（12 個月）`} extra={<Button icon={<DownloadOutlined />} onClick={async () => {
      try {
        const blob = await fetchClaimMeterExport(year)
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = `電表請款_${year}.xlsx`
        a.click()
        URL.revokeObjectURL(url)
      } catch (e) { message.error(errMsg(e, '匯出失敗')) }
    }}>匯出 Excel</Button>}>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="資料來源：電錶讀數與電錶主檔。4～10 月用夏季單價；沒有讀數的月份用量補 0；紅字為負值，表示讀數異常，請先確認。"
      />
      <Table
        size="small"
        rowKey="excel_row"
        dataSource={data.rows}
        columns={columns}
        pagination={false}
        scroll={{ x: 'max-content', y: 560 }}
        loading={loading}
        summary={() => (
          <Table.Summary.Row>
            <Table.Summary.Cell index={0} colSpan={3}>
              <Text strong>合計</Text>
            </Table.Summary.Cell>
            {months.map(m => {
              const t = data.totals[`${year}-${String(m).padStart(2, '0')}`]
              return [
                <Table.Summary.Cell key={`tu${m}`} index={3 + (m - 1) * 2 + 1} align="right">{num(t?.units, 1)}</Table.Summary.Cell>,
                <Table.Summary.Cell key={`tf${m}`} index={3 + (m - 1) * 2 + 2} align="right">{num(t?.fee)}</Table.Summary.Cell>,
              ]
            })}
          </Table.Summary.Row>
        )}
      />
      <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>全年收費合計：{num(totalFee)} 元</Text>
    </Card>
  )
}
