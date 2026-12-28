/**
 * 合約「月結」頁籤：填當月用量 → 看各公司應付／應收 → 產生請款
 * 金額一律由後端試算，前端只送輸入值。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert, Button, Checkbox, DatePicker, Empty, InputNumber, Popconfirm, Space, Spin, Table, Tag, Typography, message,
} from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import dayjs, { Dayjs } from 'dayjs'

import {
  createSettlementClaims, fetchSettlement, previewSettlement, revokeSettlementClaims, saveSettlement,
} from '@/api/settlement'
import type { SettlementData, SettlementLine, SettlementLineInput } from '@/api/settlement'

const { Text } = Typography

const money = (v?: number | null) =>
  v == null ? '-' : `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('zh-TW')}`

const toInput = (l: SettlementLine): SettlementLineInput => ({
  item_id: l.item_id,
  included: l.included,
  quantity: l.quantity,
  amount_tax_excluded: l.is_usage ? null : l.amount_tax_excluded,
})

const errorText = (err: any, fallback: string) => {
  const detail = err?.response?.data?.detail
  return detail?.message ?? (typeof detail === 'string' ? detail : fallback)
}

export default function SettlementTab({ contractId, open }: { contractId: string; open: boolean }) {
  const [month, setMonth] = useState<Dayjs>(dayjs())
  const [claimDate, setClaimDate] = useState<Dayjs>(dayjs())
  const [data, setData] = useState<SettlementData | null>(null)
  const [inputs, setInputs] = useState<Record<number, SettlementLineInput>>({})
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [stale, setStale] = useState(false)      // 輸入已改、試算還沒回來
  const seq = useRef(0)
  const timer = useRef<number>()
  const period = month.format('YYYY-MM')

  const apply = (next: SettlementData) => {
    setData(next)
    setInputs(Object.fromEntries(next.lines.map(l => [l.item_id, toInput(l)])))
  }

  const load = useCallback(async () => {
    if (!open) return
    const mine = ++seq.current
    window.clearTimeout(timer.current)
    setLoading(true)
    setStale(false)
    try {
      const next = await fetchSettlement(contractId, period)
      if (mine === seq.current) apply(next)
    } catch (err) {
      if (mine === seq.current) { setData(null); message.error(errorText(err, '無法載入月結')) }
    } finally {
      if (mine === seq.current) setLoading(false)
    }
  }, [contractId, open, period])

  useEffect(() => { load() }, [load])
  useEffect(() => () => window.clearTimeout(timer.current), [])

  const change = (itemId: number, patch: Partial<SettlementLineInput>) => {
    const next = { ...inputs, [itemId]: { ...inputs[itemId], ...patch } }
    setInputs(next)
    setStale(true)
    const mine = ++seq.current
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(async () => {
      try {
        const result = await previewSettlement(contractId, period, Object.values(next))
        if (mine === seq.current) { setData(result); setStale(false) }
      } catch (err) {
        message.error(errorText(err, '試算失敗'))
      }
    }, 400)
  }

  const run = async (fn: () => Promise<SettlementData>, ok: string) => {
    seq.current++
    window.clearTimeout(timer.current)
    setBusy(true)
    try {
      apply(await fn())
      setStale(false)
      message.success(ok)
    } catch (err) {
      message.error(errorText(err, '操作失敗'))
    } finally {
      setBusy(false)
    }
  }

  const locked = !!data?.locked
  const lines = Object.values(inputs)
  const canRevoke = locked && data!.claims.every(c => c.status === '待審核')

  return (
    <div>
      <Space wrap style={{ marginBottom: 12 }}>
        <span>結算月份</span>
        <DatePicker picker="month" allowClear={false} value={month} onChange={v => v && setMonth(v)} />
        <Button size="small" icon={<ReloadOutlined />} onClick={load} loading={loading}>重整</Button>
        {data && (locked ? <Tag color="green">已請款</Tag> : data.saved ? <Tag color="blue">已儲存</Tag> : <Tag>未儲存</Tag>)}
      </Space>

      <Spin spinning={loading || busy}>
        {!data?.lines.length ? (
          <Empty description="尚無合約項目，請先到「合約項目」新增" />
        ) : (
          <>
            <Table<SettlementLine>
              size="small"
              rowKey="item_id"
              pagination={false}
              dataSource={data.lines}
              scroll={{ x: 720 }}
              columns={[
                {
                  title: '本月', width: 50, align: 'center',
                  render: (_, l) => (
                    <Checkbox disabled={locked} checked={inputs[l.item_id]?.included}
                      onChange={e => change(l.item_id, { included: e.target.checked })} />
                  ),
                },
                {
                  title: '項目', width: 150,
                  render: (_, l) => (
                    <>
                      <div>{l.item_name}</div>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {l.is_usage ? `${money(l.unit_price_tax_excluded)}/${l.unit ?? '單位'}` : l.item_category || '固定'}
                      </Text>
                      {l.included && l.problem && <div><Text type="danger" style={{ fontSize: 12 }}>{l.problem}</Text></div>}
                    </>
                  ),
                },
                {
                  title: '數量／未稅金額', width: 150,
                  render: (_, l) => l.is_usage ? (
                    <InputNumber disabled={locked} min={0} style={{ width: '100%' }} suffix={l.unit ?? undefined}
                      placeholder="本月數量" value={inputs[l.item_id]?.quantity}
                      onChange={v => change(l.item_id, { quantity: v as number | null })} />
                  ) : (
                    <InputNumber disabled={locked} style={{ width: '100%' }} prefix="$"
                      value={inputs[l.item_id]?.amount_tax_excluded}
                      onChange={v => change(l.item_id, { amount_tax_excluded: v as number | null })} />
                  ),
                },
                { title: '含稅金額', width: 100, align: 'right', render: (_, l) => (l.included ? money(l.amount_tax_included) : '-') },
                {
                  title: '分攤（含稅）',
                  render: (_, l) => !l.included ? '-' : l.shares.map(s => (
                    <div key={s.company_name ?? ''} style={{ whiteSpace: 'nowrap' }}>
                      {s.company_name ?? '未指定'} {s.percent}%：{money(s.amount)}
                    </div>
                  )),
                },
              ]}
            />

            <Table
              size="small"
              style={{ marginTop: 12 }}
              rowKey={r => r.company_name ?? ''}
              pagination={false}
              dataSource={data.summary}
              columns={[
                { title: '公司', render: (_, r) => r.company_name ?? <Text type="warning">未指定</Text> },
                { title: '應付', align: 'right', render: (_, r) => money(r.payable) },
                { title: '應收', align: 'right', render: (_, r) => money(r.receivable) },
              ]}
            />

            {locked ? (
              <Alert
                style={{ marginTop: 12 }}
                type="success"
                message={`已產生 ${data.claims.length} 筆請款（到「請款紀錄」按重整查看）`}
                description={data.claims.map(c => (
                  <div key={c.id}>#{c.id} {c.remarks}　{c.cost_company ?? '未指定'}　{money(c.amount)}　{c.status}</div>
                ))}
                action={
                  <Popconfirm title="撤銷會刪除這些請款，確定？" onConfirm={() => run(() => revokeSettlementClaims(contractId, period), '已撤銷')}>
                    <Button size="small" danger disabled={!canRevoke}>撤銷請款</Button>
                  </Popconfirm>
                }
              />
            ) : (
              <Space wrap style={{ marginTop: 12 }}>
                <Button onClick={() => run(() => saveSettlement(contractId, period, lines), '月結已儲存')}>儲存</Button>
                <span>請款日期</span>
                <DatePicker allowClear={false} value={claimDate} onChange={v => v && setClaimDate(v)} />
                <Popconfirm
                  title={`產生 ${period} 的請款？`}
                  onConfirm={() => run(
                    () => createSettlementClaims(contractId, period, lines, claimDate.format('YYYY-MM-DD')),
                    '請款已產生',
                  )}
                >
                  <Button type="primary" disabled={stale}>產生請款</Button>
                </Popconfirm>
              </Space>
            )}
          </>
        )}
      </Spin>
    </div>
  )
}
