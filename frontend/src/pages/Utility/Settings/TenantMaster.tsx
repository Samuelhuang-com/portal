/**
 * 主檔設定 › 專櫃主檔（2026-11-30 18:20；單價版本＋歷史 2026-11-30 18:32）
 * 新增專櫃：建立 MGL／MEL（與水錶），自生效月份起有效；夏季／非夏季單價手動輸入。
 * 編輯：名稱；單價版本（改價＝新增生效月份的版本，既有版本與已月結月份不動）；歷史（版本與異動紀錄）。
 * 停用：設定最後有效月份，不刪除；停用月份以前的月表仍會顯示。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Checkbox, DatePicker, Drawer, Form, Input, InputNumber, Modal, Space, Table, Tabs, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { EditOutlined, MenuOutlined, PlusOutlined, RedoOutlined, SaveOutlined, StopOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import {
  addTenantMeters, createTenant, errMsg, fetchTenantHistory, fetchTenants, reorderTenants, setTenantStatus, updateTenant,
  type TenantChange, type TenantCreateBody, type TenantGroup, type TenantHistory, type TenantPriceVersion,
} from '@/api/utility'

const { Text } = Typography

interface FormValues {
  tenant_code: string; brand_name?: string; period: dayjs.Dayjs
  has_mgl: boolean; has_mel: boolean; has_water: boolean
  price_summer?: number | null; price_nonsummer?: number | null; water_price?: number | null
}
interface PriceForm { effective: dayjs.Dayjs; price_summer?: number | null; price_nonsummer?: number | null; water_price?: number | null }

const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : String(v))

export default function TenantMaster({ period }: { period: string }) {
  const [rows, setRows] = useState<TenantGroup[]>([])
  const [loading, setLoading] = useState(false)
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [form] = Form.useForm<FormValues>()
  const [editing, setEditing] = useState<TenantGroup | null>(null)
  const [hist, setHist] = useState<TenantHistory | null>(null)
  const [brandDraft, setBrandDraft] = useState('')
  const [priceForm] = Form.useForm<PriceForm>()
  const [busy, setBusy] = useState(false)
  const [meterForm] = Form.useForm<{ kinds: string[]; period: dayjs.Dayjs; price_summer?: number | null; price_nonsummer?: number | null; water_price?: number | null }>()
  const [draft, setDraft] = useState<TenantGroup[] | null>(null)   // 拖曳後的暫存順序，按「存儲順序」才送出
  const dragFrom = useRef<number | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    setDraft(null)
    fetchTenants().then(setRows).catch(e => message.error(errMsg(e, '讀取失敗'))).finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  const loadHistory = (code: string) => {
    setHist(null)
    fetchTenantHistory(code).then(setHist).catch(e => message.error(errMsg(e, '讀取歷史失敗')))
  }

  const openCreate = () => {
    form.resetFields()
    form.setFieldsValue({ period: dayjs(`${period}-01`), has_mgl: true, has_mel: true, has_water: false })
    setOpen(true)
  }

  const submit = async () => {
    const v = await form.validateFields()
    const body: TenantCreateBody = {
      tenant_code: v.tenant_code.trim(), brand_name: v.brand_name?.trim() || null, period: v.period.format('YYYY-MM'),
      has_mgl: !!v.has_mgl, has_mel: !!v.has_mel, has_water: !!v.has_water,
      price_summer: v.price_summer ?? null, price_nonsummer: v.price_nonsummer ?? null, water_price: v.water_price ?? null,
    }
    setSaving(true)
    try {
      await createTenant(body)
      message.success(`已新增專櫃 ${body.tenant_code}（自 ${body.period} 起）`)
      setOpen(false)
      load()
    } catch (e) { message.error(errMsg(e, '新增失敗')) } finally { setSaving(false) }
  }

  const stop = (t: TenantGroup) => Modal.confirm({
    title: `停用專櫃 ${t.tenant_code}？`,
    content: `最後有效月為 ${period}：${period} 以前的月表仍會顯示，之後的月份不再出現；已輸入的讀數不會刪除。`,
    okText: '停用', okType: 'danger', cancelText: '取消',
    onOk: () => setTenantStatus(t.tenant_code, period).then(() => { message.success('已停用'); load() })
      .catch(e => message.error(errMsg(e, '停用失敗'))),
  })

  const resume = (t: TenantGroup) => setTenantStatus(t.tenant_code, null)
    .then(() => { message.success('已啟用'); load() })
    .catch(e => message.error(errMsg(e, '啟用失敗')))

  const openEdit = (t: TenantGroup) => {
    setEditing(t)
    setBrandDraft(t.brand_name ?? '')
    const p = t.meters.find(m => m.kind === 'tenant_power')
    const w = t.meters.find(m => m.kind === 'tenant_water')
    priceForm.setFieldsValue({
      effective: dayjs(`${period}-01`), price_summer: p?.price_summer ?? null, price_nonsummer: p?.price_nonsummer ?? null,
      water_price: w?.price_summer ?? null,
    })
    meterForm.resetFields()
    meterForm.setFieldsValue({ period: dayjs(`${period}-01`), kinds: [] })
    loadHistory(t.tenant_code)
  }

  const addMeters = async () => {
    if (!editing) return
    const v = await meterForm.validateFields()
    setBusy(true)
    try {
      await addTenantMeters(editing.tenant_code, {
        kinds: v.kinds, period: v.period.format('YYYY-MM'),
        price_summer: v.price_summer ?? null, price_nonsummer: v.price_nonsummer ?? null, water_price: v.water_price ?? null,
      })
      message.success('已新增電錶')
      const code = editing.tenant_code
      const list = await fetchTenants()
      setRows(list)
      setEditing(list.find(x => x.tenant_code === code) ?? null)
      loadHistory(code)
      meterForm.resetFields()
      meterForm.setFieldsValue({ period: dayjs(`${period}-01`), kinds: [] })
    } catch (e) { message.error(errMsg(e, '新增電錶失敗')) } finally { setBusy(false) }
  }

  const saveBrand = async () => {
    if (!editing) return
    setBusy(true)
    try {
      await updateTenant(editing.tenant_code, { brand_name: brandDraft.trim() || null })
      message.success('已更新名稱')
      load(); loadHistory(editing.tenant_code)
    } catch (e) { message.error(errMsg(e, '更新失敗')) } finally { setBusy(false) }
  }

  const savePrice = async () => {
    if (!editing) return
    const v = await priceForm.validateFields()
    setBusy(true)
    try {
      await updateTenant(editing.tenant_code, {
        price: {
          effective_from: v.effective.format('YYYY-MM'), price_summer: v.price_summer ?? null,
          price_nonsummer: v.price_nonsummer ?? null, water_price: v.water_price ?? null,
        },
      })
      message.success(`已儲存單價版本（生效 ${v.effective.format('YYYY-MM')}）`)
      load(); loadHistory(editing.tenant_code)
    } catch (e) { message.error(errMsg(e, '儲存單價失敗')) } finally { setBusy(false) }
  }

  // 滑鼠拖曳調整順序（暫存）；按「存儲順序」才送出，月表依同一順序排列
  const saveOrder = () => {
    if (!draft) return
    setLoading(true)
    reorderTenants(draft.map(t => t.tenant_code))
      .then(() => { message.success('已存儲順序（月表同步）'); load() })
      .catch(e => { message.error(errMsg(e, '存儲順序失敗')); load() })
  }

  const columns: ColumnsType<TenantGroup> = [
    { title: '順序', key: 'ord', width: 60, render: () => <MenuOutlined style={{ cursor: 'move', color: '#999' }} /> },
    { title: '專櫃代碼', dataIndex: 'tenant_code', width: 110, render: v => <Text strong>{v}</Text> },
    { title: '名稱', dataIndex: 'brand_name', render: v => v || <Text type="secondary">（未命名）</Text> },
    { title: '電錶', key: 'm', width: 150, render: (_, t) => t.meters.map(m => <Tag key={m.id}>{m.suffix}</Tag>) },
    { title: '單價（夏／非夏；水）', key: 'p', width: 200, render: (_, t) => {
        const p = t.meters.find(m => m.kind === 'tenant_power')
        const w = t.meters.find(m => m.kind === 'tenant_water')
        return <span>{p ? `${p.price_summer}／${p.price_nonsummer}` : '—'}{w ? `；水 ${w.price_summer}` : ''}</span>
      } },
    { title: '生效', key: 'f', width: 110, render: (_, t) => t.active_from ?? '—' },
    { title: '狀態', key: 's', width: 130, render: (_, t) => (t.active_to
        ? <Tag>{t.active_to} 起停用</Tag> : <Tag color="success">使用中</Tag>) },
    { title: '', key: 'op', width: 240, render: (_, t) => (
        <Space>
          <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(t)}>編輯／歷史</Button>
          {t.active_to
            ? <Button size="small" icon={<RedoOutlined />} onClick={() => resume(t)}>啟用</Button>
            : <Button size="small" danger icon={<StopOutlined />} onClick={() => stop(t)}>停用</Button>}
        </Space>) },
  ]

  const versionColumns: ColumnsType<TenantPriceVersion> = [
    { title: '生效月份', dataIndex: 'effective_from', width: 110 },
    { title: '夏季', dataIndex: 'price_summer', align: 'right', render: num },
    { title: '非夏季', dataIndex: 'price_nonsummer', align: 'right', render: num },
    { title: '水費', dataIndex: 'water_price', align: 'right', render: num },
    { title: '更新者', key: 'u', render: (_, v) => <Text type="secondary" style={{ fontSize: 12 }}>{v.updated_by ?? '—'}<br />{String(v.updated_at ?? '').replace('T', ' ').slice(0, 16)}</Text> },
  ]

  const changeColumns: ColumnsType<TenantChange> = [
    { title: '時間', key: 'at', width: 140, render: (_, c) => <Text style={{ fontSize: 12 }}>{String(c.at ?? '').replace('T', ' ').slice(0, 16)}</Text> },
    { title: '對象', key: 'e', width: 170, render: (_, c) => <Text style={{ fontSize: 12 }}>{c.entity_id}{c.field ? `．${c.field}` : ''}</Text> },
    { title: '變更', key: 'v', render: (_, c) => <span style={{ fontSize: 12 }}>{c.old_value ?? '（無）'} → {c.new_value ?? '（無）'}{c.reason ? `　〔${c.reason}〕` : ''}</span> },
    { title: '使用者', dataIndex: 'user_name', width: 100, render: v => <Text type="secondary" style={{ fontSize: 12 }}>{v ?? '—'}</Text> },
  ]

  const hasPower = !!editing?.meters.some(m => m.kind === 'tenant_power')
  const hasWater = !!editing?.meters.some(m => m.kind === 'tenant_water')

  return (
    <div>
      <Space style={{ marginBottom: 12 }}>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新增專櫃</Button>
        {draft && <Button type="primary" icon={<SaveOutlined />} loading={loading} onClick={saveOrder}>存儲順序</Button>}
        {draft && <Button onClick={() => setDraft(null)}>放棄調整</Button>}
        <Text type="secondary" style={{ fontSize: 12 }}>
          同名群組（例如 3-03、3-04 都叫「牛瑯火鍋」）請各自新增；停用不刪除，過去月份仍會顯示；改價會新增生效月份的版本，不影響已月結月份。
        </Text>
      </Space>
      <Table<TenantGroup> size="small" bordered rowKey="tenant_code" loading={loading} dataSource={draft ?? rows} columns={columns}
        pagination={false}
        onRow={(_, index) => ({
          draggable: true,
          onDragStart: () => { dragFrom.current = index ?? null },
          onDragOver: e => e.preventDefault(),
          onDrop: e => {
            e.preventDefault()
            const from = dragFrom.current
            dragFrom.current = null
            if (from === null || index === undefined || from === index) return
            const base = [...(draft ?? rows)]
            const [item] = base.splice(from, 1)
            base.splice(index, 0, item)
            setDraft(base)
          },
          style: { cursor: 'move' },
        })} />

      <Modal title="新增專櫃" open={open} onCancel={() => setOpen(false)} onOk={submit} confirmLoading={saving}
        okText="新增" cancelText="取消" destroyOnClose width={560}>
        <Form form={form} layout="vertical">
          <Form.Item name="tenant_code" label="專櫃代碼（同 Excel A 欄，例：3-03）" rules={[{ required: true, message: '請輸入專櫃代碼' }]}>
            <Input maxLength={40} />
          </Form.Item>
          <Form.Item name="brand_name" label="名稱（群組同名即可）">
            <Input maxLength={120} />
          </Form.Item>
          <Form.Item name="period" label="生效月份" rules={[{ required: true, message: '請選生效月份' }]}>
            <DatePicker picker="month" allowClear={false} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="電錶">
            <Space>
              <Form.Item name="has_mgl" valuePropName="checked" noStyle><Checkbox>MGL</Checkbox></Form.Item>
              <Form.Item name="has_mel" valuePropName="checked" noStyle><Checkbox>MEL</Checkbox></Form.Item>
              <Form.Item name="has_water" valuePropName="checked" noStyle><Checkbox>水錶</Checkbox></Form.Item>
            </Space>
          </Form.Item>
          <Form.Item noStyle shouldUpdate>
            {() => {
              const v = form.getFieldsValue()
              const power = !!(v.has_mgl || v.has_mel)
              return (
                <>
                  {power && (
                    <Space size="large" align="start">
                      <Form.Item name="price_summer" label="夏季電費單價（手動輸入）" rules={[{ required: true, message: '請輸入' }]}>
                        <InputNumber min={0} step={0.01} style={{ width: 200 }} />
                      </Form.Item>
                      <Form.Item name="price_nonsummer" label="非夏季電費單價（手動輸入）" rules={[{ required: true, message: '請輸入' }]}>
                        <InputNumber min={0} step={0.01} style={{ width: 200 }} />
                      </Form.Item>
                    </Space>
                  )}
                  {v.has_water && (
                    <Form.Item name="water_price" label="水費單價" rules={[{ required: true, message: '請輸入' }]}>
                      <InputNumber min={0} step={0.01} style={{ width: 200 }} />
                    </Form.Item>
                  )}
                </>
              )
            }}
          </Form.Item>
        </Form>
      </Modal>

      <Drawer title={editing ? `專櫃 ${editing.tenant_code}` : ''} open={!!editing} onClose={() => setEditing(null)}
        width={760} destroyOnClose>
        {editing && (
          <Tabs items={[
            {
              key: 'base', label: '基本資料',
              children: (
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Text>名稱</Text>
                  <Space>
                    <Input value={brandDraft} maxLength={120} onChange={e => setBrandDraft(e.target.value)} style={{ width: 280 }} />
                    <Button type="primary" icon={<SaveOutlined />} loading={busy} onClick={saveBrand}>儲存名稱</Button>
                  </Space>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    同一專櫃代碼的所有電錶共用此名稱；群組同名的專櫃請各自修改。
                  </Text>
                  <Text>狀態：{editing.active_to ? `${editing.active_to} 起停用` : '使用中'}</Text>
                  <Text strong style={{ marginTop: 12 }}>新增電錶（既有專櫃補上 MGL／MEL／水，自生效月份起）</Text>
                  <Form form={meterForm} layout="vertical">
                    <Form.Item name="kinds" label="要新增的電錶">
                      <Checkbox.Group options={[
                        { label: 'MGL', value: 'MGL', disabled: editing.meters.some(m => m.kind === 'tenant_power' && m.suffix === 'MGL') },
                        { label: 'MEL', value: 'MEL', disabled: editing.meters.some(m => m.kind === 'tenant_power' && m.suffix === 'MEL') },
                        { label: '水', value: '水', disabled: editing.meters.some(m => m.kind === 'tenant_water') },
                      ]} />
                    </Form.Item>
                    <Form.Item name="period" label="生效月份" rules={[{ required: true, message: '請選生效月份' }]}>
                      <DatePicker picker="month" allowClear={false} style={{ width: 160 }} />
                    </Form.Item>
                    <Form.Item noStyle shouldUpdate>
                      {() => {
                        const ks: string[] = meterForm.getFieldValue('kinds') ?? []
                        const pw = ks.some(k => k === 'MGL' || k === 'MEL')
                        const wt = ks.includes('水')
                        return (
                          <Space size="large" align="start" wrap>
                            {pw && <>
                              <Form.Item name="price_summer" label="夏季電費單價" rules={[{ required: true, message: '請輸入' }]}>
                                <InputNumber min={0} step={0.01} style={{ width: 140 }} />
                              </Form.Item>
                              <Form.Item name="price_nonsummer" label="非夏季電費單價" rules={[{ required: true, message: '請輸入' }]}>
                                <InputNumber min={0} step={0.01} style={{ width: 140 }} />
                              </Form.Item>
                            </>}
                            {wt && (
                              <Form.Item name="water_price" label="水費單價" rules={[{ required: true, message: '請輸入' }]}>
                                <InputNumber min={0} step={0.01} style={{ width: 140 }} />
                              </Form.Item>
                            )}
                          </Space>
                        )
                      }}
                    </Form.Item>
                  </Form>
                  <Button type="primary" icon={<PlusOutlined />} loading={busy} onClick={addMeters}>新增電錶</Button>
                </Space>
              ),
            },
            {
              key: 'price', label: '單價版本',
              children: (
                <Space direction="vertical" style={{ width: '100%' }} size="middle">
                  <Table<TenantPriceVersion> size="small" bordered rowKey="id" pagination={false}
                    dataSource={hist?.versions ?? []} columns={versionColumns} loading={!hist} />
                  <Text strong>新增單價版本</Text>
                  <Form form={priceForm} layout="vertical">
                    <Space size="large" align="start" wrap>
                      <Form.Item name="effective" label="生效月份" rules={[{ required: true, message: '請選生效月份' }]}>
                        <DatePicker picker="month" allowClear={false} style={{ width: 160 }} />
                      </Form.Item>
                      {hasPower && (
                        <>
                          <Form.Item name="price_summer" label="夏季" rules={[{ required: true, message: '請輸入' }]}>
                            <InputNumber min={0} step={0.01} style={{ width: 140 }} />
                          </Form.Item>
                          <Form.Item name="price_nonsummer" label="非夏季" rules={[{ required: true, message: '請輸入' }]}>
                            <InputNumber min={0} step={0.01} style={{ width: 140 }} />
                          </Form.Item>
                        </>
                      )}
                      {hasWater && (
                        <Form.Item name="water_price" label="水費" rules={[{ required: true, message: '請輸入' }]}>
                          <InputNumber min={0} step={0.01} style={{ width: 140 }} />
                        </Form.Item>
                      )}
                    </Space>
                  </Form>
                  <Button type="primary" icon={<SaveOutlined />} loading={busy} onClick={savePrice}>儲存單價版本</Button>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    生效月份與同月份既有版本會被覆寫；已月結的月份不可選。
                  </Text>
                </Space>
              ),
            },
            {
              key: 'changes', label: '異動紀錄',
              children: (
                <Table<TenantChange> size="small" bordered rowKey={(c: TenantChange) => `${c.at}|${c.entity_id}|${c.field}|${c.new_value}`}
                  pagination={{ pageSize: 20 }} dataSource={hist?.changes ?? []} columns={changeColumns} loading={!hist} />
              ),
            },
          ]} />
        )}
      </Drawer>
    </div>
  )
}
