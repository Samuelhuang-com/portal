/** 線上需求單：填寫／修改表單（目標 15 分鐘內填完） */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  Alert, Button, Card, Checkbox, Col, Collapse, DatePicker, Form, Image, Input, Radio, Row, Select,
  Space, Spin, Switch, TreeSelect, Typography, Upload, message,
} from 'antd'
import {
  ArrowLeftOutlined, DeleteOutlined, FileOutlined, InboxOutlined, MinusCircleOutlined, PlusOutlined,
} from '@ant-design/icons'
import dayjs from 'dayjs'
import { companiesApi, departmentsApi, type CompanyOption, type DepartmentOption } from '@/api/referenceData'
import { fetchMenuConfig, type MenuConfigItem } from '@/api/menuConfig'
import {
  requirementRequestsApi, type ChartType, type RequestContent, type RequestDetail,
  type RequestMeta, type RequestPayload,
} from '@/api/requirementRequests'
import { applyMenuConfig, filterMenuByPermissions, menuItems } from '@/components/Layout/MainLayout'
import { useAuthStore } from '@/stores/authStore'
import { CHART_OPTIONS, ServerFiles, errorText, fileSize } from './shared'

const { Title, Text } = Typography

interface ModuleNode { value: string; title: string; path: string; children?: ModuleNode[] }

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function toTree(items: any[], parent = ''): ModuleNode[] {
  return items.filter((i) => i?.key).map((i) => {
    const title = typeof i.label === 'string' ? i.label : String(i.key)
    const path = parent ? `${parent} > ${title}` : title
    return { value: i.key, title, path, children: i.children?.length ? toTree(i.children, path) : undefined }
  })
}

const findNode = (nodes: ModuleNode[], value: string): ModuleNode | undefined => {
  for (const n of nodes) {
    if (n.value === value) return n
    const hit = n.children && findNode(n.children, value)
    if (hit) return hit
  }
  return undefined
}

/** 表單值（畫面用）→ API 內容 */
interface FormValues {
  company_id?: number
  department_id?: number
  requester_name?: string
  kind: 'modify' | 'new'
  module_key?: string
  new_module_name?: string
  title?: string
  urgency: '高' | '中' | '低'
  due_date?: dayjs.Dayjs | null
  problem?: string
  expected?: string
  acceptance?: string
  users?: string
  flow?: { who?: string; action?: string }[]
  chart_types?: ChartType[]
  chart_questions?: Partial<Record<ChartType, string>>
  has_calc?: boolean
  formula?: string
  example?: string
  urls?: (string | undefined)[]
}

interface LocalFile { uid: string; file: File; preview: string }

const EMPTY: FormValues = { kind: 'modify', urgency: '中', urls: [''] }

function fromDetail(d: RequestDetail): FormValues {
  const c = d.content
  return {
    company_id: d.company_id, department_id: d.department_id, requester_name: d.requester_name,
    kind: d.kind, module_key: d.kind === 'modify' ? d.module_key : undefined,
    new_module_name: d.kind === 'new' ? d.module_name : undefined,
    title: d.title, urgency: c.urgency, due_date: c.due_date ? dayjs(c.due_date) : null,
    problem: c.problem, expected: c.expected, acceptance: c.acceptance, users: c.users,
    flow: c.flow, chart_types: c.charts.map((x) => x.type),
    chart_questions: Object.fromEntries(c.charts.map((x) => [x.type, x.question])),
    has_calc: c.has_calc, formula: c.formula, example: c.example,
    urls: c.urls.length ? c.urls : [''],
  }
}

export default function RequirementRequestForm() {
  const navigate = useNavigate()
  const { id } = useParams()
  const editId = id ? Number(id) : null
  const user = useAuthStore((s) => s.user)
  const draftKey = user?.id ? `requirement_request_draft_${user.id}` : ''

  const [form] = Form.useForm<FormValues>()
  const kind = Form.useWatch('kind', form)
  const companyId = Form.useWatch('company_id', form)
  const chartTypes = Form.useWatch('chart_types', form)
  const hasCalc = Form.useWatch('has_calc', form)

  const [ready, setReady] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [meta, setMeta] = useState<RequestMeta | null>(null)
  const [companies, setCompanies] = useState<CompanyOption[]>([])
  const [departments, setDepartments] = useState<DepartmentOption[]>([])
  const [menuConfig, setMenuConfig] = useState<MenuConfigItem[]>([])
  const [detail, setDetail] = useState<RequestDetail | null>(null)
  const [files, setFiles] = useState<LocalFile[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [restored, setRestored] = useState(false)
  // 新增成功但附件上傳失敗時，避免再按一次送出變成兩張單
  const savedId = useRef<number | null>(null)

  useEffect(() => {
    let alive = true
    Promise.all([
      requirementRequestsApi.meta(),
      companiesApi.options(),
      fetchMenuConfig().catch(() => [] as MenuConfigItem[]),
      editId ? requirementRequestsApi.get(editId) : Promise.resolve(null),
    ])
      .then(([m, co, cfg, d]) => {
        if (!alive) return
        setMeta(m)
        setCompanies(co.data)
        setMenuConfig(cfg)
        setDetail(d)
        setReady(true)
      })
      .catch((e) => { if (alive) setLoadError(errorText(e, '表單載入失敗，請重新整理')) })
    return () => { alive = false }
  }, [editId])

  // 帶入預設值：修改→原內容；新增→本機草稿，沒有草稿就帶姓名
  // 只帶一次：移除伺服器附件會換掉 detail，不可把使用者正在改的欄位蓋回去
  const filled = useRef(false)
  useEffect(() => {
    if (!ready || filled.current) return
    filled.current = true
    if (detail) { form.setFieldsValue(fromDetail(detail)); return }
    const raw = draftKey ? localStorage.getItem(draftKey) : null
    if (raw) {
      try {
        const v = JSON.parse(raw) as FormValues & { due_date?: string | null }
        form.setFieldsValue({ ...v, due_date: v.due_date ? dayjs(v.due_date) : null })
        setRestored(true)
        return
      } catch { /* 草稿壞掉就忽略 */ }
    }
    form.setFieldsValue({ requester_name: user?.full_name || '' })
  }, [ready, detail, form, draftKey, user?.full_name])

  useEffect(() => {
    if (!companyId) { setDepartments([]); return }
    let alive = true
    departmentsApi.options(companyId)
      .then((r) => { if (alive) setDepartments(r.data) })
      .catch(() => { if (alive) message.error('部門清單載入失敗') })
    return () => { alive = false }
  }, [companyId])

  const moduleTree = useMemo(() => {
    if (!meta) return []
    const perms = new Map(menuConfig.map((c) => [c.menu_key, c.permission_key]))
    const applied = menuConfig.length ? applyMenuConfig(menuItems, menuConfig) : menuItems
    return toTree(filterMenuByPermissions(applied, meta.visible_keys, perms))
  }, [meta, menuConfig])

  const saveDraft = () => {
    if (editId || !draftKey) return
    try { localStorage.setItem(draftKey, JSON.stringify(form.getFieldsValue(true))) } catch { /* 空間不足 */ }
  }

  const clearDraft = () => {
    if (draftKey) localStorage.removeItem(draftKey)
  }

  // 附件：選檔、拖放、Ctrl+V 貼圖
  const filesRef = useRef<LocalFile[]>([])
  filesRef.current = files
  useEffect(() => () => { filesRef.current.forEach((f) => f.preview && URL.revokeObjectURL(f.preview)) }, [])

  const existing = detail?.files.length ?? 0
  const addFiles = useCallback((incoming: File[]) => {
    if (!meta) return
    const next = [...filesRef.current]
    for (const file of incoming) {
      const ext = `.${file.name.split('.').pop()?.toLowerCase() ?? ''}`
      if (!meta.allowed_ext.includes(ext)) { message.warning(`不支援的檔案類型：${file.name}`); continue }
      if (file.size > meta.max_file_mb * 1024 * 1024) {
        message.warning(`檔案超過 ${meta.max_file_mb}MB：${file.name}`); continue
      }
      if (existing + next.length >= meta.max_files) { message.warning(`最多 ${meta.max_files} 個附件`); break }
      next.push({
        uid: `${Date.now()}-${Math.random()}`,
        file,
        preview: file.type.startsWith('image/') ? URL.createObjectURL(file) : '',
      })
    }
    filesRef.current = next
    setFiles(next)
  }, [meta, existing])

  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const images = Array.from(e.clipboardData?.items ?? [])
        .filter((i) => i.kind === 'file' && i.type.startsWith('image/'))
        .map((i) => i.getAsFile())
        .filter((f): f is File => !!f)
      if (!images.length) return
      e.preventDefault()
      addFiles(images.map((f, i) => {
        const ext = f.type === 'image/jpeg' ? 'jpg' : f.type.split('/')[1]
        return new File([f], `貼圖-${dayjs().format('HHmmss')}-${i + 1}.${ext}`, { type: f.type })
      }))
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [addFiles])

  const removeLocal = (uid: string) => {
    const hit = files.find((f) => f.uid === uid)
    if (hit?.preview) URL.revokeObjectURL(hit.preview)
    setFiles(files.filter((f) => f.uid !== uid))
  }

  const removeServerFile = async (fileId: number) => {
    if (!editId) return
    try {
      setDetail(await requirementRequestsApi.removeFile(editId, fileId))
    } catch (e) {
      message.error(errorText(e, '移除失敗'))
    }
  }

  const submit = async (v: FormValues) => {
    const node = v.kind === 'modify' && v.module_key ? findNode(moduleTree, v.module_key) : undefined
    // 修改舊單時，原模組可能已不在可選清單（被鎖定或下架），沿用原名稱
    const moduleName = v.kind === 'new'
      ? v.new_module_name!.trim()
      : node?.path ?? (detail && v.module_key === detail.module_key ? detail.module_name : '')
    if (!moduleName) { message.warning('請重新選擇模組'); return }

    const content: RequestContent = {
      problem: v.problem!, expected: v.expected!, acceptance: v.acceptance!, users: v.users ?? '',
      flow: (v.flow ?? []).filter((s) => s?.who?.trim() || s?.action?.trim())
        .map((s) => ({ who: s.who ?? '', action: s.action ?? '' })),
      charts: (v.chart_types ?? []).map((t) => ({ type: t, question: v.chart_questions?.[t] ?? '' })),
      has_calc: !!v.has_calc,
      formula: v.has_calc ? v.formula ?? '' : '',
      example: v.has_calc ? v.example ?? '' : '',
      urgency: v.urgency,
      due_date: v.due_date ? v.due_date.format('YYYY-MM-DD') : null,
      urls: (v.urls ?? []).map((u) => u?.trim() ?? '').filter(Boolean),
    }
    const payload: RequestPayload = {
      company_id: v.company_id!, department_id: v.department_id!, requester_name: v.requester_name!,
      kind: v.kind, module_key: v.kind === 'modify' ? v.module_key! : '', module_name: moduleName,
      title: v.title!, content,
    }

    setSubmitting(true)
    try {
      const target = editId ?? savedId.current
      const saved = target
        ? await requirementRequestsApi.update(target, payload)
        : await requirementRequestsApi.create(payload)
      savedId.current = saved.id
      clearDraft()
      if (files.length) {
        try {
          await requirementRequestsApi.upload(saved.id, files.map((f) => f.file))
        } catch (e) {
          message.error(`需求單已儲存（${saved.req_no}），但附件上傳失敗：${errorText(e, '請再按一次送出')}`, 8)
          return
        }
      }
      message.success(`已送出，編號 ${saved.req_no}`)
      navigate(`/requirement-requests?open=${saved.id}`)
    } catch (e) {
      message.error(errorText(e, '送出失敗，內容還在畫面上，請再試一次'))
    } finally {
      setSubmitting(false)
    }
  }

  if (loadError) return <div style={{ padding: 24 }}><Alert type="error" message={loadError} showIcon /></div>
  if (!ready) return <div style={{ padding: 48, textAlign: 'center' }}><Spin /></div>
  if (detail && !detail.can_edit) {
    return <div style={{ padding: 24 }}><Alert type="warning" message="這張需求單已受理，不能再修改" showIcon /></div>
  }

  const required = (label: string) => [{ required: true, whitespace: true, message: `請填寫${label}` }]

  return (
    <div style={{ padding: 24, maxWidth: 960, margin: '0 auto' }}>
      <Space style={{ marginBottom: 8 }}>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate('/requirement-requests')}>返回清單</Button>
        <Title level={4} style={{ margin: 0 }}>{editId ? `修改需求單 ${detail?.req_no ?? ''}` : '填寫需求單'}</Title>
      </Space>
      <Text type="secondary" style={{ display: 'block', marginBottom: 16 }}>
        約 15 分鐘。有 * 的才必填，其他知道多少寫多少；不知道就寫「不知道」。
      </Text>
      {restored && (
        <Alert
          type="info" showIcon closable style={{ marginBottom: 16 }}
          message="已帶回上次沒送出的內容（附件需重新加入）"
          action={(
            <Button size="small" onClick={() => {
              clearDraft(); setRestored(false); form.resetFields()
              form.setFieldsValue({ requester_name: user?.full_name || '' })
            }}>清空重填</Button>
          )}
        />
      )}

      <Form form={form} layout="vertical" initialValues={EMPTY} onFinish={submit} onValuesChange={saveDraft}
        scrollToFirstError={{ block: 'center' }}>
        <Card size="small" title="1. 您是誰" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item name="company_id" label="公司別" rules={[{ required: true, message: '請選公司別' }]}>
                <Select placeholder="請選擇" options={[
                  ...companies.map((c) => ({ value: c.id, label: c.label })),
                  ...(detail && !companies.some((c) => c.id === detail.company_id)
                    ? [{ value: detail.company_id, label: detail.company_name }] : []),
                ]} onChange={() => { form.setFieldValue('department_id', undefined) }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="department_id" label="部門" rules={[{ required: true, message: '請選部門' }]}>
                <Select placeholder={companyId ? '請選擇' : '請先選公司別'} disabled={!companyId} showSearch
                  optionFilterProp="label" options={[
                    ...departments.map((d) => ({ value: d.id!, label: d.label })),
                    ...(detail && companyId === detail.company_id && !departments.some((d) => d.id === detail.department_id)
                      ? [{ value: detail.department_id, label: detail.department_name }] : []),
                  ]} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="requester_name" label="姓名" rules={required('姓名')}>
                <Input maxLength={60} />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        <Card size="small" title="2. 要做什麼" style={{ marginBottom: 16 }}>
          <Form.Item name="kind" label="類型" rules={[{ required: true }]}>
            <Radio.Group>
              <Radio.Button value="modify">修改現行模組</Radio.Button>
              <Radio.Button value="new">新增功能</Radio.Button>
            </Radio.Group>
          </Form.Item>
          {kind === 'new' ? (
            <Form.Item name="new_module_name" label="新功能名稱" rules={required('新功能名稱')}>
              <Input maxLength={120} placeholder="例：訪客停車登記" />
            </Form.Item>
          ) : (
            <Form.Item name="module_key" label="要改哪一個模組或頁面" rules={[{ required: true, message: '請選模組' }]}>
              <TreeSelect treeData={moduleTree} showSearch treeNodeFilterProp="title" placeholder="可輸入關鍵字搜尋"
                dropdownStyle={{ maxHeight: 360, overflow: 'auto' }} />
            </Form.Item>
          )}
          <Form.Item name="title" label="一句話標題" rules={required('標題')}>
            <Input maxLength={200} placeholder="例：商場報修要能看各樓層完成率" />
          </Form.Item>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item name="urgency" label="急迫度">
                <Radio.Group options={['高', '中', '低']} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item name="due_date" label="希望上線日">
                <DatePicker style={{ width: '100%' }} />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        <Card size="small" title="3. 說清楚" style={{ marginBottom: 16 }}>
          <Form.Item name="problem" label="現在怎麼做、哪裡不方便" rules={required('現在的問題')}>
            <Input.TextArea autoSize={{ minRows: 3 }} maxLength={2000}
              placeholder="例：每月初從 Ragic 匯出，用 Excel 手算完成率，常漏掉跨月結案的單" />
          </Form.Item>
          <Form.Item name="expected" label="希望變成怎樣" rules={required('希望的結果')}>
            <Input.TextArea autoSize={{ minRows: 3 }} maxLength={3000}
              placeholder="例：選月份就看到各樓層件數與完成率，點一下看未完成清單" />
          </Form.Item>
          <Form.Item name="acceptance" label="做到什麼算完成（您會怎麼檢查）" rules={required('完成標準')}>
            <Input.TextArea autoSize={{ minRows: 2 }} maxLength={2000}
              placeholder="例：選 11 月，件數和 Ragic 清單一樣；沒資料的月份顯示「本月無資料」" />
          </Form.Item>
        </Card>

        <Card size="small" title="4. 補充（選填，有圖表或計算請打開）" style={{ marginBottom: 16 }}>
          <Collapse
            ghost
            defaultActiveKey={detail ? ['charts', 'calc', 'flow'] : []}
            items={[
              {
                key: 'charts', label: '要看圖表或報表', forceRender: true,
                children: (
                  <>
                    <Form.Item name="chart_types">
                      <Checkbox.Group style={{ width: '100%' }}>
                        <Row gutter={[8, 8]}>
                          {CHART_OPTIONS.map((c) => (
                            <Col xs={24} sm={12} md={8} key={c.type}>
                              <Checkbox value={c.type}>
                                <Space size={4}>{c.icon}<Text strong>{c.label}</Text></Space>
                                <div><Text type="secondary" style={{ fontSize: 12 }}>{c.hint}</Text></div>
                              </Checkbox>
                            </Col>
                          ))}
                        </Row>
                      </Checkbox.Group>
                    </Form.Item>
                    {(chartTypes ?? []).map((t) => (
                      <Form.Item key={t} name={['chart_questions', t]} rules={required('這張圖要回答的問題')}
                        label={`${CHART_OPTIONS.find((c) => c.type === t)?.label}要回答什麼問題`}>
                        <Input maxLength={300} placeholder="例：本月哪個樓層報修最多？" />
                      </Form.Item>
                    ))}
                  </>
                ),
              },
              {
                key: 'calc', label: '有需要計算的數字', forceRender: true,
                children: (
                  <>
                    <Form.Item name="has_calc" label="畫面上有「算出來」的數字嗎" valuePropName="checked">
                      <Switch checkedChildren="有" unCheckedChildren="沒有" />
                    </Form.Item>
                    {hasCalc && (
                      <>
                        <Form.Item name="formula" label="怎麼算（用中文寫）" rules={required('算法')}>
                          <Input.TextArea autoSize={{ minRows: 2 }} maxLength={2000}
                            placeholder="例：完成率＝已結案件數 ÷ 本月報修件數（作廢不算，依報修日期歸月）" />
                        </Form.Item>
                        <Form.Item name="example" label="舉一個實際例子和您算出的答案" rules={required('驗算範例')}>
                          <Input.TextArea autoSize={{ minRows: 2 }} maxLength={2000}
                            placeholder="例：11 月有 A、B、C、D 四件，D 作廢，A、B 結案，完成率 2÷3＝66.7%" />
                        </Form.Item>
                      </>
                    )}
                  </>
                ),
              },
              {
                key: 'flow', label: '作業流程與使用者', forceRender: true,
                children: (
                  <>
                    <Form.Item name="users" label="誰會用、多久用一次">
                      <Input maxLength={300} placeholder="例：工務主管，每週一" />
                    </Form.Item>
                    <Form.List name="flow">
                      {(fields, { add, remove }) => (
                        <>
                          {fields.map((f, i) => (
                            <Row gutter={8} key={f.key} align="middle">
                              <Col flex="28px"><Text type="secondary">{i + 1}.</Text></Col>
                              <Col flex="160px">
                                <Form.Item name={[f.name, 'who']}><Input maxLength={60} placeholder="誰做" /></Form.Item>
                              </Col>
                              <Col flex="auto">
                                <Form.Item name={[f.name, 'action']}>
                                  <Input maxLength={500} placeholder="做什麼；退回或做錯時怎麼辦" />
                                </Form.Item>
                              </Col>
                              <Col flex="32px">
                                <Form.Item><MinusCircleOutlined onClick={() => remove(f.name)} /></Form.Item>
                              </Col>
                            </Row>
                          ))}
                          {fields.length < 15 && (
                            <Button type="dashed" icon={<PlusOutlined />} onClick={() => add({})}>加一個步驟</Button>
                          )}
                        </>
                      )}
                    </Form.List>
                  </>
                ),
              },
            ]}
          />
        </Card>

        <Card size="small" title="5. 附件、貼圖、參考網站（選填）" style={{ marginBottom: 16 }}>
          {detail && detail.files.length > 0 && (
            <div style={{ marginBottom: 12 }}>
              <ServerFiles requestId={detail.id} files={detail.files} onRemove={(f) => removeServerFile(f.id)} />
            </div>
          )}
          <Upload.Dragger
            multiple showUploadList={false} accept={meta?.allowed_ext.join(',')}
            beforeUpload={(file) => { addFiles([file]); return Upload.LIST_IGNORE }}
          >
            <p className="ant-upload-drag-icon"><InboxOutlined /></p>
            <p>點一下選檔、把檔案拖進來，或直接按 Ctrl+V 貼上螢幕截圖</p>
            <p><Text type="secondary">
              圖片、PDF、Word、Excel、PowerPoint、TXT、CSV；每個 {meta?.max_file_mb}MB 內，最多 {meta?.max_files} 個
            </Text></p>
          </Upload.Dragger>
          {files.length > 0 && (
            <Image.PreviewGroup>
              <Space wrap align="start" style={{ marginTop: 12 }}>
                {files.map((f) => (
                  <div key={f.uid} style={{ width: 130, textAlign: 'center' }}>
                    {f.preview
                      ? <Image src={f.preview} width={120} height={90} style={{ objectFit: 'cover' }} />
                      : <FileOutlined style={{ fontSize: 40, color: '#4BA8E8', height: 90, lineHeight: '90px' }} />}
                    <Text ellipsis={{ tooltip: f.file.name }} style={{ display: 'block', fontSize: 12 }}>
                      {f.file.name}
                    </Text>
                    <Text type="secondary" style={{ fontSize: 12 }}>{fileSize(f.file.size)}</Text>
                    <Button size="small" type="link" danger icon={<DeleteOutlined />} onClick={() => removeLocal(f.uid)} />
                  </div>
                ))}
              </Space>
            </Image.PreviewGroup>
          )}

          <div style={{ marginTop: 16, marginBottom: 8 }}><Text>參考網站</Text></div>
          <Form.List name="urls">
            {(fields, { add, remove }) => (
              <>
                {fields.map((f) => (
                  <Row gutter={8} key={f.key}>
                    <Col flex="auto">
                      <Form.Item name={f.name} rules={[{
                        pattern: /^\s*(https?:\/\/\S+)?\s*$/i, message: '請貼 http:// 或 https:// 開頭的網址',
                      }]}>
                        <Input maxLength={1000} placeholder="https://" />
                      </Form.Item>
                    </Col>
                    <Col flex="32px">
                      <Form.Item><MinusCircleOutlined onClick={() => remove(f.name)} /></Form.Item>
                    </Col>
                  </Row>
                ))}
                {fields.length < 10 && (
                  <Button type="dashed" icon={<PlusOutlined />} onClick={() => add('')}>加一個網址</Button>
                )}
              </>
            )}
          </Form.List>
        </Card>

        <Space>
          <Button type="primary" htmlType="submit" loading={submitting}>{editId ? '儲存修改' : '送出需求單'}</Button>
          <Button onClick={() => navigate('/requirement-requests')}>取消</Button>
          {!editId && <Text type="secondary">沒送出前，文字會暫存在這台電腦</Text>}
        </Space>
      </Form>
    </div>
  )
}
