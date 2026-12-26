/**
 * 預算科目「複製年度」視窗
 * 把來源年度啟用中的科目複製到目標年度；目標年度已有相同（大項、細項、部門）者不列出。
 */
import { useEffect, useMemo, useState } from 'react'
import { Modal, Space, Select, InputNumber, Table, Typography, message } from 'antd'

import type { BudgetCategoryRecord } from '@/types/contract'
import { copyBudgetYear } from '@/api/contract'

const { Text } = Typography

interface Props {
  open: boolean
  categories: BudgetCategoryRecord[]
  onClose: () => void
  onCopied: () => void
}

const keyOf = (c: BudgetCategoryRecord) => JSON.stringify([c.category_l1, c.category_l2, c.dept])

export default function CopyYearModal({ open, categories, onClose, onCopied }: Props) {
  const [sourceYear, setSourceYear] = useState<number>()
  const [targetYear, setTargetYear] = useState<number | null>(null)
  const [selected, setSelected] = useState<number[]>([])
  const [saving, setSaving] = useState(false)

  const years = useMemo(
    () => [...new Set(categories.map(c => c.budget_year))].sort((a, b) => b - a),
    [categories],
  )

  // 開窗時預設：來源＝今年（沒有就取最新年度），目標＝來源的下一年
  useEffect(() => {
    if (!open) return
    const thisYear = new Date().getFullYear()
    const src = years.includes(thisYear) ? thisYear : years[0]
    setSourceYear(src)
    setTargetYear(src ? src + 1 : null)
  }, [open, years])

  const { candidates, existingCount } = useMemo(() => {
    const enabled = categories.filter(c => c.budget_year === sourceYear && c.is_enabled)
    const inTarget = new Set(categories.filter(c => c.budget_year === targetYear).map(keyOf))
    const list = enabled
      .filter(c => !inTarget.has(keyOf(c)))
      .sort((a, b) => keyOf(a).localeCompare(keyOf(b), 'zh-Hant'))
    return { candidates: list, existingCount: enabled.length - list.length }
  }, [categories, sourceYear, targetYear])

  // 清單變動時預設全選
  useEffect(() => {
    setSelected(candidates.map(c => c.id))
  }, [candidates])

  const invalid = !targetYear || targetYear === sourceYear || selected.length === 0

  const handleOk = async () => {
    if (!targetYear) return
    setSaving(true)
    try {
      const res = await copyBudgetYear({ source_ids: selected, target_year: targetYear })
      message.success(
        `已複製 ${res.created} 筆到 ${targetYear} 年度` +
        (res.skipped ? `，略過已存在 ${res.skipped} 筆` : ''),
      )
      onCopied()
      onClose()
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      message.error(detail?.message ?? detail ?? err?.message ?? '複製失敗')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      title="複製預算科目到另一年度"
      open={open}
      onOk={handleOk}
      onCancel={onClose}
      confirmLoading={saving}
      okText={`複製 ${selected.length} 筆`}
      okButtonProps={{ disabled: invalid }}
      cancelText="取消"
      width={800}
      destroyOnClose
    >
      <Space wrap style={{ margin: '16px 0' }}>
        <Text>來源年度</Text>
        <Select
          style={{ width: 110 }}
          value={sourceYear}
          onChange={setSourceYear}
          options={years.map(y => ({ value: y, label: y }))}
        />
        <Text>目標年度</Text>
        <InputNumber min={2000} max={2100} precision={0} value={targetYear} onChange={setTargetYear} />
        {targetYear === sourceYear && <Text type="danger">目標年度不可與來源相同</Text>}
        {targetYear !== sourceYear && existingCount > 0 && (
          <Text type="secondary">{existingCount} 筆在目標年度已存在，不列出</Text>
        )}
      </Space>
      <Table<BudgetCategoryRecord>
        size="small"
        rowKey="id"
        dataSource={candidates}
        columns={[
          { title: '部門', dataIndex: 'dept', ellipsis: true },
          { title: '大項', dataIndex: 'category_l1', ellipsis: true },
          { title: '細項', dataIndex: 'category_l2', ellipsis: true },
          { title: '會計科目', dataIndex: 'accounting_code', width: 110 },
        ]}
        rowSelection={{
          selectedRowKeys: selected,
          onChange: keys => setSelected(keys as number[]),
          preserveSelectedRowKeys: true,
        }}
        pagination={false}
        scroll={{ y: 360 }}
        locale={{ emptyText: '沒有可複製的科目' }}
      />
      <Text type="secondary">
        只列出啟用中的科目。複製後生效日期為目標年度 1 月 1 日，可再逐筆修改。
      </Text>
    </Modal>
  )
}
