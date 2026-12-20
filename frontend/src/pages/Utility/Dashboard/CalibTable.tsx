/**
 * 度數校正表（唯讀）：版面依 Excel 202610抄錶ACB123，欄位在上，列為 使用度數／使用度數比／度數差／度數校正。
 * 標示：資料（原值，灰底）、計算（比例與差異，藍字）、結果（校正後，綠底粗體）；每列前有文字標籤。
 * 數字全部來自後端 /utility/calib-table（計算節點），本畫面不提供輸入或修改。
 */
import { useEffect, useState } from 'react'
import { Alert, Card, Empty, Spin, Table, Tag, Typography } from 'antd'
import { errMsg, fetchCalibTable, type CalibCol, type CalibRow, type CalibSection, type CalibTableResp } from '@/api/utility'
import { fmt } from '../common'

const { Text } = Typography

type RowType = '資料' | '計算' | '結果'

const TYPE_META: Record<RowType, { color: string; bg?: string; fg?: string; weight?: number }> = {
  資料: { color: 'default', bg: '#fafafa', fg: '#595959' },
  計算: { color: 'blue', fg: '#1677ff' },
  結果: { color: 'green', bg: '#f6ffed', fg: '#389e0d', weight: 700 },
}

// 依列名判斷類型：原值／使用度數 = 資料；比例、差異 = 計算；校正後／度數校正 = 結果
const rowType = (label: string): RowType => {
  if (label === '原值' || label === '使用度數') return '資料'
  if (label.includes('差異') || label.includes('比') || label === '度數差') return '計算'
  return '結果'
}

const cell = (kind: CalibRow['kind'], v: number | null | undefined) => {
  if (v === null || v === undefined) return '—'
  if (kind === 'pct') return `${(v * 100).toFixed(2)}%`
  return fmt(v, 1)
}

function SectionTable({ sec }: { sec: CalibSection }) {
  const columns = [
    {
      title: '列',
      dataIndex: 'label',
      width: 150,
      render: (label: string) => {
        const t = rowType(label)
        return (
          <span>
            <Tag color={TYPE_META[t].color} style={{ marginRight: 6 }}>{t}</Tag>
            {label}
          </span>
        )
      },
    },
    ...sec.columns.map((c: CalibCol) => ({
      title: c.label,
      key: c.key,
      align: 'right' as const,
      onCell: (r: CalibRow) => {
        const m = TYPE_META[rowType(r.label)]
        return { style: { background: m.bg, color: m.fg, fontWeight: m.weight, fontSize: 12, padding: '4px 6px' } }
      },
      render: (_: unknown, r: CalibRow) => cell(r.kind, r.values[c.key]),
    })),
  ]
  return (
    <div style={{ marginBottom: 12 }}>
      <Text strong>{sec.title}</Text>
      {sec.note && <Text type="secondary" style={{ marginLeft: 8, fontSize: 12 }}>{sec.note}</Text>}
      <Table<CalibRow>
        size="small"
        pagination={false}
        rowKey={r => r.label}
        dataSource={sec.rows}
        columns={columns}
        tableLayout="fixed"
        style={{ width: '100%', marginTop: 6 }}
      />
    </div>
  )
}

export default function CalibTable({ period }: { period: string }) {
  const [data, setData] = useState<CalibTableResp | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    if (!period) return
    setLoading(true)
    setErr(null)
    fetchCalibTable(period)
      .then(setData)
      .catch(e => setErr(errMsg(e, '讀取失敗')))
      .finally(() => setLoading(false))
  }, [period])

  return (
    <Spin spinning={loading}>
      {err && <Alert type="error" message={err} style={{ marginBottom: 12 }} />}
      {data?.screens.map(s => (
        <Card key={s.title} size="small" title={s.title} style={{ marginBottom: 12 }}>
          {s.sections.map((sec, i) => <SectionTable key={`${s.title}-${i}`} sec={sec} />)}
        </Card>
      ))}
      {!data && !loading && <Empty />}
    </Spin>
  )
}
