/**
 * 行動計劃 Dashboard：依 YYYY-MM 顯示計畫／完成／延後的堆疊長條圖、
 * 完成率趨勢（月完成率＋累計完成率）、整體分布環圈、各區段進度。
 * 圖表採 recharts（與集團管理總覽同一套），色系沿用品牌色。
 */
import { useEffect, useMemo, useState } from 'react'
import { Card, Col, Empty, Progress, Row, Segmented, Spin, Statistic, Typography, message } from 'antd'
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { actionPlanApi, type DashboardData } from '@/api/actionPlan'

const { Text } = Typography

const C = { planned: '#4BA8E8', done: '#27ae60', deferred: '#e67e22', brand: '#1B3A5C', grid: '#e6edf4' }
const SECTION_NAME: Record<string, string> = { project: '資訊專案', kpo: 'KPO', hold: '暫緩區' }

export default function ActionPlanDashboard({ year, versionId }: { year: number; versionId?: number }) {
  const [data, setData] = useState<DashboardData | null>(null)
  const [loading, setLoading] = useState(false)
  const [mode, setMode] = useState<'stack' | 'rate'>('stack')

  useEffect(() => {
    setLoading(true)
    actionPlanApi.dashboard(year, versionId)
      .then(setData)
      .catch(() => message.error('讀取 Dashboard 失敗'))
      .finally(() => setLoading(false))
  }, [year, versionId])

  const pieData = useMemo(() => {
    if (!data) return []
    return [
      { name: '完成', value: data.totals.done, color: C.done },
      { name: '計畫', value: data.totals.planned, color: C.planned },
      { name: '延後', value: data.totals.deferred, color: C.deferred },
    ].filter(d => d.value > 0)
  }, [data])

  if (loading && !data) return <Spin />
  if (!data) return <Empty />

  const t = data.totals
  return (
    <Spin spinning={loading}>
      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}><Card style={{ borderRadius: 10 }}><Statistic title="項目數" value={data.item_count} /></Card></Col>
        <Col xs={12} md={6}><Card style={{ borderRadius: 10 }}><Statistic title="完成月數" value={t.done} valueStyle={{ color: C.done }} /></Card></Col>
        <Col xs={12} md={6}><Card style={{ borderRadius: 10 }}><Statistic title="計畫月數" value={t.planned} valueStyle={{ color: C.planned }} /></Card></Col>
        <Col xs={12} md={6}><Card style={{ borderRadius: 10 }}><Statistic title="延後月數" value={t.deferred} valueStyle={{ color: C.deferred }} /></Card></Col>
      </Row>

      <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
        <Col xs={24} lg={16}>
          <Card
            style={{ borderRadius: 10 }}
            title={<Text strong style={{ color: C.brand }}>依月份進度（{year} 年度）</Text>}
            extra={
              <Segmented
                size="small"
                value={mode}
                onChange={v => setMode(v as 'stack' | 'rate')}
                options={[{ label: '堆疊長條', value: 'stack' }, { label: '完成率趨勢', value: 'rate' }]}
              />
            }
          >
            {data.by_month.length === 0 ? (
              <Empty description="尚未選取任何月份" />
            ) : mode === 'stack' ? (
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={data.by_month} barCategoryGap="28%">
                  <CartesianGrid stroke={C.grid} vertical={false} />
                  <XAxis dataKey="ym" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="done" name="完成" stackId="m" fill={C.done} animationDuration={700} />
                  <Bar dataKey="planned" name="計畫" stackId="m" fill={C.planned} animationDuration={700} />
                  <Bar dataKey="deferred" name="延後" stackId="m" fill={C.deferred} radius={[4, 4, 0, 0]} animationDuration={700} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={data.by_month}>
                  <CartesianGrid stroke={C.grid} vertical={false} />
                  <XAxis dataKey="ym" tick={{ fontSize: 11 }} />
                  <YAxis unit="%" domain={[0, 100]} tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(v: number) => `${v}%`} />
                  <Legend />
                  <Line type="monotone" dataKey="rate" name="當月完成率" stroke={C.planned} strokeWidth={2} dot={{ r: 3 }} animationDuration={700} />
                  <Line type="monotone" dataKey="cum_rate" name="累計完成率" stroke={C.done} strokeWidth={2} strokeDasharray="5 4" dot={false} animationDuration={700} />
                </LineChart>
              </ResponsiveContainer>
            )}
          </Card>
        </Col>

        <Col xs={24} lg={8}>
          <Card style={{ borderRadius: 10, height: '100%' }} title={<Text strong style={{ color: C.brand }}>整體分布</Text>}>
            {pieData.length === 0 ? (
              <Empty description="尚無資料" />
            ) : (
              <>
                <ResponsiveContainer width="100%" height={220}>
                  <PieChart>
                    <Pie data={pieData} dataKey="value" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={2} animationDuration={700}>
                      {pieData.map(d => <Cell key={d.name} fill={d.color} />)}
                    </Pie>
                    <Tooltip />
                    <Legend />
                  </PieChart>
                </ResponsiveContainer>
                <div style={{ textAlign: 'center', marginTop: 4 }}>
                  <Text type="secondary">整體完成率</Text>
                  <div style={{ fontSize: 28, fontWeight: 700, color: C.brand }}>{t.rate}%</div>
                </div>
              </>
            )}
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
        <Col xs={24} lg={14}>
          <Card style={{ borderRadius: 10 }} title={<Text strong style={{ color: C.brand }}>各區段進度</Text>}>
            <ResponsiveContainer width="100%" height={Math.max(160, data.by_section.length * 56)}>
              <BarChart data={data.by_section.map(s => ({ ...s, name: SECTION_NAME[s.section] ?? s.section }))} layout="vertical" barCategoryGap="30%">
                <CartesianGrid stroke={C.grid} horizontal={false} />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="name" width={80} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="done" name="完成" stackId="s" fill={C.done} animationDuration={700} />
                <Bar dataKey="planned" name="計畫" stackId="s" fill={C.planned} animationDuration={700} />
                <Bar dataKey="deferred" name="延後" stackId="s" fill={C.deferred} animationDuration={700} />
              </BarChart>
            </ResponsiveContainer>
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card style={{ borderRadius: 10 }} title={<Text strong style={{ color: C.brand }}>區段完成率</Text>}>
            {data.by_section.map(s => (
              <div key={s.section} style={{ marginBottom: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <Text>{SECTION_NAME[s.section] ?? s.section}（{s.items} 項）</Text>
                  <Text type="secondary">完成 {s.done}／{s.total} 月</Text>
                </div>
                <Progress percent={s.rate} strokeColor={C.done} trailColor={C.grid} />
              </div>
            ))}
          </Card>
        </Col>
      </Row>

      <Card style={{ borderRadius: 10, marginTop: 16 }} title={<Text strong style={{ color: C.brand }}>專案負責人工作量</Text>}>
        {data.by_owner.length === 0 ? (
          <Empty description="尚未指定負責人" />
        ) : (
          <>
            <ResponsiveContainer width="100%" height={Math.max(180, data.by_owner.length * 40)}>
              <BarChart data={data.by_owner} layout="vertical" barCategoryGap="25%">
                <CartesianGrid stroke={C.grid} horizontal={false} />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="person" width={90} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="done" name="完成" stackId="o" fill={C.done} animationDuration={700} />
                <Bar dataKey="planned" name="計畫" stackId="o" fill={C.planned} animationDuration={700} />
                <Bar dataKey="deferred" name="延後" stackId="o" fill={C.deferred} animationDuration={700} />
              </BarChart>
            </ResponsiveContainer>
            <div style={{ overflowX: 'auto', marginTop: 12 }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                <thead>
                  <tr style={{ background: '#f0f4f8', color: C.brand }}>
                    {['負責人', '負責項目數', '完成月', '計畫月', '延後月', '合計月', '完成率'].map(h => (
                      <th key={h} style={{ padding: '8px 10px', textAlign: 'left', borderBottom: `1px solid ${C.grid}` }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.by_owner.map(o => (
                    <tr key={o.person} style={{ borderBottom: `1px solid ${C.grid}` }}>
                      <td style={{ padding: '6px 10px', fontWeight: 600 }}>{o.person}</td>
                      <td style={{ padding: '6px 10px' }}>{o.items}</td>
                      <td style={{ padding: '6px 10px', color: C.done }}>{o.done}</td>
                      <td style={{ padding: '6px 10px', color: C.planned }}>{o.planned}</td>
                      <td style={{ padding: '6px 10px', color: C.deferred }}>{o.deferred}</td>
                      <td style={{ padding: '6px 10px' }}>{o.total}</td>
                      <td style={{ padding: '6px 10px', minWidth: 160 }}><Progress percent={o.rate} size="small" strokeColor={C.done} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>

      <Card style={{ borderRadius: 10, marginTop: 16 }} title={<Text strong style={{ color: C.brand }}>月份明細</Text>}>
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ background: '#f0f4f8', color: C.brand }}>
                {['月份', '完成', '計畫', '延後', '合計', '當月完成率', '累計完成率'].map(h => (
                  <th key={h} style={{ padding: '8px 10px', textAlign: 'left', borderBottom: `1px solid ${C.grid}` }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.by_month.map(m => (
                <tr key={m.ym} style={{ borderBottom: `1px solid ${C.grid}` }}>
                  <td style={{ padding: '6px 10px' }}>{m.ym}</td>
                  <td style={{ padding: '6px 10px', color: C.done }}>{m.done}</td>
                  <td style={{ padding: '6px 10px', color: C.planned }}>{m.planned}</td>
                  <td style={{ padding: '6px 10px', color: C.deferred }}>{m.deferred}</td>
                  <td style={{ padding: '6px 10px' }}>{m.total}</td>
                  <td style={{ padding: '6px 10px', minWidth: 160 }}><Progress percent={m.rate} size="small" strokeColor={C.done} /></td>
                  <td style={{ padding: '6px 10px', minWidth: 160 }}><Progress percent={m.cum_rate} size="small" strokeColor={C.brand} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </Spin>
  )
}
