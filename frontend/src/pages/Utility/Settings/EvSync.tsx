/**
 * 充電椿：從 CPMS 同步每日用電量（設定頁 TAB「同步充電樁」）
 * 流程：按「取得並預覽」→ 後端執行 CPMS 下載腳本 → 顯示與現有資料的差異（不寫入）→ 確認後「確認寫入」。
 * CPMS 分析頁目前只支援「上個月」期間，因此期間需為上個月。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Card, Space, Statistic, Table, Tag, Typography, message } from 'antd'
import { applyEvCpms, errMsg, fetchEv, previewEvCpms, type EvCpmsPlan, type EvResp } from '@/api/utility'

const { Text } = Typography
const ACTION_COLOR: Record<string, string> = { '新增': 'green', '變更': 'orange', '保留（來源無此日）': 'default' }

export default function EvSync({ period }: { period: string }) {
  const [plan, setPlan] = useState<EvCpmsPlan | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [current, setCurrent] = useState<EvResp | null>(null)

  const loadCurrent = () => {
    fetchEv(period).then(setCurrent).catch(e => message.error(errMsg(e, '讀取現有資料失敗')))
  }
  useEffect(() => { setPlan(null); loadCurrent() }, [period])

  // 截至今天（台北時間）為止，有數值的每日資料與累計
  const todayIso = useMemo(() => new Date(Date.now() + 8 * 3600 * 1000).toISOString().slice(0, 10), [])
  const tableRows = useMemo(() => {
    let cum = 0
    return (current?.rows ?? [])
      .filter(r => r.day <= todayIso)
      .map(r => { cum += r.kwh ?? 0; return { day: r.day, kwh: r.kwh, cum: Math.round(cum * 1000) / 1000 } })
  }, [current, todayIso])

  const preview = async () => {
    setLoading(true)
    try {
      setPlan(await previewEvCpms(period))
    } catch (e) {
      message.error(errMsg(e, '同步失敗'))
    } finally {
      setLoading(false)
    }
  }

  const apply = async () => {
    if (!plan) return
    setSaving(true)
    try {
      const r = await applyEvCpms(period, plan.daily)
      message.success(`已寫入 ${r.written} 筆`)
      setPlan(null)
      loadCurrent()
    } catch (e) {
      message.error(errMsg(e, '寫入失敗'))
    } finally {
      setSaving(false)
    }
  }

  const changes = plan ? (plan.counts['新增'] ?? 0) + (plan.counts['變更'] ?? 0) : 0

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        message={`目前期間 ${period}。預覽讀取同步 Server 上的 CPMS CSV，檔案月份需與期間相同。`}
      />
      <Space>
        <Button type="primary" loading={loading} onClick={preview}>讀取 CSV 並預覽（不寫入）</Button>
        <Button disabled={!plan || changes === 0} loading={saving} onClick={apply}>
          {plan ? `確認寫入 ${changes} 筆` : '確認寫入'}
        </Button>
      </Space>

      {plan && (
        <Card size="small">
          <Text type="secondary">來源檔案：{plan.source_path}（更新於 {plan.source_updated_at}）</Text>
          <Space size="large" wrap style={{ marginTop: 8 }}>
            <Statistic title="來源月總度數 (kWh)" value={plan.new_total} precision={2} />
            <Statistic title="Portal 現有 (kWh)" value={plan.old_total} precision={2} />
            <Statistic title="差額 (kWh)" value={Number((plan.new_total - plan.old_total).toFixed(3))} precision={2} />
            <Text type="secondary">來源 {plan.days_in_source} 天</Text>
          </Space>
          {plan.skipped.length > 0 && (
            <Alert style={{ marginTop: 12 }} type="warning" showIcon message={`略過 ${plan.skipped.length} 列無法辨識的資料`} description={plan.skipped.slice(0, 10).join('；')} />
          )}
          <Table
            style={{ marginTop: 12 }}
            size="small"
            rowKey="day"
            pagination={false}
            dataSource={plan.rows.filter(r => r.action !== '不變')}
            locale={{ emptyText: '與現有資料一致，無需寫入' }}
            columns={[
              { title: '日期', dataIndex: 'day', width: 120 },
              { title: 'Portal 現有', dataIndex: 'old', align: 'right', render: (v: number | null) => v ?? '—' },
              { title: 'CPMS 來源', dataIndex: 'new', align: 'right', render: (v: number | null) => v ?? '—' },
              { title: '動作', dataIndex: 'action', render: (a: string) => <Tag color={ACTION_COLOR[a] ?? 'default'}>{a}</Tag> },
            ]}
          />
          <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
            「保留」表示該日 Portal 已有資料但來源沒有，寫入時不會刪除。
          </Text>
        </Card>
      )}

      <Card size="small" title={`截至今天的每日數據（${period}）`}>
        <Table
          size="small"
          rowKey="day"
          pagination={false}
          dataSource={tableRows}
          locale={{ emptyText: '此期間截至今天尚無資料' }}
          summary={() => tableRows.length > 0 ? (
            <Table.Summary.Row>
              <Table.Summary.Cell index={0}>合計（{tableRows.length} 天）</Table.Summary.Cell>
              <Table.Summary.Cell index={1} align="right">{tableRows.reduce((a, r) => a + (r.kwh ?? 0), 0).toFixed(2)}</Table.Summary.Cell>
              <Table.Summary.Cell index={2} align="right">—</Table.Summary.Cell>
            </Table.Summary.Row>
          ) : null}
          columns={[
            { title: '日期', dataIndex: 'day', width: 140 },
            { title: '每日 kWh', dataIndex: 'kwh', align: 'right', render: (v: number | null) => v ?? '—' },
            { title: '累計 kWh', dataIndex: 'cum', align: 'right', render: (v: number) => v.toFixed(3) },
          ]}
        />
      </Card>
    </Space>
  )
}
