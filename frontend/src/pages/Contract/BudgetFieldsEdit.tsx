/**
 * 合約編輯模式的「預算科目」欄位：年度 → 大項 → 細項，選細項時帶入會計科目
 */
import { Col, Form, Input, InputNumber, Row, Select } from 'antd'
import type { FormInstance } from 'antd'

import type { BudgetCategoryListResponse } from '@/types/contract'

interface Props {
  form: FormInstance
  options: BudgetCategoryListResponse[]
  originalL1?: string
  originalL2?: string
}

const uniq = (values: string[]) => [...new Set(values)].map(v => ({ value: v, label: v }))

export default function BudgetFieldsEdit({ form, options, originalL1, originalL2 }: Props) {
  const year = Form.useWatch('budget_year', form)
  const l1 = Form.useWatch('budget_category_l1', form)
  const ofYear = options.filter(c => c.budget_year === year)

  // 換年度時，同名科目存在就保留，否則清空重選
  const handleYearChange = (value: number | null) => {
    const curL1 = form.getFieldValue('budget_category_l1')
    const curL2 = form.getFieldValue('budget_category_l2')
    const match = options.find(
      c => c.budget_year === value && c.category_l1 === curL1 && c.category_l2 === curL2,
    )
    if (match) {
      form.setFieldsValue({ accounting_code: match.accounting_code })
    } else {
      form.setFieldsValue({ budget_category_l1: undefined, budget_category_l2: undefined })
    }
  }

  return (
    <>
      <Row gutter={16}>
        <Col span={8}>
          <Form.Item name="budget_year" label="預算年度">
            <InputNumber style={{ width: '100%' }} min={2000} max={2100} precision={0} onChange={handleYearChange} />
          </Form.Item>
        </Col>
        <Col span={8}>
          <Form.Item
            name="budget_category_l1"
            label="預算大項"
            rules={[{ required: !!originalL1, message: '請選擇預算大項' }]}
          >
            <Select
              showSearch
              placeholder="請選擇"
              options={uniq(ofYear.map(c => c.category_l1))}
              onChange={() => form.setFieldsValue({ budget_category_l2: undefined })}
              notFoundContent="此年度無可用科目"
            />
          </Form.Item>
        </Col>
        <Col span={8}>
          <Form.Item
            name="budget_category_l2"
            label="預算細項"
            dependencies={['budget_category_l1']}
            rules={[{
              validator: (_, value) =>
                !value && (originalL2 || l1)
                  ? Promise.reject(new Error('請選擇預算細項'))
                  : Promise.resolve(),
            }]}
          >
            <Select
              showSearch
              placeholder="請選擇"
              disabled={!l1}
              options={uniq(ofYear.filter(c => c.category_l1 === l1).map(c => c.category_l2))}
              onChange={(v: string) => {
                const match = ofYear.find(c => c.category_l1 === l1 && c.category_l2 === v)
                if (match) form.setFieldsValue({ accounting_code: match.accounting_code })
              }}
              notFoundContent="無可用細項"
            />
          </Form.Item>
        </Col>
      </Row>
      <Row gutter={16}>
        <Col span={12}>
          <Form.Item name="accounting_code" label="會計科目">
            <Input />
          </Form.Item>
        </Col>
      </Row>
    </>
  )
}
