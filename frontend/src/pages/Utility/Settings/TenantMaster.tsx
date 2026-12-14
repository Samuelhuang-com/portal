/**
 * 主檔設定 › 專櫃電主檔／專櫃水主檔（2026-12-01 由「專櫃主檔」拆分）
 * 專櫃電：MGL／MEL 電錶與夏季／非夏季單價（生效月份，同月覆寫）。
 * 專櫃水：水錶與水費單價，生效日到年月日；計費依該期期末抄表日取單價。
 * 同一專櫃代碼可同時有電與水；專櫃水頁新增專櫃＝僅水的專櫃，既有專櫃補水錶請在編輯中新增。
 * 編輯：名稱；單價版本；異動紀錄。停用：設定最後有效月份，不刪除；停用月份以前的月表仍會顯示。
 */
import { thousandsProps } from '../common'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Checkbox, DatePicker, Drawer, Form, Input, InputNumber, Modal, Popconfirm, Space, Table, Tabs, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { DeleteOutlined, EditOutlined, MenuOutlined, PlusOutlined, RedoOutlined, SaveOutlined, StopOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import {
  addTenantMeters, createTenant, deleteTenant, deleteTenantMeter, errMsg, fetchTenantHistory, fetchTenants, renameTenantCode, reorderTenants, saveTenantMeterEffective, saveTenantWaterPrice,
  setTenantStatus, updateTenant,
  type TenantChange, type TenantCreateBody, type TenantGroup, type TenantHistory, type TenantMeterInfo, type TenantNameVersion,
  type TenantPriceVersion, type TenantWaterVersion,
} from '@/api/utility'

const { Text } = Typography

export type TenantKind = 'power' | 'water'
const METER_KIND: Record<TenantKind, string> = { power: 'tenant_power', water: 'tenant_water' }
const LABEL: Record<TenantKind, string> = { power: '專櫃電', water: '專櫃水' }

interface CreateForm {
  tenant_code: string; brand_name?: string; period: dayjs.Dayjs
  has_mgl?: boolean; has_mel?: boolean
  price_summer?: number | null; price_nonsummer?: number | null
  water_price?: number | null; water_effective?: dayjs.Dayjs | null
}
interface MeterForm {
  kinds: string[]; period: dayjs.Dayjs
  price_summer?: number | null; price_nonsummer?: number | null
  water_price?: number | null; water_effective?: dayjs.Dayjs | null
}
interface PriceForm { effective: dayjs.Dayjs; price_summer?: number | null; price_nonsummer?: number | null; water_price?: number | null }

// 名稱依生效月份：desc 為新→舊；某月份適用的名稱＝生效月份不晚於該月的最近版本，早於第一筆者沿用最早版本
function nameAtPeriod(desc: TenantNameVersion[], p: string): string | null | undefined {
  if (!desc.length) return undefined
  const hit = desc.find(v => v.effective_from <= p)
  return (hit ?? desc[desc.length - 1]).brand_name
}

const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : String(v))
const stamp = (v: string | null | undefined) => String(v ?? '').replace('T', ' ').slice(0, 16)

export default function TenantMaster({ period, kind }: { period: string; kind: TenantKind }) {
  const isWater = kind === 'water'
  const meterKind = METER_KIND[kind]
  const [rows, setRows] = useState<TenantGroup[]>([])
  const [loading, setLoading] = useState(false)
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [form] = Form.useForm<CreateForm>()
  const [editing, setEditing] = useState<TenantGroup | null>(null)
  const [hist, setHist] = useState<TenantHistory | null>(null)
  const [brandDraft, setBrandDraft] = useState('')
  const [codeDraft, setCodeDraft] = useState('')
  const [viewPeriod, setViewPeriod] = useState(period)            // 基本資料的時間軸：檢視／編輯的月份
  const [meterEff, setMeterEff] = useState<Record<number, string>>({})   // 電錶生效月份的暫存修改
  const [priceForm] = Form.useForm<PriceForm>()
  const [busy, setBusy] = useState(false)
  const [meterForm] = Form.useForm<MeterForm>()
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

  // 專櫃電／專櫃水分開管理：兩頁都列出全部專櫃，缺少本頁電錶種類的專櫃（例如僅有水錶）可在編輯抽屜新增電錶；排序為全部專櫃的同一順序（月表與兩頁共用）
  const full = draft ?? rows
  const visible = full

  const openCreate = () => {
    form.resetFields()
    form.setFieldsValue({
      period: dayjs(`${period}-01`), has_mgl: true, has_mel: true,
      water_effective: dayjs(`${period}-01`),
    })
    setOpen(true)
  }

  const submit = async () => {
    const v = await form.validateFields()
    const body: TenantCreateBody = isWater
      ? {
        tenant_code: v.tenant_code.trim(), brand_name: v.brand_name?.trim() || null, period: v.period.format('YYYY-MM'),
        has_mgl: false, has_mel: false, has_water: true,
        price_summer: null, price_nonsummer: null, water_price: v.water_price ?? null,
        water_effective_date: v.water_effective ? v.water_effective.format('YYYY-MM-DD') : null,
      }
      : {
        tenant_code: v.tenant_code.trim(), brand_name: v.brand_name?.trim() || null, period: v.period.format('YYYY-MM'),
        has_mgl: !!v.has_mgl, has_mel: !!v.has_mel, has_water: false,
        price_summer: v.price_summer ?? null, price_nonsummer: v.price_nonsummer ?? null, water_price: null,
      }
    setSaving(true)
    try {
      await createTenant(body)
      message.success(`已新增${LABEL[kind]}專櫃 ${body.tenant_code}（自 ${body.period} 起）`)
      setOpen(false)
      load()
    } catch (e) { message.error(errMsg(e, '新增失敗')) } finally { setSaving(false) }
  }

  // 刪除整個專櫃（2026-12-09 裁示）：電與水的電錶、未結帳讀數、單價與名稱版本一併刪除；已月結讀數不可刪，請改用停用
  const removeTenant = async (t: TenantGroup) => {
    setBusy(true)
    try {
      const res = await deleteTenant(t.tenant_code)
      message.success(`已刪除專櫃 ${t.tenant_code}（${res.deleted_meters} 支電錶${res.deleted_readings ? `，連同 ${res.deleted_readings} 筆未結帳讀數` : ''}）`)
      if (editing?.tenant_code === t.tenant_code) setEditing(null)
      load()
    } catch (e) { message.error(errMsg(e, '刪除失敗')) } finally { setBusy(false) }
  }

  const stop = (t: TenantGroup) => Modal.confirm({
    title: `停用專櫃 ${t.tenant_code}？`,
    content: `最後有效月為 ${period}：${period} 以前的月表仍會顯示，之後的月份不再出現；已輸入的讀數不會刪除。停用會同時停用此專櫃的電與水。`,
    okText: '停用', okType: 'danger', cancelText: '取消',
    onOk: () => setTenantStatus(t.tenant_code, period).then(() => { message.success('已停用'); load() })
      .catch(e => message.error(errMsg(e, '停用失敗'))),
  })

  const resume = (t: TenantGroup) => setTenantStatus(t.tenant_code, null)
    .then(() => { message.success('已啟用'); load() })
    .catch(e => message.error(errMsg(e, '啟用失敗')))

  const refreshEditing = async (code: string) => {
    const list = await fetchTenants()
    setRows(list)
    setEditing(list.find(x => x.tenant_code === code) ?? null)
  }

  // 切換月份（時間軸）或歷史載入後，名稱輸入框顯示該月份適用的名稱
  useEffect(() => {
    if (hist) setBrandDraft(nameAtPeriod(hist.name_versions, viewPeriod) ?? '')
  }, [hist, viewPeriod])

  const openEdit = (t: TenantGroup) => {
    setEditing(t)
    setViewPeriod(period)
    setMeterEff({})
    setBrandDraft(t.brand_name ?? '')
    const p = t.meters.find(m => m.kind === 'tenant_power')
    const w = t.meters.find(m => m.kind === 'tenant_water')
    priceForm.resetFields()
    priceForm.setFieldsValue({
      effective: dayjs(`${period}-01`),
      price_summer: p?.price_summer ?? null, price_nonsummer: p?.price_nonsummer ?? null,
      water_price: w?.price_summer ?? null,
    })
    meterForm.resetFields()
    meterForm.setFieldsValue({ period: dayjs(`${period}-01`), kinds: [], water_effective: dayjs(`${period}-01`) })
    loadHistory(t.tenant_code)
  }

  const renameCode = () => {
    if (!editing) return
    const from = editing.tenant_code
    const next = codeDraft.trim()
    Modal.confirm({
      title: `變更專櫃代碼 ${from} → ${next}？`,
      content: '會同步更新電錶代碼、名稱與單價版本；已月結快照與舊稽核紀錄保留舊代碼。',
      okText: '變更', okButtonProps: { danger: true }, cancelText: '取消',
      onOk: async () => {
        setBusy(true)
        try {
          const res = await renameTenantCode(from, next)
          message.success(`已將專櫃代碼 ${from} 變更為 ${res.tenant_code}（${res.meters} 支電錶）`)
          setCodeDraft('')
          await load()
          await refreshEditing(res.tenant_code)
          loadHistory(res.tenant_code)
        } catch (e) { message.error(errMsg(e, '變更專櫃代碼失敗')) } finally { setBusy(false) }
      },
    })
  }

  const removeMeter = async (m: TenantMeterInfo) => {
    if (!editing) return
    setBusy(true)
    try {
      const res = await deleteTenantMeter(editing.tenant_code, m.id)
      message.success(`已刪除電錶 ${m.code}${res.deleted_readings ? `（連同 ${res.deleted_readings} 筆未結帳讀數）` : ''}`)
      const code = editing.tenant_code
      await refreshEditing(code)
      loadHistory(code)
    } catch (e) { message.error(errMsg(e, '刪除電錶失敗')) } finally { setBusy(false) }
  }

  const addMeters = async () => {
    if (!editing) return
    const v = await meterForm.validateFields()
    setBusy(true)
    try {
      await addTenantMeters(editing.tenant_code, {
        kinds: v.kinds, period: v.period.format('YYYY-MM'),
        price_summer: v.price_summer ?? null, price_nonsummer: v.price_nonsummer ?? null, water_price: v.water_price ?? null,
        water_effective_date: v.water_effective ? v.water_effective.format('YYYY-MM-DD') : null,
      })
      message.success('已新增電錶')
      const code = editing.tenant_code
      await refreshEditing(code)
      loadHistory(code)
      meterForm.resetFields()
      meterForm.setFieldsValue({ period: dayjs(`${period}-01`), kinds: [], water_effective: dayjs(`${period}-01`) })
    } catch (e) { message.error(errMsg(e, '新增電錶失敗')) } finally { setBusy(false) }
  }

  const saveBrand = async () => {
    if (!editing) return
    setBusy(true)
    try {
      await updateTenant(editing.tenant_code, { brand_name: brandDraft.trim() || null, effective_from: viewPeriod })
      message.success(`已更新名稱（${viewPeriod} 起適用）`)
      await refreshEditing(editing.tenant_code)
      loadHistory(editing.tenant_code)
    } catch (e) { message.error(errMsg(e, '更新失敗')) } finally { setBusy(false) }
  }

  const saveMeterEffective = async (m: TenantMeterInfo) => {
    if (!editing || !meterEff[m.id]) return
    setBusy(true)
    try {
      await saveTenantMeterEffective(editing.tenant_code, m.id, meterEff[m.id])
      message.success(`已儲存 ${m.code} 生效月份（${meterEff[m.id]}），抄表工作台同步`)
      setMeterEff(prev => { const next = { ...prev }; delete next[m.id]; return next })
      await refreshEditing(editing.tenant_code)
      loadHistory(editing.tenant_code)
    } catch (e) { message.error(errMsg(e, '儲存生效月份失敗')) } finally { setBusy(false) }
  }

  const savePrice = async () => {
    if (!editing) return
    const v = await priceForm.validateFields()
    setBusy(true)
    try {
      if (isWater) {
        await saveTenantWaterPrice(editing.tenant_code, {
          effective_date: v.effective.format('YYYY-MM-DD'), water_price: v.water_price ?? 0,
        })
        message.success(`已儲存水費單價（生效 ${v.effective.format('YYYY-MM-DD')}）`)
      } else {
        await updateTenant(editing.tenant_code, {
          price: {
            effective_from: v.effective.format('YYYY-MM'), price_summer: v.price_summer ?? null,
            price_nonsummer: v.price_nonsummer ?? null,
          },
        })
        message.success(`已儲存電費單價版本（生效 ${v.effective.format('YYYY-MM')}）`)
      }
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
    { title: '電錶', key: 'm', width: 150, render: (_, t) => t.meters.filter(m => m.kind === meterKind).map(m => <Tag key={m.id}>{m.suffix}</Tag>).concat(t.meters.some(m => m.kind === meterKind) ? [] : [<Text key="none" type="secondary">—</Text>]) },
    { title: isWater ? '水費單價（目前）' : '單價（夏／非夏）', key: 'p', width: 200, render: (_, t) => {
        if (isWater) {
          const w = t.meters.find(m => m.kind === 'tenant_water')
          return <span>{w ? `水 ${num(w.price_summer)}` : '—'}</span>
        }
        const p = t.meters.find(m => m.kind === 'tenant_power')
        return <span>{p ? `${num(p.price_summer)}／${num(p.price_nonsummer)}` : '—'}</span>
      } },
    { title: '生效', key: 'f', width: 110, render: (_, t) => t.active_from ?? '—' },
    { title: '狀態', key: 's', width: 130, render: (_, t) => (t.active_to
        ? <Tag>{t.active_to} 起停用</Tag> : <Tag color="success">使用中</Tag>) },
    { title: '', key: 'op', width: 300, render: (_, t) => {
        return (
        <Space>
          <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(t)}>編輯／歷史</Button>
          {t.active_to
            ? <Button size="small" icon={<RedoOutlined />} onClick={() => resume(t)}>啟用</Button>
            : <Button size="small" danger icon={<StopOutlined />} onClick={() => stop(t)}>停用</Button>}
          <Popconfirm title={`刪除專櫃 ${t.tenant_code}？`}
            description={`會刪除此專櫃的所有電錶（${t.meters.map(m => m.code).join('、') || '無'}）、名稱與電／水單價版本；未結帳月份的讀數一併刪除，已月結月份有讀數者不可刪除（請改用停用）。`}
            okText="刪除" okButtonProps={{ danger: true }} cancelText="取消" onConfirm={() => removeTenant(t)} disabled={busy}>
            <Button size="small" danger icon={<DeleteOutlined />} disabled={busy} aria-label="刪除專櫃" />
          </Popconfirm>
        </Space>) } },
  ]

  const powerVersionColumns: ColumnsType<TenantPriceVersion> = [
    { title: '生效月份', dataIndex: 'effective_from', width: 110 },
    { title: '夏季', dataIndex: 'price_summer', align: 'right', render: num },
    { title: '非夏季', dataIndex: 'price_nonsummer', align: 'right', render: num },
    { title: '更新者', key: 'u', render: (_, v) => <Text type="secondary" style={{ fontSize: 12 }}>{v.updated_by ?? '—'}<br />{stamp(v.updated_at)}</Text> },
  ]
  const waterVersionColumns: ColumnsType<TenantWaterVersion> = [
    { title: '生效日', dataIndex: 'effective_date', width: 130 },
    { title: '水費單價', dataIndex: 'water_price', align: 'right', render: num },
    { title: '更新者', key: 'u', render: (_, v) => <Text type="secondary" style={{ fontSize: 12 }}>{v.updated_by ?? '—'}<br />{stamp(v.updated_at)}</Text> },
  ]

  const changeColumns: ColumnsType<TenantChange> = [
    { title: '時間', key: 'at', width: 140, render: (_, c) => <Text style={{ fontSize: 12 }}>{stamp(c.at)}</Text> },
    { title: '對象', key: 'e', width: 170, render: (_, c) => <Text style={{ fontSize: 12 }}>{c.entity_id}{c.field ? `．${c.field}` : ''}</Text> },
    { title: '變更', key: 'v', render: (_, c) => <span style={{ fontSize: 12 }}>{c.old_value ?? '（無）'} → {c.new_value ?? '（無）'}{c.reason ? `　〔${c.reason}〕` : ''}</span> },
    { title: '使用者', dataIndex: 'user_name', width: 100, render: v => <Text type="secondary" style={{ fontSize: 12 }}>{v ?? '—'}</Text> },
  ]

  const hasMeter = !!editing?.meters.some(m => m.kind === meterKind)

  return (
    <div>
      <Space style={{ marginBottom: 12 }}>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>{isWater ? '新增專櫃（水）' : '新增專櫃（電）'}</Button>
        {draft && <Button type="primary" icon={<SaveOutlined />} loading={loading} onClick={saveOrder}>存儲順序</Button>}
        {draft && <Button onClick={() => setDraft(null)}>放棄調整</Button>}
        <Text type="secondary" style={{ fontSize: 12 }}>
          同名群組（例如 3-03、3-04 都叫「牛瑯火鍋」）請各自新增；停用不刪除，過去月份仍會顯示；
          {isWater ? '改水費單價會新增生效日的版本，計費依期末抄表日取單價。' : '改電費單價會新增生效月份的版本，不影響已月結月份。'}
        </Text>
      </Space>
      <Table<TenantGroup> size="small" bordered rowKey="tenant_code" loading={loading} dataSource={visible} columns={columns}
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
            // 以代碼對應回全部專櫃的順序，隱藏的另一種專櫃維持相對位置
            const fromCode = visible[from]?.tenant_code
            const toCode = visible[index]?.tenant_code
            if (!fromCode || !toCode) return
            const base = [...full]
            const fi = base.findIndex(t => t.tenant_code === fromCode)
            const [item] = base.splice(fi, 1)
            base.splice(base.findIndex(t => t.tenant_code === toCode), 0, item)
            setDraft(base)
          },
          style: { cursor: 'move' },
        })} />

      <Modal title={`新增${LABEL[kind]}專櫃`} open={open} onCancel={() => setOpen(false)} onOk={submit} confirmLoading={saving}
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
          {isWater ? (
            <Space size="large" align="start" wrap>
              <Form.Item name="water_effective" label="水費生效日" rules={[{ required: true, message: '請選生效日' }]}>
                <DatePicker allowClear={false} style={{ width: 170 }} />
              </Form.Item>
              <Form.Item name="water_price" label="水費單價（手動輸入）" rules={[{ required: true, message: '請輸入' }]}>
                <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 200 }} />
              </Form.Item>
            </Space>
          ) : (
            <>
              <Form.Item label="電錶">
                <Space>
                  <Form.Item name="has_mgl" valuePropName="checked" noStyle><Checkbox>MGL</Checkbox></Form.Item>
                  <Form.Item name="has_mel" valuePropName="checked" noStyle><Checkbox>MEL</Checkbox></Form.Item>
                </Space>
              </Form.Item>
              <Space size="large" align="start">
                <Form.Item name="price_summer" label="夏季電費單價（手動輸入）" rules={[{ required: true, message: '請輸入' }]}>
                  <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 200 }} />
                </Form.Item>
                <Form.Item name="price_nonsummer" label="非夏季電費單價（手動輸入）" rules={[{ required: true, message: '請輸入' }]}>
                  <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 200 }} />
                </Form.Item>
              </Space>
            </>
          )}
        </Form>
      </Modal>

      <Drawer title={editing ? `專櫃 ${editing.tenant_code}（${LABEL[kind]}）` : ''} open={!!editing} onClose={() => setEditing(null)}
        width={760} destroyOnClose>
        {editing && (
          <Tabs items={[
            {
              key: 'base', label: '基本資料',
              children: (() => {
                const nameVersions = hist?.name_versions ?? []
                const lockedView = !!hist?.last_closed && viewPeriod <= hist.last_closed
                const meterRows = hist?.meters ?? []
                return (
                  <Space direction="vertical" style={{ width: '100%' }} size="middle">
                    <Space wrap>
                      <Text strong>檢視／編輯月份（時間軸）</Text>
                      <DatePicker picker="month" allowClear={false} value={dayjs(`${viewPeriod}-01`)}
                        onChange={d => { if (d) setViewPeriod(d.format('YYYY-MM')) }} />
                      {lockedView
                        ? <Tag>{viewPeriod} 已月結，鎖定不可調整</Tag>
                        : <Tag color="processing">可調整：變更自 {viewPeriod} 起生效</Tag>}
                    </Space>
                    <Text>名稱（{viewPeriod} 起適用）</Text>
                    <Space>
                      <Input value={brandDraft} maxLength={120} disabled={lockedView}
                        onChange={e => setBrandDraft(e.target.value)} style={{ width: 280 }} />
                      <Button type="primary" icon={<SaveOutlined />} loading={busy} disabled={lockedView} onClick={saveBrand}>儲存名稱</Button>
                    </Space>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      名稱依生效月份：{viewPeriod} 起使用此名稱，之前的月份仍顯示舊名稱。同一專櫃代碼的所有電錶共用此名稱；群組同名的專櫃請各自修改。
                    </Text>
                    <Table<TenantNameVersion> size="small" bordered pagination={false} rowKey={v => v.effective_from}
                      dataSource={nameVersions} locale={{ emptyText: '尚無名稱版本' }}
                      columns={[
                        { title: '生效月份', dataIndex: 'effective_from', width: 110 },
                        { title: '名稱', dataIndex: 'brand_name', render: v => v || <Text type="secondary">（未命名）</Text> },
                        { title: '更新者', key: 'u', width: 180, render: (_, v) => <Text type="secondary" style={{ fontSize: 12 }}>{v.updated_by ?? '—'}<br />{stamp(v.updated_at)}</Text> },
                      ]} />
                    <Text>狀態：{editing.active_to ? `${editing.active_to} 起停用` : '使用中'}</Text>
                    <Space size="small" wrap>
                      <Input size="small" style={{ width: 140 }} placeholder="新專櫃代碼" value={codeDraft} disabled={busy}
                        onChange={e => setCodeDraft(e.target.value)} />
                      <Button size="small" danger disabled={busy || !codeDraft.trim()} onClick={renameCode}>變更專櫃代碼</Button>
                      <Text type="secondary" style={{ fontSize: 12 }}>會同步更新電錶代碼、名稱與單價版本；已月結快照與舊稽核紀錄保留舊代碼。</Text>
                    </Space>
                    <Text strong>電錶與生效月份</Text>
                    <Table<TenantMeterInfo> size="small" bordered pagination={false} rowKey="id" dataSource={meterRows}
                      locale={{ emptyText: '此專櫃尚無電錶' }}
                      columns={[
                        { title: '電錶', dataIndex: 'code', render: v => <Text style={{ fontSize: 12 }}>{v}</Text> },
                        { title: '種類', key: 'k', width: 80, render: (_, m) => (m.kind === 'tenant_water' ? '水' : m.suffix) },
                        { title: '電錶生效月份', key: 'e', width: 200, render: (_, m) => {
                            const locked = !!hist?.last_closed && (m.active_from ?? '0000-00') <= (hist?.last_closed ?? '')
                            const cur = meterEff[m.id] ?? m.active_from
                            return (
                              <DatePicker picker="month" size="small" style={{ width: 130 }} disabled={locked || busy}
                                allowClear={false} value={cur ? dayjs(`${cur}-01`) : null}
                                onChange={d => { if (d) setMeterEff(prev => ({ ...prev, [m.id]: d.format('YYYY-MM') })) }} />
                            )
                          } },
                        { title: '', key: 'op', width: 150, render: (_, m) => {
                            const changed = meterEff[m.id] !== undefined && meterEff[m.id] !== (m.active_from ?? '')
                            return (
                              <Space size="small">
                                {changed
                                  ? <Button size="small" type="primary" loading={busy} onClick={() => saveMeterEffective(m)}>儲存生效月份</Button>
                                  : (m.active_to ? <Text type="secondary" style={{ fontSize: 12 }}>{m.active_to} 起停用</Text> : null)}
                                <Popconfirm title={`刪除電錶 ${m.code}？`}
                                  description="未結帳月份的讀數會一併刪除；已月結月份有讀數者不可刪除（請改用停用）。"
                                  okText="刪除" okButtonProps={{ danger: true }} cancelText="取消"
                                  onConfirm={() => removeMeter(m)} disabled={busy}>
                                  <Button size="small" danger icon={<DeleteOutlined />} disabled={busy} aria-label="刪除電錶" />
                                </Popconfirm>
                              </Space>
                            )
                          } },
                      ]} />
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      電錶生效月份＝抄表工作台（專櫃電／專櫃水）開始顯示此錶的月份；已月結的月份不可變更；生效月份往後移時，之前已有讀數會阻擋，請先清讀數或改用停用。
                    </Text>
                    <Text strong style={{ marginTop: 12 }}>
                      {hasMeter ? `新增${LABEL[kind]}電錶（既有專櫃補上）` : `此專櫃沒有${LABEL[kind]}電錶，可在此新增`}
                    </Text>
                    <Form form={meterForm} layout="vertical">
                      <Form.Item name="kinds" label="要新增的電錶">
                        <Checkbox.Group options={isWater ? [
                          { label: '水', value: '水', disabled: hasMeter },
                        ] : [
                          { label: 'MGL', value: 'MGL', disabled: editing.meters.some(m => m.kind === 'tenant_power' && m.suffix === 'MGL') },
                          { label: 'MEL', value: 'MEL', disabled: editing.meters.some(m => m.kind === 'tenant_power' && m.suffix === 'MEL') },
                        ]} />
                      </Form.Item>
                      <Form.Item name="period" label="電錶生效月份" rules={[{ required: true, message: '請選生效月份' }]}>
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
                                  <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 140 }} />
                                </Form.Item>
                                <Form.Item name="price_nonsummer" label="非夏季電費單價" rules={[{ required: true, message: '請輸入' }]}>
                                  <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 140 }} />
                                </Form.Item>
                              </>}
                              {wt && <>
                                <Form.Item name="water_effective" label="水費生效日" rules={[{ required: true, message: '請選生效日' }]}>
                                  <DatePicker allowClear={false} style={{ width: 160 }} />
                                </Form.Item>
                                <Form.Item name="water_price" label="水費單價" rules={[{ required: true, message: '請輸入' }]}>
                                  <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 140 }} />
                                </Form.Item>
                              </>}
                            </Space>
                          )
                        }}
                      </Form.Item>
                    </Form>
                    <Button type="primary" icon={<PlusOutlined />} loading={busy} onClick={addMeters}>新增電錶</Button>
                  </Space>
                )
              })(),
            },
            {
              key: 'price', label: isWater ? '水費單價版本' : '電費單價版本',
              children: (
                <Space direction="vertical" style={{ width: '100%' }} size="middle">
                  {isWater ? (
                    <Table<TenantWaterVersion> size="small" bordered rowKey="id" pagination={false}
                      dataSource={hist?.water_versions ?? []} columns={waterVersionColumns} loading={!hist} />
                  ) : (
                    <Table<TenantPriceVersion> size="small" bordered rowKey="id" pagination={false}
                      dataSource={hist?.versions ?? []} columns={powerVersionColumns} loading={!hist} />
                  )}
                  <Text strong>新增{isWater ? '水費' : '電費'}單價版本</Text>
                  <Form form={priceForm} layout="vertical">
                    <Space size="large" align="start" wrap>
                      {isWater ? (
                        <Form.Item name="effective" label="生效日" rules={[{ required: true, message: '請選生效日' }]}>
                          <DatePicker allowClear={false} style={{ width: 170 }} />
                        </Form.Item>
                      ) : (
                        <Form.Item name="effective" label="生效月份" rules={[{ required: true, message: '請選生效月份' }]}>
                          <DatePicker picker="month" allowClear={false} style={{ width: 160 }} />
                        </Form.Item>
                      )}
                      {isWater ? (
                        <Form.Item name="water_price" label="水費" rules={[{ required: true, message: '請輸入' }]}>
                          <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 140 }} />
                        </Form.Item>
                      ) : (
                        <>
                          <Form.Item name="price_summer" label="夏季" rules={[{ required: true, message: '請輸入' }]}>
                            <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 140 }} />
                          </Form.Item>
                          <Form.Item name="price_nonsummer" label="非夏季" rules={[{ required: true, message: '請輸入' }]}>
                            <InputNumber {...thousandsProps} min={0} step={0.01} style={{ width: 140 }} />
                          </Form.Item>
                        </>
                      )}
                    </Space>
                  </Form>
                  <Button type="primary" icon={<SaveOutlined />} loading={busy} onClick={savePrice}>儲存單價版本</Button>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {isWater
                      ? '同一生效日會被覆寫；生效日所在月份已月結時不可選。計費依該期期末抄表日取生效日不晚於它的最新版本。'
                      : '生效月份與同月份既有版本會被覆寫；已月結的月份不可選。'}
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
