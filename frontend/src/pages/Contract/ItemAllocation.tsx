/**
 * 合約項目分攤：編輯欄位、清單顯示、應付／應收／淨額合計
 * 金額為負＝廠商付給我方（應收）。
 */
import { useEffect, useState } from 'react'
import { Button, Col, Form, InputNumber, Row, Select, Space, Typography } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'

import type { ContractItemRecord, CostAllocationRecord, ItemAllocation } from '@/api/contract'
import { companiesApi } from '@/api/referenceData'

const { Text } = Typography

const sumOf = (rows: { value: number }[]) => rows.reduce((s, r) => s + Number(r.value || 0), 0)
const money = (v: number) => `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('zh-TW')}`
const describe = (rows: { company_name: string; value: number }[]) => {
  const parts = rows.map(r => `${r.company_name} ${Number(r.value)}%`)
  const rest = Math.round((100 - sumOf(rows)) * 100) / 100
  if (rest > 0) parts.push(`未指定 ${rest}%`)
  return parts.join('、')
}

export function ItemAllocationFields() {
  const [companies, setCompanies] = useState<{ value: string; label: string }[]>([])
  const form = Form.useFormInstance()
  const rows: Partial<ItemAllocation>[] = Form.useWatch('allocations', form) ?? []
  const total = rows.reduce((s, r) => s + Number(r?.value || 0), 0)

  useEffect(() => {
    companiesApi.options().then(res => setCompanies(Array.isArray(res.data) ? res.data : [])).catch(() => {})
  }, [])

  return (
    <Form.Item label="項目分攤" extra="不填＝沿用合約的費用分攤；合計未滿 100% 的部分之後可再指定。">
      <Form.List
        name="allocations"
        rules={[{
          validator: async (_, list: Partial<ItemAllocation>[] = []) => {
            const names = list.map(r => r?.company_name).filter(Boolean)
            if (new Set(names).size !== names.length) throw new Error('分攤公司不可重複')
            if (list.reduce((s, r) => s + Number(r?.value || 0), 0) > 100.01) throw new Error('合計不可超過 100%')
          },
        }]}
      >
        {(fields, { add, remove }, { errors }) => (
          <>
            {fields.map(field => (
              <Row gutter={8} key={field.key}>
                <Col span={14}>
                  <Form.Item name={[field.name, 'company_name']} rules={[{ required: true, message: '請選公司' }]} style={{ marginBottom: 8 }}>
                    <Select showSearch placeholder="分攤公司" optionFilterProp="label" options={companies} />
                  </Form.Item>
                </Col>
                <Col span={8}>
                  <Form.Item name={[field.name, 'value']} rules={[{ required: true, message: '請填比例' }]} style={{ marginBottom: 8 }}>
                    <InputNumber style={{ width: '100%' }} min={0.01} max={100} suffix="%" />
                  </Form.Item>
                </Col>
                <Col span={2}>
                  <Button type="text" danger icon={<DeleteOutlined />} onClick={() => remove(field.name)} />
                </Col>
              </Row>
            ))}
            <Space>
              <Button size="small" icon={<PlusOutlined />} onClick={() => add()}>新增分攤公司</Button>
              {fields.length > 0 && <Text type="secondary">合計 {Math.round(total * 100) / 100}%</Text>}
            </Space>
            <Form.ErrorList errors={errors} />
          </>
        )}
      </Form.List>
    </Form.Item>
  )
}

/** 清單「分攤」欄：項目有設定用項目的，否則顯示沿用的合約比例分攤 */
export function ItemAllocationText({ item, contractRows }: {
  item: ContractItemRecord
  contractRows: CostAllocationRecord[]
}) {
  if (item.allocations?.length) return <span>{describe(item.allocations)}</span>
  const inherited = contractRows.filter(r => r.allocation_type === 'percentage')
  return <Text type="secondary">{inherited.length ? `沿用合約：${describe(inherited)}` : '—'}</Text>
}

export function ItemTotals({ items }: { items: ContractItemRecord[] }) {
  const amounts = items.map(i => Number(i.amount_tax_included ?? 0))
  const payable = amounts.filter(v => v > 0).reduce((s, v) => s + v, 0)
  const receivable = -amounts.filter(v => v < 0).reduce((s, v) => s + v, 0)
  return (
    <span style={{ color: '#595959', fontSize: 13 }}>
      共 {items.length} 項，含稅：應付 <strong>{money(payable)}</strong>
      　應收 <strong>{money(receivable)}</strong>
      　淨額 <strong style={{ color: '#722ED1' }}>{money(payable - receivable)}</strong>
    </span>
  )
}
