/**
 * 計算追溯 Drawer：任何一個數字 → 公式 → 引用的上游數字（遞迴）→ 每一層對應的現行 Excel 儲存格。
 * 用途：讓請款金額可以一路追到抄表讀數，並與 Excel 逐格比對（SPEC REQ-018）。
 */
import { useEffect, useState } from 'react'
import { Alert, Descriptions, Drawer, Spin, Tree, Typography } from 'antd'
import type { DataNode } from 'antd/es/tree'
import { errMsg, fetchTrace, type CalcNode } from '@/api/utility'
import { ExcelRefTag, fmtAuto } from './common'

const { Text } = Typography

export default function TraceDrawer({ period, nodeKey, onClose }: { period: string; nodeKey: string | null; onClose: () => void }) {
  const [data, setData] = useState<CalcNode | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  useEffect(() => {
    if (!nodeKey || !period) return
    setLoading(true); setErr(null)
    fetchTrace(period, nodeKey).then(setData).catch(e => setErr(errMsg(e, '讀取失敗'))).finally(() => setLoading(false))
  }, [period, nodeKey])

  const toTree = (n: CalcNode, path: string): DataNode => ({
    key: path,
    title: (
      <span>
        <Text strong>{n.label}</Text>{' '}
        <Text style={{ color: '#1B3A5C' }}>{fmtAuto(n.value)}{n.unit ? ` ${n.unit}` : ''}</Text>{' '}
        {n.formula && <Text type="secondary" style={{ fontSize: 12 }}>＝{n.formula}</Text>}{' '}
        {n.excel_link && <ExcelRefTag link={n.excel_link} compact />}
      </span>
    ),
    children: (n.children ?? []).map((c, i) => toTree(c, `${path}/${i}`)),
  })

  return (
    <Drawer open={!!nodeKey} onClose={onClose} width={720} title={data ? `計算追溯：${data.label}` : '計算追溯'}>
      {loading && <Spin />}
      {err && <Alert type="error" message={err} />}
      {data && !loading && (
        <>
          <Descriptions size="small" column={1} bordered style={{ marginBottom: 16 }}>
            <Descriptions.Item label="數值"><Text strong>{fmtAuto(data.value)} {data.unit}</Text></Descriptions.Item>
            <Descriptions.Item label="公式">{data.formula || '—'}</Descriptions.Item>
            <Descriptions.Item label="現行 Excel">{data.excel_link ? <ExcelRefTag link={data.excel_link} /> : '—'}</Descriptions.Item>
            <Descriptions.Item label="節點代碼"><Text code>{data.key}</Text></Descriptions.Item>
          </Descriptions>
          <Text type="secondary">上游數字（展開三層；點標籤可看 Excel 儲存格）</Text>
          <Tree showLine defaultExpandAll treeData={(data.children ?? []).map((c, i) => toTree(c, String(i)))} style={{ marginTop: 8 }} />
        </>
      )}
    </Drawer>
  )
}
