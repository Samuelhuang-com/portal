/**
 * 主檔設定 › 基本電費設定：設定值、三種季別的算法、當年 12 個月實際帶入結果、歷史版本。
 * 數字全部由後端 /utility/basic-fee-settings 計算，與分攤計價表、度數校正表同一來源。
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Button, Card, Col, Descriptions, Form, Input, InputNumber, Modal, Row, Space, Table, Tag, Typography, message } from 'antd'
import {
  errMsg, fetchBasicFeeSettings, saveBasicFeeSettings,
  type BasicFeeMonth, type BasicFeeSeason, type BasicFeeSettingsResp, type BasicFeeValues,
} from '@/api/utility'
import { fmtAuto, thousandsProps } from '../common'

const { Text } = Typography

const FIELDS: { key: keyof BasicFeeValues; label: string; unit: string; step: number }[] = [
  { key: 'basic_price_nonsummer', label: '非夏季經常契約（11～4 月）', unit: '元/kW', step: 0.1 },
  { key: 'basic_price_summer', label: '夏季經常契約（6～9 月）', unit: '元/kW', step: 0.1 },
  { key: 'contract_kw', label: '全棟契約容量', unit: 'kW', step: 1 },
  { key: 'hotel_contract_kw', label: '飯店契約容量', unit: 'kW', step: 1 },
  { key: 'hotel_basic_factor', label: '飯店係數', unit: '', step: 0.01 },
]

// 係數（小於 1）照原值顯示，例 0.65
const showVal = (v: number) => (v !== 0 && Math.abs(v) < 1 ? String(v) : fmtAuto(v))

const calc = (formula: string, value: number) => (
  <div><Text strong>{fmtAuto(value)}</Text><div style={{ fontSize: 11, color: '#8c8c8c' }}>{formula}</div></div>
)

export default function BasicFee({ period }: { period: string }) {
  const [d, setD] = useState<BasicFeeSettingsResp | null>(null)
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [form] = Form.useForm<BasicFeeValues & { effective_from: string }>()
  const load = () => fetchBasicFeeSettings(period).then(setD).catch(e => message.error(errMsg(e, '讀取失敗')))
  useEffect(() => { if (period) load() }, [period]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    const v = await form.validateFields()
    setSaving(true)
    try {
      const r = await saveBasicFeeSettings(v)
      message.success(r.changed.length ? `已儲存，${v.effective_from} 起套用` : '設定值沒有變動')
      setOpen(false)
      load()
    } catch (e) { message.error(errMsg(e, '儲存失敗')) } finally { setSaving(false) }
  }

  if (!d) return <Card loading />
  const year = d.period.slice(0, 4)
  return (
    <Row gutter={[12, 12]}>
      <Col xs={24} xxl={8}>
        <Card size="small" title={`1. 設定值（${d.period} 使用中）`}
          extra={<Button type="primary" size="small" onClick={() => { form.setFieldsValue({ ...d.current, effective_from: d.period }); setOpen(true) }}>調整設定值</Button>}>
          <Descriptions size="small" column={{ xs: 1, md: 2, xl: 3, xxl: 1 }} bordered>
            {FIELDS.map(f => <Descriptions.Item key={f.key} label={f.label}><Text strong>{showVal(d.current[f.key])}</Text> {f.unit}</Descriptions.Item>)}
          </Descriptions>
          <Text type="secondary" style={{ fontSize: 12, display: 'block', marginTop: 8 }}>5 月、10 月不用另外設定，由系統取兩季單價平均。</Text>
        </Card>
      </Col>
      <Col xs={24} xxl={16}>
        <Card size="small" title="2. 各季怎麼算（元，含稅）">
          <Table<BasicFeeSeason> size="small" rowKey="key" pagination={false} dataSource={d.seasons} scroll={{ x: 720 }}
            onRow={r => ({ style: r.active ? { background: '#f6ffed' } : undefined })}
            columns={[
              { title: '適用月份', key: 'm', width: 170, render: (_, r) => <div><Text strong>{r.months}</Text>{r.active && <Tag color="green" style={{ marginLeft: 6 }}>{d.period} 適用</Tag>}<div style={{ fontSize: 12, color: '#666' }}>{r.label}</div></div> },
              { title: '契約單價', key: 'p', align: 'right', render: (_, r) => calc(r.price_formula, r.price) },
              { title: '全棟', key: 't', align: 'right', render: (_, r) => calc(r.total_formula, r.total) },
              { title: '飯店', key: 'h', align: 'right', render: (_, r) => calc(r.hotel_formula, r.hotel) },
              { title: '商場', key: 'c', align: 'right', render: (_, r) => calc(r.mall_formula, r.mall) },
            ]} />
        </Card>
      </Col>
      <Col span={24}>
        <Card size="small" title={`3. ${year} 年各月帶入結果（元，含稅）`}
          extra={<Space size="middle"><Link to={`/utility/reports?period=${d.period}`}>電錶記錄及費用計算</Link><Link to={`/utility/dashboard?period=${d.period}`}>度數校正表</Link></Space>}>
          <Text type="secondary" style={{ fontSize: 12 }}>飯店依當月單價計算；商場＝台電帳單基本電費－飯店。帳單應等於「全棟契約容量 × 當月單價」，不符時請查帳單或設定值。</Text>
          <Table<BasicFeeMonth> size="small" rowKey="period" pagination={false} dataSource={d.months} scroll={{ x: 900 }} style={{ marginTop: 8 }}
            onRow={r => ({ style: r.period === d.period ? { background: '#f6ffed' } : undefined })}
            columns={[
              { title: '月份', dataIndex: 'period', width: 150, render: (t, r) => <Space size={4}><Text strong={t === d.period} style={{ whiteSpace: 'nowrap' }}>{t}</Text>{r.closed && <Tag>已月結</Tag>}</Space> },
              { title: '季別', dataIndex: 'season', width: 160, render: (t, r) => <>{t}{r.override && <Tag color="orange" style={{ marginLeft: 6 }}>人工覆寫</Tag>}</> },
              { title: '單價（元/kW）', dataIndex: 'price', align: 'right', render: fmtAuto },
              { title: '契約應計', dataIndex: 'expected', align: 'right', render: fmtAuto },
              { title: '台電帳單', dataIndex: 'bill', align: 'right', render: fmtAuto },
              { title: '飯店', dataIndex: 'hotel', align: 'right', render: fmtAuto },
              { title: '商場', dataIndex: 'mall', align: 'right', render: fmtAuto },
              { title: '帳單比對', key: 's', width: 170, render: (_, r) => r.status === 'ok' ? <Tag color="green">相符</Tag>
                : r.status === 'no_bill' ? <Tag>尚無帳單</Tag> : <Tag color="red">不符，差 {fmtAuto(r.diff)}</Tag> },
            ]} />
        </Card>
      </Col>
      <Col span={24}>
        <Card size="small" title="4. 設定紀錄">
          <Table size="small" rowKey="id" pagination={false} dataSource={d.history} columns={[
            { title: '生效月份', dataIndex: 'effective_from', width: 110 },
            { title: '項目', dataIndex: 'label' },
            { title: '值', dataIndex: 'value', width: 120, align: 'right', render: showVal },
            { title: '更新', key: 'u', width: 240, render: (_, r) => <Text type="secondary" style={{ fontSize: 12 }}>{r.updated_by} {String(r.updated_at ?? '').replace('T', ' ').slice(0, 16)}</Text> },
          ]} />
        </Card>
      </Col>
      <Modal open={open} title="調整基本電費設定值" onCancel={() => setOpen(false)} onOk={save} confirmLoading={saving} okText="儲存" cancelText="取消">
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message={<>從生效月份起套用，之前的月份不變。{d.latest_closed && <>已月結到 {d.latest_closed}，生效月份須晚於此月。</>}</>} />
        <Form form={form} layout="vertical">
          <Form.Item name="effective_from" label="生效月份（YYYY-MM）" rules={[{ required: true, pattern: /^\d{4}-(0[1-9]|1[0-2])$/, message: '格式為 YYYY-MM' }]}><Input /></Form.Item>
          {FIELDS.map(f => (
            <Form.Item key={f.key} name={f.key} label={f.label} rules={[{ required: true, message: '必填' }]}>
              <InputNumber {...thousandsProps} min={0} max={f.key === 'hotel_basic_factor' ? 1 : undefined} step={f.step} style={{ width: '100%' }} addonAfter={f.unit || undefined} />
            </Form.Item>
          ))}
        </Form>
      </Modal>
    </Row>
  )
}
