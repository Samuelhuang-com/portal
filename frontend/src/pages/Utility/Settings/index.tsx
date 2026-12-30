/**
 * 商場與飯店水電管理 › 主檔設定（SPEC §4.7）
 * TAB：電錶主檔（倍率、最大值、單價、收費群組、抄表順序）／專櫃電主檔／專櫃水主檔（2026-12-01 拆分；水費依生效日）／三段式電費單價（依台電公告，依生效月份）／基本電費設定（季別單價與每月帶入）／計算參數（依生效月份）／現行 Excel 檔／異動紀錄
 */
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Alert, Button, Card, Col, Descriptions, Form, Input, InputNumber, Modal, Popconfirm, Row, Select, Space, Switch, Table, Tabs, Tag, Typography, message } from 'antd'
import { DeleteOutlined, DownloadOutlined, EditOutlined } from '@ant-design/icons'
import { downloadFile } from '@/api/downloadFile'
import {
  deleteMeter, deleteTenantMeter,
  errMsg, excelDownloadUrl, fetchAudit, fetchExcelFiles, fetchMeters, fetchParams, fetchTouPrices, saveExcelDir, saveExcelFile, saveParam,
  saveTouPrices, updateMeter,
  type AuditRow, type ExcelFile, type ExcelFilesResp, type MeterRow, type ParamRow, type TouPricesResp, type TouVersion,
} from '@/api/utility'
import { ExcelRefTag, UtilityHeader, fmtAuto, resetExcelFilesCache, thousandsProps, useUtilityPeriod } from '../common'

const { Text } = Typography
const KIND: Record<string, string> = { power: '電錶', water: '水錶', ac_box: '空調箱', tenant_power: '專櫃電', tenant_water: '專櫃水', external: '基地台' }

import TenantMaster from './TenantMaster'
import EvSync from './EvSync'
import BasicFee from './BasicFee'

export default function UtilitySettingsPage() {
  const ps = useUtilityPeriod()
  const [sp, setSp] = useSearchParams()
  // 舊連結 tab=tenants 併入專櫃電主檔
  const tab = (sp.get('tab') === 'tenants' ? 'tenants_power' : sp.get('tab')) || 'meters'
  return (
    <div>
      <UtilityHeader title="主檔設定" sub="電錶主檔、計算參數、現行 Excel、異動紀錄" periodState={ps} />
      <Tabs activeKey={tab} onChange={k => { const n = new URLSearchParams(sp); n.set('tab', k); setSp(n) }} destroyInactiveTabPane items={[
        { key: 'meters', label: '電錶主檔', children: <Meters /> },
        { key: 'tenants_power', label: '專櫃電主檔', children: <TenantMaster period={ps.period} kind="power" /> },
        { key: 'tenants_water', label: '專櫃水主檔', children: <TenantMaster period={ps.period} kind="water" /> },
        { key: 'tou', label: '三段式電費單價', children: <TouPrices period={ps.period} /> },
        { key: 'basic_fee', label: '基本電費設定', children: <BasicFee period={ps.period} /> },
        { key: 'params', label: '計算參數', children: <Params period={ps.period} /> },
        { key: 'files', label: '現行 Excel 檔', children: <Files period={ps.period} /> },
        { key: 'ev_sync', label: '同步充電樁', children: <EvSync period={ps.period} /> },
        { key: 'audit', label: '異動紀錄', children: <Audit /> },
      ]} />
    </div>
  )
}

function Meters() {
  const [rows, setRows] = useState<MeterRow[]>([])
  const [kind, setKind] = useState<string | undefined>()
  const [q, setQ] = useState('')
  const [edit, setEdit] = useState<MeterRow | null>(null)
  const [form] = Form.useForm()
  const load = () => fetchMeters().then(setRows).catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { load() }, [])
  const data = rows.filter(r => (!kind || r.kind === kind) && (!q || `${r.code} ${r.name} ${r.brand_name ?? ''}`.toLowerCase().includes(q.toLowerCase())))
  const save = async () => {
    const v = await form.validateFields()
    try { await updateMeter(edit!.id, v); message.success('已更新'); setEdit(null); load() } catch (e) { message.error(errMsg(e, '更新失敗')) }
  }
  // 刪除電錶（2026-12-09）：專櫃電錶走既有的專櫃電錶刪除；一般電錶走 /meters/{id}。規則同電錶刪除（已月結讀數不可刪）
  const removeMeter = async (r: MeterRow) => {
    try {
      const res = r.tenant_code ? await deleteTenantMeter(r.tenant_code, r.id) : await deleteMeter(r.id)
      message.success(`已刪除電錶 ${r.code}${res.deleted_readings ? `（連同 ${res.deleted_readings} 筆未結帳讀數）` : ''}`)
      load()
    } catch (e) { message.error(errMsg(e, '刪除電錶失敗')) }
  }
  return (
    <Card size="small" title={<span>電錶主檔 <Text type="secondary">{data.length} 支</Text></span>} extra={<>
      <Input.Search allowClear placeholder="錶號／名稱" style={{ width: 200, marginRight: 8 }} onSearch={setQ} />
      <Select allowClear placeholder="種類" style={{ width: 120 }} value={kind} onChange={setKind} options={Object.entries(KIND).map(([value, label]) => ({ value, label }))} /></>}>
      <Table size="small" rowKey="id" dataSource={data} pagination={{ pageSize: 50 }} scroll={{ x: 1300 }} columns={[
        { title: '錶號', dataIndex: 'code', fixed: 'left', width: 150, render: (t, r) => <div><Text strong>{t}</Text>{!r.is_active && <Tag>停用</Tag>}<div style={{ fontSize: 12, color: '#666' }}>{r.name}</div></div> },
        { title: '種類', dataIndex: 'kind', width: 80, render: k => KIND[k] ?? k },
        { title: '上層錶', dataIndex: 'parent_code', width: 90 },
        { title: '群組', dataIndex: 'group_key', width: 90 },
        { title: '收費群組', dataIndex: 'billing_group', width: 110, render: (t, r) => <>{t}{r.deduct_group && <Tag color="orange">扣 {r.deduct_group}</Tag>}</> },
        { title: '倍率', dataIndex: 'multiplier', width: 70, align: 'right', render: fmtAuto },
        { title: '單價（夏／非夏）', key: 'p', width: 130, align: 'right', render: (_, r) => r.price_summer === null ? '—' : `${fmtAuto(r.price_summer)}／${fmtAuto(r.price_nonsummer)}` },
        { title: '順序', dataIndex: 'route_seq', width: 60, align: 'right' },
        { title: 'Excel', dataIndex: 'excel_ref', width: 70, align: 'center', render: l => <ExcelRefTag link={l} /> },
        { title: '備註', dataIndex: 'notes', render: t => <Text type="secondary" style={{ fontSize: 12 }}>{t ?? ''}</Text> },
        { title: '', key: 'op', width: 100, fixed: 'right', render: (_, r) => (
          <Space size="small">
            <Button size="small" icon={<EditOutlined />} onClick={() => { setEdit(r); form.setFieldsValue(r) }} />
            <Popconfirm title={`刪除電錶 ${r.code}？`}
              description="未結帳月份的讀數會一併刪除；已月結月份有讀數者不可刪除（請改用停用）。"
              okText="刪除" okButtonProps={{ danger: true }} cancelText="取消" onConfirm={() => removeMeter(r)}>
              <Button size="small" danger icon={<DeleteOutlined />} aria-label="刪除電錶" />
            </Popconfirm>
          </Space>) },
      ]} />
      <Modal open={!!edit} title={`編輯 ${edit?.code}`} onCancel={() => setEdit(null)} onOk={save} width={560}>
        <Form form={form} layout="vertical">
          <Form.Item name="name" label="名稱" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="floor" label="樓層"><Input /></Form.Item>
          <Form.Item name="location" label="位置說明（抄表人找錶用）"><Input /></Form.Item>
          <Form.Item name="route_seq" label="抄表順序"><InputNumber style={{ width: '100%' }} /></Form.Item>
          <Form.Item name="multiplier" label="倍率"><InputNumber {...thousandsProps} style={{ width: '100%' }} min={0.0001} /></Form.Item>
          <Form.Item name="max_reading" label="錶頭最大值（歸零換算用）"><InputNumber {...thousandsProps} style={{ width: '100%' }} /></Form.Item>
          <Form.Item name="price_summer" label="單價（夏月／季節切換前）"><InputNumber {...thousandsProps} style={{ width: '100%' }} min={0} step={0.01} /></Form.Item>
          <Form.Item name="price_nonsummer" label="單價（非夏月／季節切換後）"><InputNumber {...thousandsProps} style={{ width: '100%' }} min={0} step={0.01} /></Form.Item>
          <Form.Item name="billing_group" label="收費群組"><Input /></Form.Item>
          <Form.Item name="allow_zero" label="允許用量為 0" valuePropName="checked"><Switch /></Form.Item>
          <Form.Item name="is_active" label="使用中" valuePropName="checked"><Switch /></Form.Item>
          <Form.Item name="notes" label="備註"><Input.TextArea rows={2} /></Form.Item>
        </Form>
      </Modal>
    </Card>
  )
}

// ── 三段式電費單價（2026-11-29 20:42）────────────────────────────────────────
// 台電公告調整時新增一個版本（生效月份＋七個時段單價）；某月份使用「生效月份 ≤ 該月」的最新版本，
// 台電帳單 TAB 的「單價（元/度）」自動帶入，不再手動輸入。已月結的月份不受影響（不可新增早於已月結月份的版本）。
function TouPrices({ period }: { period: string }) {
  const [d, setD] = useState<TouPricesResp | null>(null)
  const [open, setOpen] = useState(false)
  const [eff, setEff] = useState('')
  const [prices, setPrices] = useState<(number | null)[]>([])
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const load = () => fetchTouPrices(period || undefined).then(setD).catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { load() }, [period]) // eslint-disable-line react-hooks/exhaustive-deps
  const active = useMemo(() => d?.versions.find(v => v.effective_from === d.active_effective_from) ?? null, [d])
  const latestClosed = d?.closed_periods[d.closed_periods.length - 1]

  const startNew = (base: TouVersion | null) => {
    setEff(''); setPrices(base ? [...base.prices] : (d?.bands ?? []).map(() => null)); setNote(''); setOpen(true)
  }
  const save = async () => {
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(eff)) { message.error('生效月份格式為 YYYY-MM'); return }
    if (prices.some(p => p === null || p <= 0)) { message.error('七個時段單價都要填，且大於 0'); return }
    setSaving(true)
    try {
      const r = await saveTouPrices(eff, prices as number[], note || undefined)
      message.success(`已啟用：${eff} 起${r.affected_periods.length ? `；台電帳單 ${r.affected_periods.join('、')} 的單價已改用此版本` : ''}`)
      setOpen(false); load()
    } catch (e) { message.error(errMsg(e, '儲存失敗')) } finally { setSaving(false) }
  }
  if (!d) return <Card loading />
  const cols = [
    { title: '生效月份', dataIndex: 'effective_from', width: 110, fixed: 'left' as const,
      render: (t: string) => <Space>{t}{t === d.active_effective_from && <Tag color="green">{period ? `${period} 使用中` : '最新'}</Tag>}</Space> },
    ...d.bands.map((b, i) => ({ title: b, key: `p${i}`, width: 110, align: 'right' as const,
      render: (_: unknown, v: TouVersion) => {
        const older = d.versions[d.versions.indexOf(v) + 1]
        const prev = older?.prices[i]
        const cur = v.prices[i]
        const chg = prev != null && cur != null && prev !== cur
        return <span>{cur == null ? '—' : cur.toFixed(2)}{chg && <div style={{ fontSize: 11, color: cur! > prev! ? '#cf1322' : '#389e0d' }}>{cur! > prev! ? '▲' : '▼'} {Math.abs(cur! - prev!).toFixed(2)}</div>}</span>
      } })),
    { title: '依據／說明', dataIndex: 'note', width: 260, render: (t: string | null) => <Text type="secondary" style={{ fontSize: 12 }}>{t ?? ''}</Text> },
    { title: '更新', key: 'u', width: 150, render: (_: unknown, v: TouVersion) => <Text type="secondary" style={{ fontSize: 12 }}>{v.updated_by}<br />{String(v.updated_at ?? '').replace('T', ' ').slice(0, 16)}</Text> },
  ]
  return (
    <Row gutter={[12, 12]}>
      <Col xs={24} xl={8}>
        <Card size="small" title={period ? `${period} 使用中的單價（含稅）` : '最新單價（含稅）'}
          extra={<Button type="primary" onClick={() => startNew(active)}>新增調整（台電公告）</Button>}>
          {active ? (
            <>
              <Descriptions size="small" column={1} bordered>
                {d.bands.map((b, i) => <Descriptions.Item key={b} label={b}><Text strong>{active.prices[i]?.toFixed(2) ?? '—'}</Text></Descriptions.Item>)}
              </Descriptions>
              <div style={{ marginTop: 8 }}><Text type="secondary" style={{ fontSize: 12 }}>生效月份：{active.effective_from}　{active.note ?? ''}</Text></div>
              <Alert style={{ marginTop: 8 }} type="info" showIcon
                message="「小計」（平均單價）每月依該月七段度數加權計算，在台電帳單 TAB 與月結報表顯示，不在這裡設定。" />
            </>
          ) : <Alert type="warning" showIcon message="尚未設定，台電帳單的單價需手動輸入" />}
        </Card>
      </Col>
      <Col xs={24} xl={16}>
        <Card size="small" title={`歷史版本（${d.versions.length}）`}>
          <Table size="small" rowKey="effective_from" dataSource={d.versions} columns={cols} pagination={false} scroll={{ x: 1300 }} />
        </Card>
      </Col>
      <Modal open={open} title="新增三段式電費單價（啟用）" onCancel={() => setOpen(false)} onOk={save} confirmLoading={saving} okText="啟用" width={560}>
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message={<>從「生效月份」起，台電帳單的單價自動改用這組數字；之前的月份不變。{latestClosed && <>已月結到 {latestClosed}，生效月份需晚於此月。</>}</>} />
        <Form layout="horizontal" labelCol={{ span: 10 }} wrapperCol={{ span: 14 }}>
          <Form.Item label="生效月份（YYYY-MM）" required><Input value={eff} placeholder="例如 2027-04" onChange={e => setEff(e.target.value.trim())} /></Form.Item>
          {d.bands.map((b, i) => (
            <Form.Item key={b} label={b} required>
              <InputNumber {...thousandsProps} value={prices[i]} min={0} step={0.01} style={{ width: '100%' }} addonAfter="元/度"
                onChange={v => setPrices(p => p.map((x, j) => (j === i ? (v === null ? null : Number(v)) : x)))} />
            </Form.Item>
          ))}
          <Form.Item label="依據（台電公告／文號）"><Input.TextArea rows={2} value={note} onChange={e => setNote(e.target.value)} maxLength={300} /></Form.Item>
        </Form>
      </Modal>
    </Row>
  )
}

function Params({ period }: { period: string }) {
  const [rows, setRows] = useState<ParamRow[]>([])
  const [edit, setEdit] = useState<ParamRow | null>(null)
  const [eff, setEff] = useState('')
  const [val, setVal] = useState<any>(null)
  const load = () => fetchParams().then(setRows).catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { load() }, [])
  const save = async () => {
    try { await saveParam(edit!.key, eff, val); message.success('已儲存'); setEdit(null); load() } catch (e) { message.error(errMsg(e, '儲存失敗')) }
  }
  return (
    <Card size="small" title="計算參數（同一參數可有多個生效月份，取不晚於計算月份的最新一筆）">
      <Table size="small" rowKey="id" dataSource={rows} pagination={false} columns={[
        { title: '參數', dataIndex: 'label', render: (t, r) => <div>{t}<div><Text type="secondary" style={{ fontSize: 11 }}>{r.key}</Text></div></div> },
        { title: '生效月份', dataIndex: 'effective_from', width: 100 },
        { title: '值', dataIndex: 'value', width: 160, align: 'right', render: v => <Text strong>{typeof v === 'number' ? fmtAuto(v) : v}</Text> },
        { title: '更新', dataIndex: 'updated_by', width: 140, render: t => <Text type="secondary" style={{ fontSize: 12 }}>{t}</Text> },
        { title: '', key: 'op', width: 100, render: (_, r) => <Button size="small" onClick={() => { setEdit(r); setEff(period || r.effective_from); setVal(r.value) }}>新增生效值</Button> },
      ]} />
      <Modal open={!!edit} title={edit?.label} onCancel={() => setEdit(null)} onOk={save}>
        <Form layout="vertical">
          <Form.Item label="生效月份（YYYY-MM）"><Input value={eff} onChange={e => setEff(e.target.value)} /></Form.Item>
          <Form.Item label="值">{edit?.is_text ? <Input value={val} onChange={e => setVal(e.target.value)} /> : <InputNumber {...thousandsProps} style={{ width: '100%' }} value={val} onChange={setVal} />}</Form.Item>
        </Form>
      </Modal>
    </Card>
  )
}

// ── 現行 Excel 檔：伺服器路徑與各檔檔名（2026-11-29 21:12）─────────────────────────
// 根目錄放正式區伺服器的資料夾（建議 C:\Portal_Data\utility_excel，結構與本機水電資料夾相同）；
// 每月檔名不同時，為該檔新增一個「生效月份＋相對路徑」版本，舊月份的資料仍連到舊檔。
function Files({ period }: { period: string }) {
  const [d, setD] = useState<ExcelFilesResp | null>(null)
  const [dir, setDir] = useState('')
  const [edit, setEdit] = useState<ExcelFile | null>(null)
  const [eff, setEff] = useState('')
  const [rel, setRel] = useState('')
  const load = () => fetchExcelFiles(period || undefined).then(r => { setD(r); setDir(r.base_source === 'portal' ? r.base_dir : '') })
    .catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { load() }, [period]) // eslint-disable-line react-hooks/exhaustive-deps
  const saveDir = async () => {
    try { const r = await saveExcelDir(dir); setD(r); resetExcelFilesCache(); message.success(dir ? '已設定伺服器路徑' : '已清除，改用 .env 設定') }
    catch (e) { message.error(errMsg(e, '設定失敗')) }
  }
  const saveFile = async () => {
    try {
      const r = await saveExcelFile(edit!.key, eff, rel)
      r.exists ? message.success('已設定，伺服器上找得到此檔') : message.warning('已設定，但伺服器上還找不到此檔（請確認檔案已複製）')
      setEdit(null); resetExcelFilesCache(); load()
    } catch (e) { message.error(errMsg(e, '設定失敗')) }
  }
  if (!d) return <Card loading />
  const found = d.files.filter(f => f.exists).length
  const SRC = { portal: <Tag color="blue">主檔設定</Tag>, env: <Tag>.env UTILITY_EXCEL_DIR</Tag>, none: <Tag color="red">未設定</Tag> }
  return (
    <>
      <Card size="small" title="伺服器路徑（正式區網站讀取 Excel 的資料夾）" style={{ marginBottom: 12 }}>
        <Alert type="info" showIcon style={{ marginBottom: 12 }} message="建議放在正式區伺服器 C:\Portal_Data\utility_excel"
          description={<div style={{ fontSize: 13 }}>
            <div>1. 在伺服器建立資料夾，把本機「20261128商場與飯店水電管理」<b>底下的子資料夾原樣複製進去</b>（例如 C:\Portal_Data\utility_excel\2026年電費\…），下方相對路徑就不用改。</div>
            <div>2. 不要放在 C:\portal（程式資料夾）：更新程式時會被 git 收走或覆蓋；也不要放 OneDrive 同步資料夾（檔案鎖定、雲端未下載）。</div>
            <div>3. 執行後端（uvicorn）的 Windows 帳號需要該資料夾的「讀取」權限。</div>
          </div>} />
        <Descriptions size="small" column={1} bordered style={{ marginBottom: 12 }}>
          <Descriptions.Item label="目前使用">{d.base_dir ? <Text code>{d.base_dir}</Text> : '—'} {SRC[d.base_source]}
            {d.base_dir && (d.base_exists ? <Tag color="success">資料夾存在</Tag> : <Tag color="error">伺服器上找不到此資料夾</Tag>)}</Descriptions.Item>
          <Descriptions.Item label="檔案狀態">{found} / {d.files.length} 個檔案找得到{period ? `（${period} 適用的檔名）` : ''}</Descriptions.Item>
        </Descriptions>
        <Space.Compact style={{ width: '100%', maxWidth: 640 }}>
          <Input value={dir} placeholder={d.env_dir ? `留空＝使用 .env：${d.env_dir}` : '例如 C:\\Portal_Data\\utility_excel'} onChange={e => setDir(e.target.value)} />
          <Button type="primary" onClick={saveDir}>儲存（會檢查資料夾是否存在）</Button>
        </Space.Compact>
      </Card>
      <Card size="small" title={`各檔案${period ? `（${period} 適用）` : ''}`}>
        <Table size="small" rowKey="key" pagination={false} dataSource={d.files} columns={[
          { title: '用途', dataIndex: 'desc', width: 260 },
          { title: '相對路徑（根目錄之下）', dataIndex: 'relative', render: (t, f) => <div><Text style={{ fontSize: 12, wordBreak: 'break-all' }}>{t}</Text>
              <div><Text type="secondary" style={{ fontSize: 11 }}>{f.effective_from ? `${f.effective_from} 起` : '預設檔名'}{f.history.length > 0 && `・共 ${f.history.length} 個版本`}</Text></div></div> },
          { title: '伺服器上', key: 's', width: 170, render: (_, f) => f.exists
              ? <div><Tag color="success">找得到</Tag><div><Text type="secondary" style={{ fontSize: 11 }}>{((f.size ?? 0) / 1024 / 1024).toFixed(2)} MB・{String(f.mtime ?? '').replace('T', ' ').slice(0, 16)}</Text></div></div>
              : <Tag color="error">找不到</Tag> },
          { title: '', key: 'op', width: 170, render: (_, f) => <Space>
              {f.downloadable && <Button size="small" icon={<DownloadOutlined />} onClick={() => downloadFile(excelDownloadUrl(f.key, { period: period || undefined }), f.name)}>下載</Button>}
              <Button size="small" icon={<EditOutlined />} onClick={() => { setEdit(f); setEff(period || ''); setRel(f.relative) }}>檔名</Button></Space> },
        ]} />
      </Card>
      <Modal open={!!edit} title={`設定檔名：${edit?.desc}`} onCancel={() => setEdit(null)} onOk={saveFile} width={680}>
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message="每月檔名不同（例如 0_2026年11月…）時，新增一個版本：該月份起連到新檔，之前月份仍連到舊檔。" />
        <Form layout="vertical">
          <Form.Item label="生效月份（YYYY-MM）" required><Input value={eff} onChange={e => setEff(e.target.value.trim())} placeholder="例如 2026-11" /></Form.Item>
          <Form.Item label="相對路徑（根目錄之下，可直接貼 Windows 路徑的後半段）" required>
            <Input value={rel} onChange={e => setRel(e.target.value)} placeholder="2026年電費\202611向飯店請款電費資料\2026年電錶記錄及費用計算.xlsx" /></Form.Item>
        </Form>
        {edit && edit.history.length > 0 && (
          <Table size="small" rowKey="effective_from" pagination={false} dataSource={edit.history} title={() => '歷史版本'} columns={[
            { title: '生效月份', dataIndex: 'effective_from', width: 100 }, { title: '相對路徑', dataIndex: 'relative' },
            { title: '更新', dataIndex: 'updated_by', width: 100 }]} />
        )}
        {edit && <Text type="secondary" style={{ fontSize: 12 }}>預設檔名：{edit.default_relative}</Text>}
      </Modal>
    </>
  )
}

function Audit() {
  const [rows, setRows] = useState<AuditRow[]>([])
  useEffect(() => { fetchAudit().then(setRows).catch(e => message.error(errMsg(e, '讀取失敗'))) }, [])
  return (
    <Card size="small" title="異動紀錄（讀數修改、帳單、參數、月結／解鎖）">
      <Table size="small" rowKey="id" dataSource={rows} pagination={{ pageSize: 50 }} columns={[
        { title: '時間', dataIndex: 'at', width: 160, render: t => String(t).replace('T', ' ').slice(0, 16) },
        { title: '人員', dataIndex: 'user', width: 120 },
        { title: '對象', key: 'e', render: (_, r) => `${r.entity} ${r.entity_id}${r.field ? `．${r.field}` : ''}` },
        { title: '原值', dataIndex: 'old', width: 140 }, { title: '新值', dataIndex: 'new', width: 140 },
        { title: '原因', dataIndex: 'reason' },
      ]} />
    </Card>
  )
}
