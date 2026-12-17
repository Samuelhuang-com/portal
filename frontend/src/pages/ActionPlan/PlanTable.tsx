/**
 * 行動計劃表（草稿）：依區段列出項目；以使用者所屬部門編輯，可切換部門（記錄於修改紀錄）。
 * - 工具列：全文檢索、區段／需求部門／負責人／月份狀態篩選。
 * - 拖曳列可調整順序（即時儲存）。
 * - 專案負責人為多筆（人員＋執行項目）。備註採網頁編輯器。
 * - 月份進度：在月份格上拖曳選取區間，再一次套用「計畫／完成／延後／清除」，即時儲存。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Alert, AutoComplete, Button, DatePicker, Drawer, Form, Input, Modal, Select, Space, Table, Tag, Typography, message } from 'antd'
import dayjs from 'dayjs'
import { DeleteOutlined, HolderOutlined, PlusOutlined } from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import { actionPlanApi, type ActionPlanItem, type ItemPatch, type MonthState, type OwnerRow } from '@/api/actionPlan'
import RichTextEditor from '@/components/Editor/RichTextEditor'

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

function itemSearchText(it: ActionPlanItem): string {
  return [
    it.item_no, it.name, it.weight, it.need_dept, it.vendor, it.approval_date, it.members,
    it.owner_dept, stripHtml(it.remark), ...it.owners.map(o => `${o.person} ${o.task ?? ''}`),
  ].filter(Boolean).join(' ').toLowerCase()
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
  const [creating, setCreating] = useState(false)
  const [createForm] = Form.useForm()
  const [form] = Form.useForm<ItemPatch & { owners: OwnerRow[] }>()
  const [dirty, setDirty] = useState(false)
  const [companies, setCompanies] = useState<string[]>([])
  const [userNames, setUserNames] = useState<string[]>([])

  const [query, setQuery] = useState('')
  const [fSection, setFSection] = useState<string | undefined>(undefined)
  const [fDept, setFDept] = useState<string | undefined>(undefined)
  const [fOwner, setFOwner] = useState<string | undefined>(undefined)
  const [fState, setFState] = useState<MonthState | undefined>(undefined)
  const dragId = useRef<number | null>(null)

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
    actionPlanApi.companies().then(setCompanies).catch(() => setCompanies([]))
    actionPlanApi.userOptions().then(list => setUserNames(list.map(u => u.value))).catch(() => setUserNames([]))
  }, [year])

  useEffect(() => { onDirtyChange(dirty) }, [dirty, onDirtyChange])

  const sorted = useMemo(() => items.slice().sort((a, b) => a.sort_order - b.sort_order), [items])

  const options = useMemo(() => {
    const uniq = (xs: (string | null | undefined)[]) => Array.from(new Set(xs.filter(Boolean) as string[])).sort()
    return {
      needDepts: uniq(items.map(i => i.need_dept)),
      owners: uniq(items.flatMap(i => i.owners.map(o => o.person))),
    }
  }, [items])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return sorted.filter(it => {
      if (fSection && it.section !== fSection) return false
      if (fDept && it.need_dept !== fDept) return false
      if (fOwner && !it.owners.some(o => o.person === fOwner)) return false
      if (fState && !Object.values(it.months).includes(fState)) return false
      if (q && !itemSearchText(it).includes(q)) return false
      return true
    })
  }, [sorted, query, fSection, fDept, fOwner, fState])

  const filterActive = !!(query || fSection || fDept || fOwner || fState)

  const openEditor = (it: ActionPlanItem) => {
    setEditing(it)
    setDirty(false)
    // approval_date 在表單內為 Dayjs（DatePicker），ItemPatch 型別仍是 string，故此處略過型別檢查
    form.setFieldsValue({
      dept: dept ?? '',
      name: it.name, company: it.company, weight: it.weight, need_dept: it.need_dept, vendor: it.vendor,
      approval_date: it.approval_date && dayjs(it.approval_date).isValid() ? dayjs(it.approval_date) : null,
      members: it.members,
      owner_dept: it.owner_dept, remark: it.remark,
      owners: it.owners.length ? it.owners : [{ person: '', task: null }],
    } as any)
  }

  const createNew = async () => {
    if (!dept) { message.warning('請先選擇編輯部門'); return }
    const v = await createForm.validateFields()
    try {
      const it = await actionPlanApi.createItem(year, {
        dept,
        section: v.section,
        name: v.name.trim(),
        item_no: v.item_no?.trim() || null,
        company: v.company || null,
        need_dept: v.need_dept?.trim() || null,
        vendor: v.vendor?.trim() || null,
        owner_dept: v.owner_dept || dept,
        approval_date: v.approval_date ? v.approval_date.format('YYYY-MM-DD') : null,
      })
      setItems(prev => [...prev, it])
      setCreating(false)
      createForm.resetFields()
      message.success('已新增項目，接著請設定負責人與月份')
      openEditor(it)
    } catch (e: any) {
      message.error(e?.response?.data?.detail ?? '新增失敗')
    }
  }

  const save = async () => {
    if (!editing) return
    const values = await form.validateFields()
    const { dept: chosen, owners, approval_date: rawDate, ...fields } = values
    const approvalDate = rawDate as unknown as dayjs.Dayjs | null
    if (!chosen) { message.warning('請先選擇所屬部門'); return }
    try {
      let current = editing
      const cleanOwners = (owners ?? []).filter(o => o && o.person && o.person.trim())
      const ownersChanged = JSON.stringify(cleanOwners.map(o => [o.person.trim(), o.task ?? null])) !==
        JSON.stringify(editing.owners.map(o => [o.person, o.task ?? null]))
      if (ownersChanged) {
        current = await actionPlanApi.setOwners(editing.id, { dept: chosen, owners: cleanOwners })
      }
      const updated = await actionPlanApi.patchItem(current.id, {
        dept: chosen,
        ...fields,
        approval_date: approvalDate ? approvalDate.format('YYYY-MM-DD') : null,
      })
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

  const dropOn = async (targetId: number) => {
    const fromId = dragId.current
    dragId.current = null
    if (fromId === null || fromId === targetId) return
    if (!dept) { message.warning('請先選擇所屬部門'); return }
    const ids = sorted.map(i => i.id)
    const from = ids.indexOf(fromId)
    const to = ids.indexOf(targetId)
    if (from < 0 || to < 0) return
    ids.splice(from, 1)
    ids.splice(to, 0, fromId)
    const prev = items
    setItems(items.map(i => ({ ...i, sort_order: ids.indexOf(i.id) })))
    try {
      const list = await actionPlanApi.reorder(year, { dept, item_ids: ids })
      setItems(list)
    } catch (e: any) {
      setItems(prev)
      message.error(e?.response?.data?.detail ?? '排序失敗')
    }
  }

  const columns: ColumnsType<ActionPlanItem> = [
    {
      title: '', key: 'drag', width: 36,
      render: () => <HolderOutlined style={{ color: '#8c9bab', cursor: 'grab' }} />,
    },
    { title: '項次', dataIndex: 'item_no', width: 70 },
    {
      title: '區段', dataIndex: 'section', width: 96,
      render: (s: ActionPlanItem['section']) => <Tag color={SECTION_COLOR[s]}>{SECTION_LABEL[s]}</Tag>,
    },
    { title: '資訊2027年度專案項目', dataIndex: 'name', ellipsis: true },
    { title: '公司別', dataIndex: 'company', width: 110, render: (c: string | null) => c || '—' },
    { title: '需求部門', dataIndex: 'need_dept', width: 110 },
    { title: '需求簽呈核准日', dataIndex: 'approval_date', width: 130, render: (d: string | null) => d || '—' },
    {
      title: '專案負責人（執行項目）', key: 'owners', width: 220,
      render: (_: unknown, it) => (
        <Space size={[4, 4]} wrap>
          {it.owners.map((o, i) => (
            <Tag key={`${o.person}-${i}`} color="#1B3A5C">
              {o.person}{o.task ? `｜${o.task}` : ''}
            </Tag>
          ))}
        </Space>
      ),
    },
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
      {!loading && depts.length === 0 && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="您的帳號尚未設定所屬部門，無法編輯行動計劃。"
          description="請管理員到「使用者管理」為您的帳號指定所屬部門後，重新整理頁面。"
        />
      )}
      <Space wrap style={{ marginBottom: 12, width: '100%' }}>
        <Text>編輯部門：</Text>
        <Select
          style={{ width: 180 }}
          value={dept}
          onChange={setDept}
          options={depts.map(d => ({ value: d, label: d }))}
          placeholder="您沒有所屬部門"
          disabled={depts.length === 0}
        />
        <Button
          type="primary" icon={<PlusOutlined />} disabled={!dept}
          style={{ background: '#1B3A5C' }}
          onClick={() => { createForm.setFieldsValue({ section: 'project', owner_dept: dept }); setCreating(true) }}
        >
          新增項目
        </Button>
        <Input.Search
          allowClear
          placeholder="全文檢索：項目、部門、廠商、人員、執行項目、備註…"
          style={{ width: 340 }}
          value={query}
          onChange={e => setQuery(e.target.value)}
        />
        <Select
          allowClear placeholder="區段" style={{ width: 120 }} value={fSection}
          onChange={setFSection}
          options={[
            { value: 'project', label: '資訊專案' },
            { value: 'kpo', label: 'KPO' },
            { value: 'hold', label: '暫緩區' },
          ]}
        />
        <Select
          allowClear showSearch placeholder="需求部門" style={{ width: 140 }} value={fDept}
          onChange={setFDept} options={options.needDepts.map(d => ({ value: d, label: d }))}
        />
        <Select
          allowClear showSearch placeholder="負責人" style={{ width: 140 }} value={fOwner}
          onChange={setFOwner} options={options.owners.map(o => ({ value: o, label: o }))}
        />
        <Select
          allowClear placeholder="含某狀態月" style={{ width: 140 }} value={fState}
          onChange={setFState}
          options={(Object.keys(STATE_META) as MonthState[]).map(k => ({ value: k, label: STATE_META[k].label }))}
        />
        {filterActive && (
          <Button type="link" onClick={() => { setQuery(''); setFSection(undefined); setFDept(undefined); setFOwner(undefined); setFState(undefined) }}>
            清除篩選
          </Button>
        )}
        <Text type="secondary">{filtered.length} / {items.length} 列</Text>
      </Space>

      <Table<ActionPlanItem>
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={filtered}
        pagination={false}
        size="middle"
        scroll={{ x: 1200 }}
        onRow={(it) => ({
          draggable: !filterActive && !!dept,
          onDragStart: () => { dragId.current = it.id },
          onDragOver: (e) => { e.preventDefault() },
          onDrop: (e) => { e.preventDefault(); dropOn(it.id) },
          style: { cursor: !filterActive && dept ? 'grab' : 'default' },
        })}
      />
      {filterActive && (
        <Text type="secondary" style={{ fontSize: 12 }}>篩選中無法拖曳排序；請先清除篩選。</Text>
      )}

      <Modal
        open={creating}
        title="新增項目"
        okText="新增"
        cancelText="取消"
        onOk={createNew}
        onCancel={() => setCreating(false)}
      >
        <Form form={createForm} layout="vertical">
          <Form.Item name="section" label="區段" rules={[{ required: true, message: '請選擇區段' }]}>
            <Select options={[
              { value: 'project', label: '資訊專案' },
              { value: 'kpo', label: 'KPO' },
              { value: 'hold', label: '暫緩區' },
            ]} />
          </Form.Item>
          <Form.Item name="name" label="項目名稱" rules={[{ required: true, whitespace: true, message: '請輸入項目名稱' }]}>
            <Input.TextArea autoSize={{ minRows: 2, maxRows: 4 }} />
          </Form.Item>
          <Form.Item name="item_no" label="項次（選填）">
            <Input placeholder="例：7.7" />
          </Form.Item>
          <Form.Item name="company" label="公司別">
            <Select allowClear showSearch options={companies.map(c => ({ value: c, label: c }))} />
          </Form.Item>
          <Form.Item name="need_dept" label="需求部門">
            <Input />
          </Form.Item>
          <Form.Item name="owner_dept" label="負責部門">
            <Select allowClear showSearch options={depts.map(d => ({ value: d, label: d }))} />
          </Form.Item>
          <Form.Item name="vendor" label="協發廠商">
            <Input />
          </Form.Item>
          <Form.Item name="approval_date" label="需求簽呈核准日">
            <DatePicker style={{ width: '100%' }} format="YYYY-MM-DD" />
          </Form.Item>
          <Text type="secondary" style={{ fontSize: 12 }}>負責人與各月份進度，請於新增後在編輯視窗設定。</Text>
        </Form>
      </Modal>

      <Drawer
        open={!!editing}
        title={editing ? `${editing.item_no ?? ''} ${editing.name}` : ''}
        width={780}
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
              <Form.Item name="company" label="公司別">
                <Select allowClear placeholder="選擇公司別" options={companies.map(c => ({ value: c, label: c }))} />
              </Form.Item>
              <Form.Item name="weight" label="佔比"><Input /></Form.Item>
              <Form.Item name="need_dept" label="需求部門"><Input /></Form.Item>
              <Form.Item name="vendor" label="協發廠商"><Input /></Form.Item>
              <Form.Item name="approval_date" label="需求簽呈核准日">
                <DatePicker style={{ width: '100%' }} format="YYYY-MM-DD" />
              </Form.Item>

              <Typography.Text strong style={{ color: '#1B3A5C' }}>專案負責人（每人一列，執行項目自行填寫）</Typography.Text>
              <Form.List name="owners">
                {(fields, { add, remove }) => (
                  <div style={{ marginTop: 8, marginBottom: 16 }}>
                    {fields.map(f => (
                      <Space key={f.key} align="baseline" style={{ display: 'flex', marginBottom: 8 }}>
                        <Form.Item name={[f.name, 'person']} rules={[{ required: true, message: '請輸入人員' }]} style={{ marginBottom: 0 }}>
                          <AutoComplete
                            placeholder="選擇或輸入人員"
                            style={{ width: 180 }}
                            options={userNames.map(n => ({ value: n }))}
                            filterOption={(input, opt) => String(opt?.value ?? '').includes(input)}
                          />
                        </Form.Item>
                        <Form.Item name={[f.name, 'task']} style={{ marginBottom: 0 }}>
                          <Input placeholder="執行項目，例：程式設計" style={{ width: 260 }} />
                        </Form.Item>
                        <Button icon={<DeleteOutlined />} onClick={() => remove(f.name)} />
                      </Space>
                    ))}
                    <Button icon={<PlusOutlined />} onClick={() => add({ person: '', task: null })}>新增負責人</Button>
                  </div>
                )}
              </Form.List>

              <Form.Item name="members" label="專案成員"><Input.TextArea autoSize /></Form.Item>
              <Form.Item name="owner_dept" label="負責部門"><Input /></Form.Item>
              <Form.Item name="remark" label="備註">
                <RichTextEditor minHeight={140} placeholder="輸入備註（可用粗體、清單等格式）" />
              </Form.Item>
            </Form>

            <Typography.Title level={5} style={{ color: '#1B3A5C', marginTop: 8 }}>月份進度（即時儲存）</Typography.Title>
            {!dept && (
              <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="沒有所屬部門，無法更改月份進度。" />
            )}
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
