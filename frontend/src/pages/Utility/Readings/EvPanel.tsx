/**
 * 抄表工作台 › 充電椿（每日用電量，源點平台）
 * 資料與「帳單與外部資料」的「充電樁每日電量」相同（utility_ev_daily，GET／PUT /utility/ev），此處以抄表格式呈現：
 * 一天一列、可直接輸入、即時標出缺日與連續 0 值（SPEC §6.3 V-B07）。
 */
import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Card, Input, InputNumber, Modal, Space, Table, Tag, Typography, message } from 'antd'
import { SaveOutlined, SnippetsOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import { errMsg, fetchEv, saveEv, type EvResp } from '@/api/utility'
import { BRAND, ExcelRefTag, fmt, thousandsProps } from '../common'

const { Text } = Typography
const EV_PRICE = 6.13   // 電費 元/度（SPEC §6.4；與帳單頁 EvForm 同值）
const EV_FEEDBACK = 1   // 回饋金 元/度
const WD = '日一二三四五六'

interface Row { day: string; kwh: number | null; source: EvResp['rows'][number]['source'] }

export default function EvPanel({ period, onDirtyChange }: { period: string; onDirtyChange: (n: number) => void }) {
  const [ev, setEv] = useState<EvResp | null>(null)
  const [vals, setVals] = useState<Record<string, number | null>>({})
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [paste, setPaste] = useState(false)
  const [txt, setTxt] = useState('')

  useEffect(() => {
    if (!period) return
    setLoading(true)
    fetchEv(period).then(r => { setEv(r); setVals({}) })
      .catch(e => message.error(errMsg(e, '讀取失敗')))
      .finally(() => setLoading(false))
  }, [period])
  useEffect(() => { onDirtyChange(Object.keys(vals).length) }, [vals]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => onDirtyChange(0), []) // eslint-disable-line react-hooks/exhaustive-deps

  const closed = !!ev?.closed
  const cur = (r: Row) => (r.day in vals ? vals[r.day] : r.kwh)

  // 每日狀態：缺日（未填）、0 值、連續 0 值（≥2 天，V-B07 警示）
  const view = useMemo(() => {
    const rows: Row[] = ev?.rows ?? []
    const v = rows.map(cur)
    return rows.map((r, i) => {
      const x = v[i]
      const zeroRun = x === 0 && ((i > 0 && v[i - 1] === 0) || (i < v.length - 1 && v[i + 1] === 0))
      return { ...r, v: x, status: x == null ? 'missing' : zeroRun ? 'zeroRun' : x === 0 ? 'zero' : 'ok' as const }
    })
  }, [ev, vals]) // eslint-disable-line react-hooks/exhaustive-deps

  const total = useMemo(() => view.reduce((a, r) => a + (r.v ?? 0), 0), [view])
  const missing = view.filter(r => r.status === 'missing').length
  const zeros = view.filter(r => r.status === 'zero' || r.status === 'zeroRun').length
  const zeroRuns = view.filter(r => r.status === 'zeroRun').length
  const electricity = total * EV_PRICE
  const feedback = total * EV_FEEDBACK

  const setVal = (day: string, x: number | null) => {
    setVals(prev => ({ ...prev, [day]: x }))
  }
  const save = async () => {
    setSaving(true)
    try {
      const r = await saveEv(period, Object.entries(vals).map(([day, kwh]) => ({ day, kwh })))
      setEv(r); setVals({}); message.success('已存檔')
    } catch (e) { message.error(errMsg(e, '存檔失敗')) }
    finally { setSaving(false) }
  }

  const statusTag = (s: string) => {
    if (s === 'missing') return <Tag color="warning">缺日</Tag>
    if (s === 'zeroRun') return <Tag color="warning">連續 0 值</Tag>
    if (s === 'zero') return <Tag color="default">0 值</Tag>
    return <Tag color="success">✓</Tag>
  }

  return (
    <Card size="small" loading={loading && !ev} bodyStyle={{ paddingTop: 8 }}>
      <Space wrap style={{ marginBottom: 8, width: '100%', justifyContent: 'space-between' }}>
        <Space wrap>
          <Text strong style={{ color: BRAND }}>充電椿每日用電量（源點平台）</Text>
          <Text type="secondary">月合計 {fmt(total, 2)} 度</Text>
          <Text type="secondary">電費 {fmt(electricity, 2)}（× {EV_PRICE}）＋回饋金 {fmt(feedback, 2)}（× {EV_FEEDBACK}）＝ {fmt(electricity + feedback, 2)} 元</Text>
        </Space>
        {!closed && (
          <Space>
            <Button icon={<SnippetsOutlined />} onClick={() => setPaste(true)}>從 Excel 貼上</Button>
            <Button type="primary" icon={<SaveOutlined />} loading={saving} disabled={!Object.keys(vals).length} onClick={save}>
              存檔{Object.keys(vals).length ? `（${Object.keys(vals).length}）` : ''}
            </Button>
          </Space>
        )}
      </Space>
      {closed && <Alert type="info" showIcon style={{ marginBottom: 8 }} message="本月已月結，唯讀。需修改請到「月結與請款」解鎖。" />}
      {(missing > 0 || zeros > 0) && (
        <Alert type="warning" showIcon style={{ marginBottom: 8 }}
          message={`缺日 ${missing} 天、0 值 ${zeros} 天${zeroRuns ? `（其中連續 0 值 ${zeroRuns} 天，請確認是否為平台未回傳）` : ''}；存檔後空白格會寫為 0。`} />
      )}
      <Table<typeof view[number]> size="small" bordered rowKey="day" pagination={false} loading={loading}
        dataSource={view} scroll={{ y: 'calc(100vh - 480px)' }}
        locale={{ emptyText: '尚無資料' }}
        columns={[
          { title: '日期', dataIndex: 'day', width: 120, render: (d: string) => `${dayjs(d).format('MM/DD')} 週${WD[dayjs(d).day()]}` },
          { title: '電量（度）', dataIndex: 'v', width: 180, render: (_: unknown, r) => (
            <InputNumber {...thousandsProps} disabled={closed} min={0} step={0.01} style={{ width: '100%' }} value={r.v}
              status={r.status === 'missing' ? 'warning' : undefined}
              onChange={x => setVal(r.day, x === null ? null : Number(x))} />) },
          { title: '狀態', dataIndex: 'status', width: 120, render: (s: string) => statusTag(s) },
          { title: '來源', dataIndex: 'source', render: (s: Row['source']) => <ExcelRefTag link={s} /> },
        ]} />
      <Modal open={paste} title="貼上每日電量（1 日到月底，一行一天）" onCancel={() => setPaste(false)} onOk={() => {
        const nums = txt.split(/\r?\n/).map(s => s.trim().replace(/,/g, ''))
        const next: Record<string, number | null> = { ...vals }
        ev?.rows.forEach((r, i) => { if (nums[i] && !Number.isNaN(Number(nums[i]))) next[r.day] = Number(nums[i]) })
        setVals(next); setPaste(false); setTxt('')
      }}>
        <Input.TextArea rows={14} value={txt} onChange={e => setTxt(e.target.value)} />
      </Modal>
    </Card>
  )
}
