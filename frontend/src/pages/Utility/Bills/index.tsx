/**
 * 商場與飯店水電管理 › 帳單與外部資料（SPEC §4.3）
 * TAB：台電帳單（七段時間電價）／台水帳單／充電樁每日電量／營業與其他資料
 * 每個欄位右側顯示來源（Excel 儲存格或 Portal 輸入）；所有修改寫入稽核紀錄。
 */
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Alert, Button, Card, Descriptions, Input, InputNumber, Modal, Space, Table, Tabs, Typography, message } from 'antd'
import { SaveOutlined, SnippetsOutlined } from '@ant-design/icons'
import {
  errMsg, fetchBill, fetchEv, fetchInputs, saveBill, saveEv, saveInputs, type BillResp, type EvResp, type InputsResp,
} from '@/api/utility'
import { ExcelRefTag, UtilityHeader, fmt, useUtilityPeriod } from '../common'

const { Text } = Typography

export default function UtilityBillsPage() {
  const ps = useUtilityPeriod()
  const [sp, setSp] = useSearchParams()
  const tab = sp.get('tab') || 'power'
  return (
    <div>
      <UtilityHeader title="帳單與外部資料" sub="台電／台水帳單、充電樁電量、營業資料；數字旁的綠色標籤是現行 Excel 的儲存格" periodState={ps} />
      <Tabs activeKey={tab} onChange={k => { const n = new URLSearchParams(sp); n.set('tab', k); setSp(n) }} destroyInactiveTabPane items={[
        { key: 'power', label: '台電帳單', children: ps.period && <BillForm type="power" period={ps.period} /> },
        { key: 'water', label: '台水帳單', children: ps.period && <BillForm type="water" period={ps.period} /> },
        { key: 'ev', label: '充電樁每日電量', children: ps.period && <EvForm period={ps.period} /> },
        { key: 'inputs', label: '營業與其他資料', children: ps.period && <InputsForm period={ps.period} /> },
      ]} />
    </div>
  )
}

function BillForm({ type, period }: { type: 'power' | 'water'; period: string }) {
  const [b, setB] = useState<BillResp | null>(null)
  const [d, setD] = useState<Record<string, any>>({})
  const [saving, setSaving] = useState(false)
  const load = () => fetchBill(type, period).then(r => { setB(r); setD(r.data) }).catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { load() }, [type, period]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!b) return <Card loading />
  const ro = b.closed
  const tou: { band: string; price: number | null; kwh: number | null }[] = d.tou ?? []
  const touKwh = tou.reduce((a, x) => a + (x.kwh ?? 0), 0)
  const touFee = tou.reduce((a, x) => a + (x.kwh ?? 0) * (x.price ?? 0), 0)
  const save = async () => {
    setSaving(true)
    try {
      const changed = Object.fromEntries(Object.entries(d).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(b.data[k])))
      if (!Object.keys(changed).length) { message.info('沒有變更'); return }
      const r = await saveBill(type, period, changed); setB(r); setD(r.data); message.success('已存檔')
    } catch (e) { message.error(errMsg(e, '存檔失敗')) } finally { setSaving(false) }
  }
  return (
    <Card size="small" extra={!ro && <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={save}>存檔</Button>}
      title={<Space>{type === 'power' ? '台電帳單' : '台水帳單'}{b.updated_by && <Text type="secondary" style={{ fontSize: 12 }}>最後更新：{b.updated_by}</Text>}</Space>}>
      {ro && <Alert type="info" showIcon message="本月已月結，唯讀" style={{ marginBottom: 8 }} />}
      {type === 'power' && (
        <>
          <Table size="small" pagination={false} rowKey="band" dataSource={tou} style={{ marginBottom: 12 }}
            title={() => <Space wrap>七段時間電價（度數 <ExcelRefTag link={b.sources.tou} />）
              {b.tou_price_version
                ? <Text type="secondary">單價：主檔「三段式電費單價」生效 {b.tou_price_version.effective_from} 起的版本 <Link to={`/utility/settings?period=${period}&tab=tou`}>查看／調整</Link></Text>
                : <Text type="warning">主檔尚無三段式電費單價，單價請手動輸入</Text>}</Space>}
            summary={() => <Table.Summary.Row>
              <Table.Summary.Cell index={0}><Text strong>合計（計費度數／流動電費）</Text></Table.Summary.Cell>
              <Table.Summary.Cell index={1} />
              <Table.Summary.Cell index={2} align="right"><Text strong>{fmt(touKwh)}</Text></Table.Summary.Cell>
              <Table.Summary.Cell index={3} align="right"><Text strong>{fmt(touFee, 2)}</Text></Table.Summary.Cell>
            </Table.Summary.Row>}
            columns={[
              { title: '時段', dataIndex: 'band' },
              { title: '單價（元/度）', dataIndex: 'price', width: 150, render: (v, _, i) => b.tou_price_version ? <Text strong>{fmt(v, 2)}</Text> : <InputNumber disabled={ro} value={v} step={0.01} style={{ width: '100%' }}
                  onChange={x => setD({ ...d, tou: tou.map((t, j) => j === i ? { ...t, price: x } : t) })} /> },
              { title: '度數', dataIndex: 'kwh', width: 150, render: (v, _, i) => <InputNumber disabled={ro} value={v} min={0} style={{ width: '100%' }}
                  onChange={x => setD({ ...d, tou: tou.map((t, j) => j === i ? { ...t, kwh: x } : t) })} /> },
              { title: '金額', key: 'amt', width: 140, align: 'right', render: (_, r) => fmt((r.kwh ?? 0) * (r.price ?? 0), 2) },
            ]} />
          {d.mof_kwh != null && touKwh > 0 && (
            <Alert type={Math.abs(touKwh - d.mof_kwh) / touKwh > 0.03 ? 'warning' : 'success'} showIcon style={{ marginBottom: 12 }}
              message={`計費度數 ${fmt(touKwh)} 與 MOF 度數 ${fmt(d.mof_kwh)} 差 ${fmt(touKwh - d.mof_kwh)}（${((touKwh - d.mof_kwh) / touKwh * 100).toFixed(2)}%）；系統以「計費度數 ÷ MOF 度數」做第二次校正`} />
          )}
        </>
      )}
      <Descriptions size="small" bordered column={{ xs: 1, md: 2 }}>
        {b.fields.map(f => (
          <Descriptions.Item key={f.key} label={f.label}>
            <Space>
              {f.key.startsWith('bill_') ? <Input disabled={ro} value={d[f.key] ?? ''} style={{ width: 140 }} onChange={e => setD({ ...d, [f.key]: e.target.value })} />
                : <InputNumber disabled={ro} value={d[f.key]} style={{ width: 160 }} onChange={x => setD({ ...d, [f.key]: x })} />}
              <ExcelRefTag link={b.sources[f.key]} />
            </Space>
          </Descriptions.Item>
        ))}
      </Descriptions>
    </Card>
  )
}

function EvForm({ period }: { period: string }) {
  const [ev, setEv] = useState<EvResp | null>(null)
  const [vals, setVals] = useState<Record<string, number | null>>({})
  const [paste, setPaste] = useState(false)
  const [txt, setTxt] = useState('')
  const load = () => fetchEv(period).then(r => { setEv(r); setVals({}) }).catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { load() }, [period]) // eslint-disable-line react-hooks/exhaustive-deps
  const total = useMemo(() => (ev?.rows ?? []).reduce((a, r) => a + ((r.day in vals ? vals[r.day] : r.kwh) ?? 0), 0), [ev, vals])
  if (!ev) return <Card loading />
  const save = async () => {
    try { const r = await saveEv(period, Object.entries(vals).map(([day, kwh]) => ({ day, kwh }))); setEv(r); setVals({}); message.success('已存檔') }
    catch (e) { message.error(errMsg(e, '存檔失敗')) }
  }
  return (
    <Card size="small" title={<Space>源點充電樁每日電量<Text type="secondary">月合計 {fmt(total, 2)} 度（× 6.13 元＋回饋 1 元/度）</Text></Space>}
      extra={!ev.closed && <Space>
        <Button icon={<SnippetsOutlined />} onClick={() => setPaste(true)}>從 Excel 貼上</Button>
        <Button type="primary" icon={<SaveOutlined />} disabled={!Object.keys(vals).length} onClick={save}>存檔</Button></Space>}>
      <Table size="small" rowKey="day" pagination={false} dataSource={ev.rows} scroll={{ y: 480 }} columns={[
        { title: '日期', dataIndex: 'day', width: 120 },
        { title: '電量（度）', dataIndex: 'kwh', width: 160, render: (v, r) => <InputNumber disabled={ev.closed} min={0} step={0.01} style={{ width: '100%' }}
            value={r.day in vals ? vals[r.day] : v} onChange={x => setVals({ ...vals, [r.day]: x === null ? null : Number(x) })} /> },
        { title: '來源', dataIndex: 'source', render: s => <ExcelRefTag link={s} /> },
      ]} />
      <Modal open={paste} title="貼上每日電量（1 日到月底，一行一天）" onCancel={() => setPaste(false)} onOk={() => {
        const nums = txt.split(/\r?\n/).map(s => s.trim().replace(/,/g, ''))
        const v: Record<string, number | null> = { ...vals }
        ev.rows.forEach((r, i) => { if (nums[i] && !Number.isNaN(Number(nums[i]))) v[r.day] = Number(nums[i]) })
        setVals(v); setPaste(false); setTxt('')
      }}><Input.TextArea rows={14} value={txt} onChange={e => setTxt(e.target.value)} /></Modal>
    </Card>
  )
}

function InputsForm({ period }: { period: string }) {
  const [r, setR] = useState<InputsResp | null>(null)
  const [vals, setVals] = useState<Record<string, number | null>>({})
  const load = () => fetchInputs(period).then(x => { setR(x); setVals({}) }).catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { load() }, [period]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!r) return <Card loading />
  const rows = [...r.fields, ...r.overrides]
  const save = async () => {
    try { const x = await saveInputs(period, Object.entries(vals).map(([key, value]) => ({ key, value }))); setR(x); setVals({}); message.success('已存檔') }
    catch (e) { message.error(errMsg(e, '存檔失敗')) }
  }
  return (
    <Card size="small" title="營業資料、人工值與覆寫" extra={!r.closed && <Button type="primary" icon={<SaveOutlined />} disabled={!Object.keys(vals).length} onClick={save}>存檔</Button>}>
      <Alert type="info" showIcon style={{ marginBottom: 8 }} message="「人工覆寫」與「人工金額」會直接取代系統計算值，請在備註寫明依據；確認算法後可清空改回系統值。" />
      <Table size="small" rowKey="key" pagination={false} dataSource={rows} columns={[
        { title: '項目', dataIndex: 'label', render: (t, x) => <div>{t}<div><Text type="secondary" style={{ fontSize: 11 }}>{x.key}</Text></div></div> },
        { title: '數值', dataIndex: 'value', width: 180, render: (v, x) => <InputNumber disabled={r.closed} style={{ width: '100%' }}
            value={x.key in vals ? vals[x.key] : v} onChange={n => setVals({ ...vals, [x.key]: n === null ? null : Number(n) })} /> },
        { title: '來源', dataIndex: 'source', width: 90, render: s => <ExcelRefTag link={s} /> },
        { title: '備註', dataIndex: 'note', render: t => <Text type="secondary" style={{ fontSize: 12 }}>{t ?? ''}</Text> },
      ]} />
    </Card>
  )
}
