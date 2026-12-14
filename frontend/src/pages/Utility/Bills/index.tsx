/**
 * 商場與飯店水電管理 › 帳單與外部資料（SPEC §4.3）
 * TAB：台電帳單（七段時間電價）／台水帳單／營業與其他資料（充電樁每日電量已移至抄表工作台）
 * 每個欄位右側顯示來源（Excel 儲存格或 Portal 輸入）；所有修改寫入稽核紀錄。
 */
import { createContext, useContext, useEffect, useState, type CSSProperties, type HTMLAttributes } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Alert, Button, Card, Descriptions, Input, InputNumber, Modal, Popconfirm, Popover, Space, Table, Tabs, Tag, Typography, message } from 'antd'
import { DeleteOutlined, MenuOutlined, PlusOutlined, QuestionCircleOutlined, SaveOutlined } from '@ant-design/icons'
import {
  DndContext, closestCenter, PointerSensor, useSensor, useSensors, type DragEndEvent, type DraggableSyntheticListeners,
} from '@dnd-kit/core'
import { SortableContext, useSortable, verticalListSortingStrategy, arrayMove } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  addInputItem, deleteInputItem, deleteInputOverride, errMsg, fetchBill, fetchInputs, reorderInputItems, reorderInputOverrides, renameInputItem, saveBill, saveInputs, syncAvgTemp, type BillResp, type InputsResp,
} from '@/api/utility'
import { ExcelRefTag, UtilityHeader, fmt, useUtilityPeriod } from '../common'
import { checkBilledKwh, checkPowerBillAmount } from './billCheck'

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

/** 千分位顯示（整數部分）；輸入時允許不含逗號 */
const thousandsProps = {
  formatter: (v: string | number | null | undefined) => {
    if (v === null || v === undefined || v === '') return ''
    const [i, dec] = String(v).split('.')
    const int = i.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
    return dec !== undefined ? `${int}.${dec}` : int
  },
  parser: (v: string | undefined) => (v ?? '').replace(/,/g, ''),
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
  // 帳單金額驗算：流動電費依金額（Σ度數×單價）計算；儲存值已含正負號，直接相加
  const amt = type === 'power' ? checkPowerBillAmount({
    basic_fee: d.basic_fee, flow_fee: touFee, pf_adjust: d.pf_adjust, price_adjust: d.price_adjust,
    outage_deduct: d.outage_deduct, ebill_deduct: d.ebill_deduct, total_amount: d.total_amount,
  }) : null
  const amtMismatch = !!amt?.mismatch
  // 帳單金額唯讀；外框：不一致紅色、一致綠色、未輸入無外框
  const amtClass = 'bill-amount ' + (!amt || amt.entered === null ? '' : amt.mismatch ? 'bill-amount-mismatch' : 'bill-amount-ok')
  const kwhChk = type === 'power' ? checkBilledKwh(touKwh, d.mof_kwh) : null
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
              { title: '單價（元/度）', dataIndex: 'price', width: 150, render: (v, _, i) => b.tou_price_version ? <Text strong>{fmt(v, 2)}</Text> : <InputNumber {...thousandsProps} disabled={ro} value={v} step={0.01} style={{ width: '100%' }}
                  onChange={x => setD({ ...d, tou: tou.map((t, j) => j === i ? { ...t, price: x } : t) })} /> },
              { title: '度數', dataIndex: 'kwh', width: 150, render: (v, _, i) => <InputNumber {...thousandsProps} disabled={ro} value={v} min={0} style={{ width: '100%' }}
                  onChange={x => setD({ ...d, tou: tou.map((t, j) => j === i ? { ...t, kwh: x } : t) })} /> },
              { title: '金額', key: 'amt', width: 140, align: 'right', render: (_, r) => fmt((r.kwh ?? 0) * (r.price ?? 0), 2) },
            ]} />
          {d.mof_kwh != null && touKwh > 0 && (
            <Alert type={Math.abs(touKwh - d.mof_kwh) / touKwh > 0.03 ? 'warning' : 'success'} showIcon style={{ marginBottom: 12 }}
              message={<>計費度數 {fmt(touKwh)} 與 MOF 度數 {fmt(d.mof_kwh)} <span style={kwhChk?.mismatch ? redBoldStyle : undefined}>差 {fmt(touKwh - d.mof_kwh)}（{((touKwh - d.mof_kwh) / touKwh * 100).toFixed(2)}%）</span>；系統以「計費度數 ÷ MOF 度數」做第二次校正</>} />
          )}
        </>
      )}
      <Descriptions size="small" bordered column={{ xs: 1, md: 2 }}>
        {b.fields.map(f => (
          <Descriptions.Item key={f.key} label={f.key === 'total_amount' && amt ? <Space size={4}>{f.label}
              <Popover trigger={['hover', 'click']} overlayStyle={{ maxWidth: 420 }} title="帳單金額計算公式"
                content={<AmountFormulaPopover amt={amt} kwhChk={kwhChk} />}>
                <QuestionCircleOutlined style={{ color: '#1677ff', cursor: 'pointer' }} />
              </Popover>
            </Space> : f.label}>
            <Space>
              {f.key.startsWith('bill_') ? <Input disabled={ro} value={d[f.key] ?? ''} style={{ width: 140 }} onChange={e => setD({ ...d, [f.key]: e.target.value })} />
                : f.key === 'total_amount' && amt ? <span className={amtClass}>
                    <InputNumber {...thousandsProps} disabled value={d[f.key]} style={{ width: 160 }} />
                  </span>
                : <InputNumber {...thousandsProps} disabled={ro} value={d[f.key]} style={{ width: 160 }} onChange={x => setD({ ...d, [f.key]: x })} />}
              <ExcelRefTag link={b.sources[f.key]} />
            </Space>
          </Descriptions.Item>
        ))}
      </Descriptions>
    </Card>
  )
}

/** 帳單金額「計算公式」圖示的內容：公式、各項數值、計算值；差異超過容差時以紅色粗體說明 */
function AmountFormulaPopover({ amt, kwhChk }: { amt: ReturnType<typeof checkPowerBillAmount>; kwhChk: ReturnType<typeof checkBilledKwh> }) {
  return (
    <div style={{ fontSize: 13 }}>
      <div style={{ marginBottom: 6 }}>
        帳單金額 = 基本電費（含稅）+ 流動電費 + 功率因數調整費 + 電價調整金額 + 停電扣減 + 電子帳單扣減
      </div>
      <div style={{ fontSize: 12, color: '#666', marginBottom: 8 }}>
        扣減與調整值以負數儲存，直接相加；流動電費 = Σ（時段度數 × 單價）
      </div>
      {amt.components.map(c => (
        <div key={c.key} style={{ display: 'flex', justifyContent: 'space-between', gap: 16 }}>
          <span>{c.label}</span><span>{fmt(c.value, 2)}</span>
        </div>
      ))}
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 16, borderTop: '1px solid #f0f0f0', marginTop: 6, paddingTop: 6 }}>
        <Text strong>計算值</Text><Text strong>{fmt(amt.computed, 2)}</Text>
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 16 }}>
        <span>帳單金額（輸入值）</span><span>{amt.entered === null ? '尚未輸入' : fmt(amt.entered, 2)}</span>
      </div>
      {amt.mismatch && amt.diff !== null && (
        <div style={{ marginTop: 8, ...redBoldStyle }}>
          帳單金額與計算值不一致：差 {fmt(amt.diff, 2)} 元（容差 1 元）。帳單金額為唯讀，請核對台電帳單與各項數字（含正負號）。
        </div>
      )}
      {kwhChk?.mismatch && (
        <div style={{ marginTop: 8, ...redBoldStyle }}>
          計費度數 {fmt(kwhChk.billed)} 與 MOF 度數 {fmt(kwhChk.mof)} 不一致：差 {fmt(kwhChk.diff)} 度。
        </div>
      )}
    </div>
  )
}
const redBoldStyle = { color: '#cf1322', fontWeight: 700 } as const

// 拖曳排序用：把把手的 listeners 透過 context 傳給表格的第一欄
const DragListenersCtx = createContext<DraggableSyntheticListeners>(undefined)
const isOverrideKey = (k: string) => k.startsWith('tenant_fee_override:')

function SortableBodyRow(props: HTMLAttributes<HTMLTableRowElement> & { 'data-row-key': string }) {
  const id = props['data-row-key']
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id })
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
  const [syncing, setSyncing] = useState(false)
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
    const a = String(active.id), b = String(over.id)
    if (isOverrideKey(a) !== isOverrideKey(b)) return // 項目與人工金額不互換位置
    if (isOverrideKey(a)) {
      const okeys = r.overrides.map(x => x.key)
      try { const x = await reorderInputOverrides(period, arrayMove(okeys, okeys.indexOf(a), okeys.indexOf(b))); setR(x) }
      catch (err) { message.error(errMsg(err, '排序存檔失敗')) }
      return
    }
    const keys = r.fields.map(x => x.key)
    const next = arrayMove(keys, keys.indexOf(a), keys.indexOf(b))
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
  const delItem = async (key: string) => {
    try { const x = await deleteInputItem(period, key); setR(x); message.success('已刪除項目') }
    catch (err) { message.error(errMsg(err, '刪除失敗')) }
  }
  const delOverride = async (key: string) => {
    try { const x = await deleteInputOverride(period, key); setR(x); message.success('已刪除') }
    catch (err) { message.error(errMsg(err, '刪除失敗')) }
  }
  const syncTemp = async () => {
    setSyncing(true)
    try { const x = await syncAvgTemp(period); setR(x); message.success('已抓取臺北月均溫') }
    catch (e) { message.error(errMsg(e, '抓取失敗')) } finally { setSyncing(false) }
  }
  const save = async () => {
    try { const x = await saveInputs(period, Object.entries(vals).map(([key, value]) => ({ key, value }))); setR(x); setVals({}); message.success('已存檔') }
    catch (e) { message.error(errMsg(e, '存檔失敗')) }
  }
  return (
    <Card size="small" title="營業資料、人工值與覆寫"
      extra={<Space>
        <Button loading={syncing} onClick={syncTemp}>抓取臺北月均溫（CWA）</Button>
        <Button icon={<PlusOutlined />} onClick={() => setAddOpen(true)}>新增項目</Button>
        {!r.closed && <Button type="primary" icon={<SaveOutlined />} disabled={!Object.keys(vals).length} onClick={save}>存檔</Button>}
      </Space>}>
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={rows.map(x => x.key)} strategy={verticalListSortingStrategy}>
          <Table size="small" rowKey="key" pagination={false} dataSource={rows} components={{ body: { row: SortableBodyRow } }} columns={[
            { title: '排序', key: 'move', width: 56, align: 'center', render: () => <DragHandle /> },
            { title: '項目', dataIndex: 'label', render: (t, x) => <div>
                {isOverrideKey(x.key) ? t : <Text editable={{ tooltip: '編輯名稱', onChange: v => rename(x.key, v, t) }}>{t}</Text>}
                {x.is_custom && <Tag color="blue" style={{ marginLeft: 6 }}>自訂</Tag>}
                <div><Text type="secondary" style={{ fontSize: 11 }}>{x.key}</Text></div>
              </div> },
            { title: '數值', dataIndex: 'value', width: 180, render: (v, x) => x.key === 'avg_temp'
                ? <span className="readonly-value"><InputNumber {...thousandsProps} disabled style={{ width: '100%' }} value={v} /></span>
                : <div>
                  <InputNumber {...thousandsProps} disabled={r.closed} style={{ width: '100%' }}
                    value={x.key in vals ? vals[x.key] : v} onChange={n => setVals({ ...vals, [x.key]: n === null ? null : Number(n) })} />
                  {x.auto_value != null && <div style={{ fontSize: 12, marginTop: 4 }}>
                    <Text type="secondary">系統計算：{x.auto_value.toLocaleString('zh-TW')}</Text>
                    <Button size="small" type="link" disabled={r.closed} onClick={() => setVals({ ...vals, [x.key]: x.auto_value ?? null })}>帶入</Button>
                  </div>}
                </div> },
            { title: '來源', dataIndex: 'source', width: 90, render: s => <ExcelRefTag link={s} /> },
            { title: '備註', dataIndex: 'note', render: t => <Text type="secondary" style={{ fontSize: 12 }}>{t ?? ''}</Text> },
            { title: '刪除', key: 'del', width: 64, align: 'center', render: (_, x) => {
                const onDel = isOverrideKey(x.key) ? () => delOverride(x.key) : x.is_custom ? () => delItem(x.key) : null
                if (!onDel) return null
                const tip = isOverrideKey(x.key) ? '刪除此人工金額？' : '刪除此自訂項目（所有月份的數值一併刪除）？'
                return <Popconfirm title={tip} okText="刪除" cancelText="取消" disabled={r.closed} onConfirm={onDel}>
                  <Button danger type="text" size="small" icon={<DeleteOutlined />} disabled={r.closed} title={r.closed ? '本月已月結，不可刪除' : '刪除'} />
                </Popconfirm>
              } },
          ]} />
        </SortableContext>
      </DndContext>
      <Modal title="新增項目" open={addOpen} onOk={addItem} onCancel={() => { setAddOpen(false); setAddLabel('') }} okText="新增" cancelText="取消" destroyOnClose>
        <Input autoFocus maxLength={120} placeholder="項目名稱" value={addLabel} onChange={e => setAddLabel(e.target.value)} onPressEnter={addItem} />
      </Modal>
    </Card>
  )
}
