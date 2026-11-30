/** 計算節點表：數值、公式、現行 Excel 儲存格；點一列開「計算追溯」。 */
import { Table, Typography } from 'antd'
import type { CalcNode } from '@/api/utility'
import { ExcelRefTag, fmtAuto } from './common'

const { Text } = Typography

export default function NodeTable({ nodes, onTrace, showKey }: { nodes: CalcNode[]; onTrace: (k: string) => void; showKey?: boolean }) {
  return (
    <Table<CalcNode> size="small" rowKey="key" pagination={false} dataSource={nodes}
      onRow={r => ({ onClick: () => r.value !== undefined && onTrace(r.key), style: { cursor: 'pointer' } })}
      columns={[
        { title: '項目', dataIndex: 'label', render: (t, r) => <div>{t}{showKey && <div><Text type="secondary" style={{ fontSize: 11 }}>{r.key}</Text></div>}</div> },
        { title: '數值', dataIndex: 'value', width: 150, align: 'right', render: (v, r) => <Text strong>{fmtAuto(v)}{r.unit ? ` ${r.unit}` : ''}</Text> },
        { title: '公式', dataIndex: 'formula', render: t => <Text type="secondary" style={{ fontSize: 12 }}>{t || '—'}</Text> },
        { title: 'Excel', dataIndex: 'excel_link', width: 70, align: 'center', render: (l, r) => l ? <span onClick={e => e.stopPropagation()}><ExcelRefTag link={l} /></span> : <Text type="secondary" style={{ fontSize: 12 }}>{r.excel || '—'}</Text> },
      ]} />
  )
}
