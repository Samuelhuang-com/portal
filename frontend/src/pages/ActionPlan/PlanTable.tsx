/**
 * 行動計劃表（草稿）：依區段列出項目；以使用者所屬部門編輯，可切換部門（記錄於修改紀錄）。
 * 欄位儲存需按「儲存」；月份狀態（計畫／完成）逐格即時儲存。
 */
import { useEffect, useMemo, useState } from 'react'
import { Button, Drawer, Form, Input, Select, Space, Table, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { actionPlanApi, type ActionPlanItem, type ItemPatch, type MonthState } from '@/api/actionPlan'

const { Text } = Typography
const SECTION_LABEL: Record<ActionPlanItem['section'], string> = { project: '資訊專案', kpo: 'KPO', hold: '暫緩區' }
const SECTION_COLOR: Record<ActionPlanItem['section'], string> = { project: '#1B3A5C', kpo: '#4BA8E8', hold: '#e67e22' }

export const MONTHS: string[] = (() => {
  const out: string[] = []
  for (let y = 2025, m = 9; y < 2028 && out.length < 28; ) {
    out.push(`${y}-${String(m).padStart(2, '0')}`)
    m += 1
    if (m > 12) { m = 1; y += 1 }
  }
  return out
})()

const MONTH_OPTIONS = [
  { value: 'planned', label: '計畫' },
  { value: 'done', label: '完成' },
]

export default function PlanTable({
  year,
  onDirtyChange,
}: {
  year: number
  onDirtyChange: (dirty: boolean) => void
}) {
  const [items, setItems] = useState<ActionPlanItem[]>([])
  const [loading, setLoading] = useState(false)
  const [depts, setDepts] = useState<string[]>([])
  const [dept, setDept] = useState<string | undefined>(undefined)
  const [editing, setEditing] = useState<ActionPlanItem | null>(null)
  const [form] = Form.useForm<ItemPatch>()
  const [dirty, setDirty] = useState(false)

  const load = () => {
    setLoading(true)
    actionPlanApi.draftItems(year)
      .then(d => setItems(d.items))
      .catch(() => message.error('讀取行動計劃失敗'))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    load()
    actionPlanApi.myDepartments().then(list => {
      setDepts(list)
      setDept(prev => prev ?? list[0])
    })
  }, [year])

  useEffect(() => { onDirtyChange(dirty) }, [dirty, onDirtyChange])

  const grouped = useMemo(() => items.slice().sort((a, b) => a.sort_order - b.sort_order), [items])

  const openEditor = (it: ActionPlanItem) => {
    setEditing(it)
    setDirty(false)
    form.setFieldsValue({
      dept: dept ?? '',
      name: it.name, weight: it.weight, need_dept: it.need_dept, vendor: it.vendor,
      approval_date: it.approval_date, owner: it.owner, members: it.members,
      owner_dept: it.owner_dept, remark: it.remark,
    })
  }

  const save = async () => {
    if (!editing) return
    const values = await form.validateFields()
    const { dept: chosen, ...fields } = values
    if (!chosen) { message.warning('請先選擇所屬部門'); return }
    try {
      const updated = await actionPlanApi.patchItem(editing.id, { dept: chosen, ...fields })
      setItems(prev => prev.map(x => (x.id === updated.id ? updated : x)))
      setEditing(updated)
      setDirty(false)
      message.success('已儲存')
    } catch (e: any) {
      message.error(e?.response?.data?.detail ?? '儲存失敗')
    }
  }

  const setMonth = async (it: ActionPlanItem, ym: string, state: MonthState | null) => {
    if (!dept) { message.warning('請先選擇所屬部門'); return }
    try {
      const updated = await actionPlanApi.setMonth(it.id, ym, { dept, state })
      setItems(prev => prev.map(x => (x.id === updated.id ? updated : x)))
      if (editing?.id === updated.id) setEditing(updated)
    } catch (e: any) {
      message.error(e?.response?.data?.detail ?? '更新失敗')
    }
  }

  const columns: ColumnsType<ActionPlanItem> = [
    { title: '項次', dataIndex: 'item_no', width: 70 },
    {
      title: '區段', dataIndex: 'section', width: 96,
      render: (s: ActionPlanItem['section']) => <Tag color={SECTION_COLOR[s]}>{SECTION_LABEL[s]}</Tag>,
    },
    { title: '資訊2027年度專案項目', dataIndex: 'name', ellipsis: true },
    { title: '需求部門', dataIndex: 'need_dept', width: 110 },
    { title: '專案負責人', dataIndex: 'owner', width: 140, ellipsis: true },
    { title: '負責部門', dataIndex: 'owner_dept', width: 100 },
    {
      title: '月份進度', key: 'months', width: 120,
      render: (_: unknown, it) => {
        const vals = Object.values(it.months)
        const done = vals.filter(v => v === 'done').length
        return <Text>{done} 完成／{vals.length} 月</Text>
      },
    },
    {
      title: '操作', key: 'op', width: 90, fixed: 'right',
      render: (_: unknown, it) => <Button size="small" onClick={() => openEditor(it)}>編輯</Button>,
    },
  ]

  return (
    <>
      <Space style={{ marginBottom: 12 }}>
        <Text>編輯部門：</Text>
        <Select
          style={{ width: 200 }}
          value={dept}
          onChange={setDept}
          options={depts.map(d => ({ value: d, label: d }))}
          placeholder="您沒有所屬部門"
          disabled={depts.length === 0}
        />
      </Space>
      <Table<ActionPlanItem>
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={grouped}
        pagination={false}
        size="middle"
        scroll={{ x: 1000 }}
      />

      <Drawer
        open={!!editing}
        title={editing ? `${editing.item_no ?? ''} ${editing.name}` : ''}
        width={640}
        onClose={() => {
          if (dirty && !window.confirm('有未儲存的修改，確定要關閉嗎？')) return
          setEditing(null)
          setDirty(false)
        }}
        extra={<Button type="primary" onClick={save} style={{ background: '#1B3A5C' }}>儲存</Button>}
      >
        {editing && (
          <>
            <Form form={form} layout="vertical" onValuesChange={() => setDirty(true)}>
              <Form.Item name="dept" label="所屬部門（編輯身分）" rules={[{ required: true, message: '請選擇部門' }]}>
                <Select options={depts.map(d => ({ value: d, label: d }))} />
              </Form.Item>
              <Form.Item name="name" label="項目"><Input.TextArea autoSize /></Form.Item>
              <Form.Item name="weight" label="佔比"><Input /></Form.Item>
              <Form.Item name="need_dept" label="需求部門"><Input /></Form.Item>
              <Form.Item name="vendor" label="協發廠商"><Input /></Form.Item>
              <Form.Item name="approval_date" label="需求簽呈核准日"><Input /></Form.Item>
              <Form.Item name="owner" label="專案負責人"><Input /></Form.Item>
              <Form.Item name="members" label="專案成員"><Input.TextArea autoSize /></Form.Item>
              <Form.Item name="owner_dept" label="負責部門"><Input /></Form.Item>
              <Form.Item name="remark" label="備註"><Input.TextArea autoSize /></Form.Item>
            </Form>

            <Typography.Title level={5} style={{ color: '#1B3A5C' }}>月份進度（即時儲存）</Typography.Title>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 8 }}>
              {MONTHS.map(ym => (
                <div key={ym} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Text style={{ width: 72 }}>{ym}</Text>
                  <Select
                    allowClear
                    size="small"
                    style={{ width: 96 }}
                    placeholder="—"
                    value={editing.months[ym] ?? undefined}
                    options={MONTH_OPTIONS}
                    onChange={(v: MonthState | undefined) => setMonth(editing, ym, v ?? null)}
                  />
                </div>
              ))}
            </div>
          </>
        )}
      </Drawer>
    </>
  )
}
