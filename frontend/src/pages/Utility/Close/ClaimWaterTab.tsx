/**
 * 水費請款（月結與請款 → 水費請款 TAB，2026-12-20）
 * 依 2026年水費 的櫃位列結構，整年 12 個月；資料來源 GET /utility/claim-water。
 * 用量＝本月期末讀數－上月期末讀數；收費＝ROUND(單價×用量)。Portal 無水錶的列留空；負值與異常以紅字標示。
 */
import { useEffect, useState } from 'react'
import { Alert, Button, Card, Spin, Table, Tag, Typography, message } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import { errMsg, fetchClaimWater, fetchClaimWaterExport } from '@/api/utility'

const { Text } = Typography

type Cell = { active: boolean; reading?: number | null; units?: number | null; price?: number | null; fee?: number | null }
type Row = { excel_row: number; label: string; thai: boolean; status: string; baseline: number | null; months: Cell[] }
type Resp = { year: number; rows: Row[]; totals: Record<string, { units: number | null; fee: number | null }> }

const num = (x: number | null | undefined, digits = 0) =>
  x === null || x === undefined ? '—' : x.toLocaleString('zh-TW', { maximumFractionDigits: digits, minimumFractionDigits: digits })

const negative = (x: number | null | undefined) => typeof x === 'number' && x < 0

export default function ClaimWaterTab({ year = 2026 }: { year?: number }) {
  const [data, setData] = useState<Resp | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setLoading(true)
    setError(null)
    fetchClaimWater(year)
      .then(setData)
      .catch(e => setError(errMsg(e, '讀取水費請款失敗')))
      .finally(() => setLoading(false))
  }, [year])

  if (loading && !data) return <Spin />
  if (error) return <Alert type="error" showIcon message={error} />
  if (!data) return null

  const months = Array.from({ length: 12 }, (_, i) => i + 1)
  const key = (m: number) => `${year}-${String(m).padStart(2, '0')}`

  const columns: any[] = [
    { title: '列', dataIndex: 'excel_row', width: 60, fixed: 'left' },
    {
      title: '櫃位', key: 'label', width: 230, fixed: 'left',
      render: (_: unknown, r: Row) => (
        <span>
          {r.label}{' '}
          {r.status === 'missing' ? <Tag color="default">無水錶</Tag> : null}
        </span>
      ),
    },
    ...months.map(m => ({
      title: `${m} 月`,
      key: `m${m}`,
      children: [
        {
          title: '用量(度)', key: `u${m}`, width: 110, align: 'right',
          render: (_: unknown, r: Row) => {
            const c = r.months[m - 1]
            if (!c?.active || c.units === null || c.units === undefined) return <Text type="secondary">—</Text>
            return <span style={negative(c.units) ? { color: '#cf1322', fontWeight: 600 } : undefined}>{num(c.units, 1)}</span>
          },
        },
        {
          title: '收費(元)', key: `f${m}`, width: 110, align: 'right',
          render: (_: unknown, r: Row) => {
            const c = r.months[m - 1]
            if (!c?.active || c.fee === null || c.fee === undefined) return <Text type="secondary">—</Text>
            return <span style={negative(c.fee) ? { color: '#cf1322', fontWeight: 600 } : undefined}>{num(c.fee)}</span>
          },
        },
      ],
    })),
  ]

  const totalFee = months.reduce((s, m) => s + (data.totals[key(m)]?.fee ?? 0), 0)

  return (
    <Card size="small" title={`水費請款 ${year} 年（12 個月）`} extra={<Button icon={<DownloadOutlined />} onClick={async () => {
      try {
        const blob = await fetchClaimWaterExport(year)
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = `水費請款_${year}.xlsx`
        a.click()
        URL.revokeObjectURL(url)
      } catch (e) { message.error(errMsg(e, '匯出失敗')) }
    }}>匯出 Excel</Button>}>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="資料來源：專櫃水錶期末讀數與水費單價版本。Portal 無水錶的列（1-14B、3-05）留空；紅字為負值，表示讀數異常，請先確認。"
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
            <Table.Summary.Cell index={0} colSpan={2}>
              <Text strong>合計</Text>
            </Table.Summary.Cell>
            {months.map(m => {
              const t = data.totals[key(m)]
              return [
                <Table.Summary.Cell key={`tu${m}`} index={2 + (m - 1) * 2 + 1} align="right">{num(t?.units, 1)}</Table.Summary.Cell>,
                <Table.Summary.Cell key={`tf${m}`} index={2 + (m - 1) * 2 + 2} align="right">{num(t?.fee)}</Table.Summary.Cell>,
              ]
            })}
          </Table.Summary.Row>
        )}
      />
      <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>全年收費合計：{num(totalFee)} 元</Text>
    </Card>
  )
}
