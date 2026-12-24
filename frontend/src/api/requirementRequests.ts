/** 線上需求單 API（後端 routers/requirement_requests.py） */
import client from './client'

export type RequestKind = 'modify' | 'new'
export type ChartType = 'number' | 'bar' | 'line' | 'pie' | 'stack' | 'table'
export type Urgency = '高' | '中' | '低'

export interface RequestContent {
  problem: string
  expected: string
  acceptance: string
  users: string
  flow: { who: string; action: string }[]
  charts: { type: ChartType; question: string }[]
  has_calc: boolean
  formula: string
  example: string
  urgency: Urgency
  due_date: string | null
  urls: string[]
}

export interface RequestPayload {
  company_id: number
  department_id: number
  requester_name: string
  kind: RequestKind
  module_key: string
  module_name: string
  title: string
  content: RequestContent
}

export interface RequestSummary {
  id: number
  req_no: string | null
  status: string | null
  company_name: string
  department_name: string
  requester_name: string
  kind: RequestKind
  module_name: string
  title: string
  urgency: Urgency
  file_count: number
  has_reply: boolean
  created_at: string
  updated_at: string
}

export interface RequestFile {
  id: number
  name: string
  content_type: string
  size: number
  is_image: boolean
}

export interface RequestDetail extends RequestSummary {
  company_id: number
  department_id: number
  module_key: string
  content: RequestContent
  it_reply: string
  files: RequestFile[]
  full_text: string
  can_edit: boolean
  can_reply: boolean
}

export interface RequestMeta {
  visible_keys: string[]
  is_manager: boolean
  max_files: number
  max_file_mb: number
  allowed_ext: string[]
}

const BASE = '/requirement-requests'

export const requirementRequestsApi = {
  meta: () => client.get<RequestMeta>(`${BASE}/meta`).then((r) => r.data),
  list: () => client.get<RequestSummary[]>(BASE).then((r) => r.data),
  get: (id: number) => client.get<RequestDetail>(`${BASE}/${id}`).then((r) => r.data),
  create: (body: RequestPayload) => client.post<RequestDetail>(BASE, body).then((r) => r.data),
  update: (id: number, body: RequestPayload) =>
    client.put<RequestDetail>(`${BASE}/${id}`, body).then((r) => r.data),
  reply: (id: number, it_reply: string) =>
    client.put<RequestDetail>(`${BASE}/${id}/reply`, { it_reply }).then((r) => r.data),
  upload: (id: number, files: File[]) => {
    const form = new FormData()
    files.forEach((f) => form.append('files', f, f.name))
    return client
      .post<RequestDetail>(`${BASE}/${id}/files`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 180_000,
      })
      .then((r) => r.data)
  },
  removeFile: (id: number, fileId: number) =>
    client.delete<RequestDetail>(`${BASE}/${id}/files/${fileId}`).then((r) => r.data),
  fileBlob: (id: number, fileId: number) =>
    client
      .get<Blob>(`${BASE}/${id}/files/${fileId}`, { responseType: 'blob', timeout: 180_000 })
      .then((r) => r.data),
}
