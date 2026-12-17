/**
 * 行動計劃表（草稿）：依區段列出項目；以使用者所屬部門編輯，可切換部門（記錄於修改紀錄）。
 * - 備註採網頁編輯器（同稽核檢查「查核評語」）。
 * - 月份進度：在月份格上拖曳選取區間，再一次套用「計畫／完成／延後／清除」，即時儲存。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Button, Drawer, Form, Input, Select, Space, Table, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { actionPlanApi, type ActionPlanItem, type ItemPatch, type MonthState } from '@/api/actionPlan'
import RichTextEditor from '@/pages/AuditCheck/RichTextEditor'

const { Text } = Typography

const SECTION_LABEL: Record<ActionPlanItem['section'], string> = { project: '資訊專案', kpo: 'KPO', hold: '暫緩區' }
const SECTION_COLOR: Record<ActionPlanItem['section'], string> = { project: '#1B3A5C', kpo: '#4BA8E8', hold: '#e67e22' }

export const STATE_META: Record<MonthState, { label: string; color: string }> = {
  planned: { label: '計畫', color: '#4BA8E8' },
  done: { label: '完成', color: '#27ae60' },
  deferred: { label: '延後', color: '#e67e22' },
}

/** 2025-09 ～ 2027-12，共 28 個月 */
export const MONTHS: string[] = (() => {
  const out: string[] = []
  let y = 2025
  let m = 9
  while (out.length < 28) {
    out.push(`${y}-${String(m).padStart(2, '0')}`)
    m += 1
    if (m > 12) { m = 1; y += 1 }
  }
  return out
})()

function stripHtml(html: string | null): string {
  if (!html) return ''
  const div = document.createElement('div')
  div.innerHTML = html
  return (div.textContent || '').trim()
}

/** 月份區間選取格。拖曳（或單擊）選取後，下方出現套用按鈕。 */
function MonthRangePicker({
  months,
  onApply,
  disabled,
}: {
  months: Record<string, MonthState>
  onApply: (yms: string[], state: MonthState | null) => Promise<void>
  disabled?: boolean
}) {
  const [dragging, setDragging] = useState(false)
  const [anchor, setAnchor] = useState<number | null>(null)
  const [cursor, setCursor] = useState<number | null>(null)
  const [pending, setPending] = useState<{ from: number; to: number } | null>(null)
  const busy = useRef(false)

  const range = useMemo(() => {
    if (anchor === null || cursor === null) return null
    return { from: Math.min(anchor, cursor), to: Math.max(anchor, cursor) }
  }, [anchor, cursor])

  const finish = useCallback(() => {
    if (!dragging) return
    setDragging(false)
    if (range) setPending(range)
    setAnchor(null)
    setCursor(null)
  }, [dragging, range])

  useEffect(() => {
    window.addEventListener('mouseup', finish)
    return () => window.removeEventListener('mouseup', finish)
  }, [finish])

  const inRange = (i: number) => {
    const r = range ?? pending
    return !!r && i >= r.from && i <= r.to
  }

  const apply = async (state: MonthState | null) => {
    if (!pending || busy.current) return
    busy.current = true
    try {
      await onApply(MONTHS.slice(pending.from, pending.to + 1), state)
      setPending(null)
    } finally {
      busy.current = false
    }
  }

  const years = [2025, 2026, 2027]
  return (
    <div>
      {years.map(y => {
        const idxs = MONTHS.map((ym, i) => ({ ym, i })).filter(x => x.ym.startsWith(String(y)))
        return (
          <div key={y} style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
            <Text style={{ width: 44, color: '#1B3A5C', fontWeight: 600 }}>{y}</Text>
            {idxs.map(({ ym, i }) => {
              const st = months[ym]
              const selected = inRange(i)
              return (
                <div
                  key={ym}
                  title={`${ym}${st ? ` · ${STATE_META[st].label}` : ''}`}
                  onMouseDown={e => {
                    if (disabled) return
                    e.preventDefault()
                    setPending(null)
                    setDragging(true)
                    setAnchor(i)
                    setCursor(i)
                  }}
                  onMouseEnter={() => { if (dragging && !disabled) setCursor(i) }}
                  style={{
                    width: 40,
                    height: 34,
                    borderRadius: 6,
                    cursor: disabled ? 'not-allowed' : 'pointer',
                    userSelect: 'none',
                    background: st ? STATE_META[st].color : '#f0f4f8',
                    color: st ? '#fff' : '#8c9bab',
                    border: selected ? '2px solid #1B3A5C' : '1px solid #d9e2ec',
                    boxShadow: selected ? '0 0 0 2px rgba(75,168,232,0.35)' : 'none',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: 11,
                    lineHeight: 1.1,
                    transition: 'transform 120ms ease',
                  }}
                >
                  <span>{ym.slice(5)}月</span>
                  <span style={{ fontSize: 10 }}>{st ? STATE_META[st].label : '—'}</span>
                </div>
              )
            })}
          </div>
        )
      })}

      {pending && (
        <div
          style={{
            marginTop: 10,
            padding: 12,
            borderRadius: 8,
            background: '#f8fbff',
            border: '1px solid #4BA8E8',
          }}
        >
          <Space wrap>
            <Text strong>
              已選 {MONTHS[pending.from]} ～ {MONTHS[pending.to]}（{pending.to - pending.from + 1} 個月），套用為：
            </Text>
            {(Object.keys(STATE_META) as MonthState[]).map(k => (
              <Button
                key={k}
                size="small"
                style={{ background: STATE_META[k].color, borderColor: STATE_META[k].color, color: '#fff' }}
                onClick={() => apply(k)}
              >
                {STATE_META[k].label}
              </Button>
            ))}
            <Button size="small" onClick={() => apply(null)}>清除</Button>
            <Button size="small" type="text" onClick={() => setPending(null)}>取消</Button>
          </Space>
        </div>
      )}
      {!pending && (
        <Text type="secondary" style={{ fontSize: 12 }}>
          在月份格上按住滑鼠拖曳，可選取一段區間，再套用計畫／完成／延後。
        </Text>
      )}
    </div>
  )
}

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

  const sorted = useMemo(() => items.slice().sort((a, b) => a.sort_order - b.sort_order), [items])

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

  const applyMonths = async (it: ActionPlanItem, yms: string[], state: MonthState | null) => {
    if (!dept) { message.warning('請先選擇所屬部門'); return }
    try {
      const updated = await actionPlanApi.setMonths(it.id, { dept, months: yms, state })
      setItems(prev => prev.map(x => (x.id === updated.id ? updated : x)))
      if (editing?.id === updated.id) setEditing(updated)
      message.success(`已更新 ${yms.length} 個月`)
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
      title: '月份進度', key: 'months', width: 200,
      render: (_: unknown, it) => {
        const vals = Object.values(it.months)
        const c = (k: MonthState) => vals.filter(v => v === k).length
        return (
          <Space size={4} wrap>
            <Tag color={STATE_META.done.color}>完成 {c('done')}</Tag>
            <Tag color={STATE_META.planned.color}>計畫 {c('planned')}</Tag>
            <Tag color={STATE_META.deferred.color}>延後 {c('deferred')}</Tag>
          </Space>
        )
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
        dataSource={sorted}
        pagination={false}
        size="middle"
        scroll={{ x: 1100 }}
      />

      <Drawer
        open={!!editing}
        title={editing ? `${editing.item_no ?? ''} ${editing.name}` : ''}
        width={760}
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
              <Form.Item name="remark" label="備註">
                <RichTextEditor minHeight={140} placeholder="輸入備註（可用粗體、清單等格式）" />
              </Form.Item>
            </Form>

            <Typography.Title level={5} style={{ color: '#1B3A5C', marginTop: 8 }}>月份進度（即時儲存）</Typography.Title>
            <MonthRangePicker
              months={editing.months}
              disabled={!dept}
              onApply={(yms, st) => applyMonths(editing, yms, st)}
            />
          </>
        )}
      </Drawer>
    </>
  )
}

export { stripHtml }
