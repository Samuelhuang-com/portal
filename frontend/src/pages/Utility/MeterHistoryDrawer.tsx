/**
 * 單支錶的歷史度數（抄表工作台點錶號開啟，2026-11-30 09:16）
 * 長條圖：每次抄表用量／日均用量／每月用量（月底場次之間＝計費用量）；有警示的場次標橘色、錯誤標紅色。
 * 抄表時一眼看出「這次的量跟過去比是否合理」（例：ACMP1 10/31 六天 158,219 度，遠高於前幾次）。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Descriptions, Drawer, Empty, Segmented, Space, Spin, Table, Tag, Typography } from 'antd'
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { errMsg, fetchMeterHistory, type HistoryPoint, type MeterHistoryResp } from '@/api/utility'
import { BRAND, ExcelRefTag, StatusTag, fmt } from './common'

const { Text } = Typography
type Mode = 'usage' | 'daily' | 'monthly'
const BAR = '#4BA8E8'
const BAR_WARN = '#faad14'
const BAR_ERR = '#ff4d4f'

export default function MeterHistoryDrawer({ meterId, taskType, onClose, getContainer, pending }: {
  meterId: number | null; taskType?: string; onClose: () => void; getContainer?: () => HTMLElement
  pending?: { date: string; face: number | null; prevFace: number | null; multiplier: number } | null
}) {
  const [d, setD] = useState<MeterHistoryResp | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [mode, setMode] = useState<Mode>('usage')
  useEffect(() => {
    if (!meterId) return
    setLoading(true); setErr(null); setD(null)
    fetchMeterHistory(meterId, taskType).then(setD).catch(e => setErr(errMsg(e, '讀取失敗'))).finally(() => setLoading(false))
  }, [meterId, taskType])

  const data = useMemo(() => {
    if (!d) return []
    if (mode === 'monthly') return d.monthly.map(m => ({ label: m.period, value: m.usage, sub: `${m.read_date}・${m.days} 天`, status: 'ok' as const }))
    return d.points.filter(p => p.usage !== null).map(p => ({
      label: p.read_date.slice(5), value: mode === 'usage' ? p.usage : p.daily,
      sub: `${p.read_date} ${p.task_label}・${p.days ?? '—'} 天・讀數 ${fmt(p.face_value, 1)}${p.codes.length ? `・${p.codes.join(',')}` : ''}`,
      status: p.status,
    }))
  }, [d, mode])

  const avg = useMemo(() => {
    const vs = data.map(x => x.value).filter((x): x is number => x !== null && x !== undefined)
    // 平均不含最後一筆（看最新一次是否偏離過去）
    const base = vs.length > 1 ? vs.slice(0, -1) : vs
    return base.length ? base.reduce((a, b) => a + b, 0) / base.length : null
  }, [data])

  const unit = mode === 'daily' ? '度/日' : '度'
  const pendingUse = pending && pending.face !== null && pending.prevFace !== null ? (pending.face - pending.prevFace) * pending.multiplier : null

  return (
    <Drawer open={!!meterId} onClose={onClose} width={760} getContainer={getContainer}
      title={d ? <Space>{d.meter.code}<Text type="secondary" style={{ fontWeight: 400 }}>{d.meter.brand_name ? `${d.meter.brand_name}　` : ''}{d.meter.name}</Text></Space> : '歷史度數'}>
      {loading && <Spin />}
      {err && <Alert type="error" message={err} />}
      {d && !loading && (
        <>
          <Descriptions size="small" column={3} style={{ marginBottom: 8 }}>
            <Descriptions.Item label="倍率">{d.meter.multiplier}</Descriptions.Item>
            <Descriptions.Item label="樓層">{d.meter.floor ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="抄表次數">{d.points.length}</Descriptions.Item>
          </Descriptions>
          {pendingUse !== null && (
            <Alert style={{ marginBottom: 8 }} showIcon type={avg && mode === 'usage' && pendingUse > avg * 3 ? 'warning' : 'info'}
              message={`目前輸入中（${pending!.date}，尚未存檔）：讀數 ${fmt(pending!.face, 1)}，用量 ${fmt(pendingUse, 1)} 度`} />
          )}
          <Segmented value={mode} onChange={v => setMode(v as Mode)} style={{ marginBottom: 8 }}
            options={[{ label: '每次抄表用量', value: 'usage' }, { label: '日均用量', value: 'daily' }, { label: '每月用量（計費）', value: 'monthly' }]} />
          {data.length === 0 ? <Empty description="歷史讀數不足兩筆，還算不出用量" /> : (
            <div style={{ width: '100%', height: 300 }}>
              <ResponsiveContainer>
                <BarChart data={data} margin={{ top: 10, right: 16, left: 8, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} tickFormatter={v => Number(v).toLocaleString('zh-TW')} width={80} />
                  <Tooltip formatter={(v: number) => [`${fmt(v, 1)} ${unit}`, mode === 'monthly' ? '月用量' : mode === 'daily' ? '日均' : '用量']}
                    labelFormatter={(_, p) => (p?.[0]?.payload?.sub as string) ?? ''} />
                  {avg !== null && <ReferenceLine y={avg} stroke={BRAND} strokeDasharray="4 4"
                    label={{ value: `平均 ${fmt(avg, 1)}`, position: 'insideTopLeft', fontSize: 11, fill: BRAND }} />}
                  <Bar dataKey="value" radius={[3, 3, 0, 0]}>
                    {data.map((x, i) => <Cell key={i} fill={x.status === 'error' ? BAR_ERR : x.status === 'warn' ? BAR_WARN : BAR} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          <Space size={12} style={{ margin: '4px 0 12px' }}>
            <Text type="secondary" style={{ fontSize: 12 }}><Tag color={BAR} style={{ marginInlineEnd: 4 }}> </Tag>正常</Text>
            <Text type="secondary" style={{ fontSize: 12 }}><Tag color={BAR_WARN} style={{ marginInlineEnd: 4 }}> </Tag>警示</Text>
            <Text type="secondary" style={{ fontSize: 12 }}><Tag color={BAR_ERR} style={{ marginInlineEnd: 4 }}> </Tag>錯誤</Text>
            <Text type="secondary" style={{ fontSize: 12 }}>虛線＝平均（不含最新一筆）</Text>
          </Space>
          <Table<HistoryPoint> size="small" rowKey={p => `${p.read_date}-${p.task_type}`} pagination={false} scroll={{ y: 260 }}
            dataSource={[...d.points].reverse()} columns={[
              { title: '抄表日', dataIndex: 'read_date', width: 110, render: (t, p) => <div>{t}{p.is_month_end && <Tag style={{ marginLeft: 4 }}>月底</Tag>}</div> },
              { title: '讀數', dataIndex: 'face_value', width: 120, align: 'right', render: (v, p) => p.unreadable_reason ? <Tag color="purple">{p.unreadable_reason}</Tag> : fmt(v, 1) },
              { title: '用量', dataIndex: 'usage', width: 110, align: 'right', render: v => fmt(v, 1) },
              { title: '天數', dataIndex: 'days', width: 60, align: 'right', render: v => v ?? '—' },
              { title: '日均', dataIndex: 'daily', width: 100, align: 'right', render: v => fmt(v, 1) },
              { title: '驗證', dataIndex: 'status', width: 80, render: (s, p) => <StatusTag s={s} tip={p.codes.join(', ')} /> },
              { title: '來源', dataIndex: 'source', width: 60, align: 'center', render: l => <ExcelRefTag link={l} /> },
            ]} />
        </>
      )}
    </Drawer>
  )
}
