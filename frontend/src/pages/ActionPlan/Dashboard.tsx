/**
 * 行動計劃 Dashboard：依 YYYY-MM 顯示計畫數、完成數與完成率。
 * 完成率 = 完成月數 ÷ （計畫＋完成）月數。
 */
import { useEffect, useState } from 'react'
import { Card, Progress, Table, Typography, Statistic, Row, Col, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { actionPlanApi, type DashboardData, type DashboardMonth } from '@/api/actionPlan'

const { Text } = Typography

export default function ActionPlanDashboard({ year, versionId }: { year: number; versionId?: number }) {
  const [data, setData] = useState<DashboardData | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    setLoading(true)
    actionPlanApi.dashboard(year, versionId)
      .then(setData)
      .catch(() => message.error('讀取 Dashboard 失敗'))
      .finally(() => setLoading(false))
  }, [year, versionId])

  const totalPlanned = data?.by_month.reduce((s, m) => s + m.planned, 0) ?? 0
  const totalDone = data?.by_month.reduce((s, m) => s + m.done, 0) ?? 0
  const overall = totalPlanned + totalDone ? Math.round((totalDone / (totalPlanned + totalDone)) * 1000) / 10 : 0

  const columns: ColumnsType<DashboardMonth> = [
    { title: '月份（YYYY-MM）', dataIndex: 'ym', width: 140 },
    { title: '計畫', dataIndex: 'planned', width: 90, align: 'right' },
    { title: '完成', dataIndex: 'done', width: 90, align: 'right' },
    { title: '合計', dataIndex: 'total', width: 90, align: 'right' },
    {
      title: '完成率',
      dataIndex: 'rate',
      render: (v: number) => <Progress percent={v} size="small" strokeColor="#4BA8E8" />,
    },
  ]

  return (
    <Card loading={loading} style={{ borderRadius: 8 }}>
      <Row gutter={16} style={{ marginBottom: 16 }}>
        <Col span={6}><Statistic title="項目數" value={data?.item_count ?? 0} /></Col>
        <Col span={6}><Statistic title="計畫月數" value={totalPlanned} /></Col>
        <Col span={6}><Statistic title="完成月數" value={totalDone} /></Col>
        <Col span={6}><Statistic title="整體完成率" value={overall} suffix="%" valueStyle={{ color: '#1B3A5C' }} /></Col>
      </Row>
      <Text type="secondary">版本：{data?.version_no ? `v${data.version_no}` : '草稿'}</Text>
      <Table<DashboardMonth>
        style={{ marginTop: 12 }}
        rowKey="ym"
        columns={columns}
        dataSource={data?.by_month ?? []}
        pagination={false}
        size="middle"
      />
    </Card>
  )
}
