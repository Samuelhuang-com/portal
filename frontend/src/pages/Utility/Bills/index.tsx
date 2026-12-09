/**
 * 商場與飯店水電管理 › 帳單與外部資料（SPEC §4.3）
 * TAB：台電帳單（七段時間電價）／台水帳單／營業與其他資料（充電樁每日電量已移至抄表工作台）
 * 每個欄位右側顯示來源（Excel 儲存格或 Portal 輸入）；所有修改寫入稽核紀錄。
 */
import { createContext, useContext, useEffect, useState, type CSSProperties, type HTMLAttributes } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Alert, Button, Card, Descriptions, Input, InputNumber, Modal, Space, Table, Tabs, Tag, Typography, message } from 'antd'
import { MenuOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import {
  DndContext, closestCenter, PointerSensor, useSensor, useSensors, type DragEndEvent, type DraggableSyntheticListeners,
} from '@dnd-kit/core'
import { SortableContext, useSortable, verticalListSortingStrategy, arrayMove } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  addInputItem, errMsg, fetchBill, fetchInputs, reorderInputItems, renameInputItem, saveBill, saveInputs, type BillResp, type InputsResp,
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

// 拖曳排序用：把把手的 listeners 透過 context 傳給表格的第一欄
const DragListenersCtx = createContext<DraggableSyntheticListeners>(undefined)
const isOverrideKey = (k: string) => k.startsWith('tenant_fee_override:')

function SortableBodyRow(props: HTMLAttributes<HTMLTableRowElement> & { 'data-row-key': string }) {
  const id = props['data-row-key']
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id, disabled: isOverrideKey(id) })
  const style: CSSProperties = {
    ...props.style,
    transform: CSS.Translate.toString(transform),
    transition,
    ...(isDragging ? { position: 'relative', zIndex: 9999, background: '#e6f4ff' } : {}),
  }
  return (
    <DragListenersCtx.Provider value={listeners}>
      <tr {...props} {...attributes} ref={setNodeRef} style={style} />
    </DragListenersCtx.Provider>
  )
}

function DragHandle() {
  const listeners = useContext(DragListenersCtx)
  return (
    <span {...listeners} title="拖拉調整順序" style={{ cursor: 'grab', color: '#bbb', fontSize: 16, lineHeight: 1 }}>
      <MenuOutlined />
    </span>
  )
}

function InputsForm({ period }: { period: string }) {
  const [r, setR] = useState<InputsResp | null>(null)
  const [vals, setVals] = useState<Record<string, number | null>>({})
  const [addOpen, setAddOpen] = useState(false)
  const [addLabel, setAddLabel] = useState('')
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))
  const load = () => fetchInputs(period).then(x => { setR(x); setVals({}) }).catch(e => message.error(errMsg(e, '讀取失敗')))
  // 更名、排序、新增後只重新抓項目，不清掉尚未存檔的數值
  const refresh = () => fetchInputs(period).then(x => setR(x)).catch(e => message.error(errMsg(e, '重新讀取失敗')))
  useEffect(() => { load() }, [period]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!r) return <Card loading />
  const rows = [...r.fields, ...r.overrides]
  const onDragEnd = async (e: DragEndEvent) => {
    const { active, over } = e
    if (!over || active.id === over.id) return
    const keys = r.fields.map(x => x.key)
    const next = arrayMove(keys, keys.indexOf(String(active.id)), keys.indexOf(String(over.id)))
    try { await reorderInputItems(next); await refresh() }
    catch (err) { message.error(errMsg(err, '排序存檔失敗')) }
  }
  const rename = async (key: string, next: string, prev: string) => {
    const t = next.trim()
    if (!t || t === prev) return
    try { await renameInputItem(key, t); await refresh(); message.success('已更名') }
    catch (err) { message.error(errMsg(err, '更名失敗')) }
  }
  const addItem = async () => {
    const t = addLabel.trim()
    if (!t) { message.warning('請輸入項目名稱'); return }
    try { await addInputItem(t); setAddOpen(false); setAddLabel(''); await refresh(); message.success('已新增項目') }
    catch (err) { message.error(errMsg(err, '新增失敗')) }
  }
  const save = async () => {
    try { const x = await saveInputs(period, Object.entries(vals).map(([key, value]) => ({ key, value }))); setR(x); setVals({}); message.success('已存檔') }
    catch (e) { message.error(errMsg(e, '存檔失敗')) }
  }
  return (
    <Card size="small" title="營業資料、人工值與覆寫"
      extra={<Space>
        <Button icon={<PlusOutlined />} onClick={() => setAddOpen(true)}>新增項目</Button>
        {!r.closed && <Button type="primary" icon={<SaveOutlined />} disabled={!Object.keys(vals).length} onClick={save}>存檔</Button>}
      </Space>}>
      <Alert type="info" showIcon style={{ marginBottom: 8 }} message="「人工覆寫」與「人工金額」會直接取代系統計算值，請在備註寫明依據；確認算法後可清空改回系統值。項目名稱與順序為全站共用。" />
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={r.fields.map(x => x.key)} strategy={verticalListSortingStrategy}>
          <Table size="small" rowKey="key" pagination={false} dataSource={rows} components={{ body: { row: SortableBodyRow } }} columns={[
            { title: '排序', key: 'move', width: 56, align: 'center', render: (_, x) => isOverrideKey(x.key) ? null : <DragHandle /> },
            { title: '項目', dataIndex: 'label', render: (t, x) => <div>
                {isOverrideKey(x.key) ? t : <Text editable={{ tooltip: '編輯名稱', onChange: v => rename(x.key, v, t) }}>{t}</Text>}
                {x.is_custom && <Tag color="blue" style={{ marginLeft: 6 }}>自訂</Tag>}
                <div><Text type="secondary" style={{ fontSize: 11 }}>{x.key}</Text></div>
              </div> },
            { title: '數值', dataIndex: 'value', width: 180, render: (v, x) => <InputNumber disabled={r.closed} style={{ width: '100%' }}
                value={x.key in vals ? vals[x.key] : v} onChange={n => setVals({ ...vals, [x.key]: n === null ? null : Number(n) })} /> },
            { title: '來源', dataIndex: 'source', width: 90, render: s => <ExcelRefTag link={s} /> },
            { title: '備註', dataIndex: 'note', render: t => <Text type="secondary" style={{ fontSize: 12 }}>{t ?? ''}</Text> },
          ]} />
        </SortableContext>
      </DndContext>
      <Modal title="新增項目" open={addOpen} onOk={addItem} onCancel={() => { setAddOpen(false); setAddLabel('') }} okText="新增" cancelText="取消" destroyOnClose>
        <Input autoFocus maxLength={120} placeholder="項目名稱" value={addLabel} onChange={e => setAddLabel(e.target.value)} onPressEnter={addItem} />
      </Modal>
    </Card>
  )
}
