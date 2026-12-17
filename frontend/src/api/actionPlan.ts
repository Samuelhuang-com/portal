/**
 * 行動計劃 API — /api/v1/action-plan/*（backend app/routers/action_plan.py）
 * 中文名稱：行動計劃　英文名稱：Action Plan　前端路由：/action-plan
 */
import apiClient from '@/api/client'

export type MonthState = 'planned' | 'done' | 'deferred'

export interface ActionPlanVersion {
  id: number
  plan_year: number
  version_no: number | null
  status: 'draft' | 'published'
  based_on_version_id: number | null
  note: string | null
  published_by: string | null
  published_at: string | null
}

export interface ActionPlanItem {
  id: number
  item_key: string
  section: 'project' | 'kpo' | 'hold'
  item_no: string | null
  name: string
  company: string | null
  weight: string | null
  need_dept: string | null
  vendor: string | null
  approval_date: string | null
  owner: string | null
  members: string | null
  owner_dept: string | null
  remark: string | null
  sort_order: number
  months: Record<string, MonthState>
  owners: OwnerRow[]
}

export interface OwnerRow {
  person: string
  task: string | null
}

export interface ItemPatch {
  dept: string
  name?: string | null
  company?: string | null
  weight?: string | null
  need_dept?: string | null
  vendor?: string | null
  approval_date?: string | null
  members?: string | null
  owner_dept?: string | null
  remark?: string | null
}

export interface ChangeLogRow {
  id: number
  item_key: string
  field: string
  old: string | null
  new: string | null
  dept: string | null
  by: string | null
  at: string
}

export interface DashboardMonth {
  ym: string
  planned: number
  done: number
  deferred: number
  total: number
  rate: number
  cum_rate: number
}

export interface DashboardSection {
  section: 'project' | 'kpo' | 'hold'
  items: number
  planned: number
  done: number
  deferred: number
  total: number
  rate: number
}

export interface DashboardOwner {
  person: string
  items: number
  planned: number
  done: number
  deferred: number
  total: number
  rate: number
}

export interface DashboardData {
  by_owner: DashboardOwner[]
  version_id: number
  version_no: number | null
  item_count: number
  totals: { planned: number; done: number; deferred: number; total: number; rate: number }
  by_month: DashboardMonth[]
  by_section: DashboardSection[]
}

const BASE = '/action-plan'

export const actionPlanApi = {
  companies: () => apiClient.get<string[]>(`${BASE}/companies`).then(r => r.data),
  userOptions: () =>
    apiClient.get<{ value: string; label: string }[]>('/users/options').then(r => r.data),
  myDepartments: () => apiClient.get<{ departments: string[] }>(`${BASE}/my-departments`).then(r => r.data.departments),
  state: (year: number) =>
    apiClient.get<{ draft: ActionPlanVersion; published: ActionPlanVersion[] }>(`${BASE}/years/${year}/state`).then(r => r.data),
  draftItems: (year: number) =>
    apiClient.get<{ version: ActionPlanVersion; items: ActionPlanItem[] }>(`${BASE}/years/${year}/draft/items`).then(r => r.data),
  createItem: (year: number, body: {
    dept: string; section: 'project' | 'kpo' | 'hold'; name: string; item_no?: string | null; company?: string | null;
    need_dept?: string | null; vendor?: string | null; approval_date?: string | null; owner_dept?: string | null;
  }) => apiClient.post<ActionPlanItem>(`${BASE}/years/${year}/draft/items`, body).then(r => r.data),
  patchItem: (itemId: number, body: ItemPatch) =>
    apiClient.put<ActionPlanItem>(`${BASE}/items/${itemId}`, body).then(r => r.data),
  setOwners: (itemId: number, body: { dept: string; owners: OwnerRow[] }) =>
    apiClient.put<ActionPlanItem>(`${BASE}/items/${itemId}/owners`, body).then(r => r.data),
  reorder: (year: number, body: { dept: string; item_ids: number[] }) =>
    apiClient.put<{ items: ActionPlanItem[] }>(`${BASE}/years/${year}/draft/order`, body).then(r => r.data.items),
  setMonths: (itemId: number, body: { dept: string; months: string[]; state: MonthState | null }) =>
    apiClient.put<ActionPlanItem>(`${BASE}/items/${itemId}/months-bulk`, body).then(r => r.data),
  publish: (year: number, note: string | null) =>
    apiClient.post<ActionPlanVersion>(`${BASE}/years/${year}/publish`, { note }).then(r => r.data),
  copyToDraft: (year: number, versionId: number) =>
    apiClient.post<ActionPlanVersion>(`${BASE}/years/${year}/copy/${versionId}`).then(r => r.data),
  versionItems: (versionId: number) =>
    apiClient.get<{ version: ActionPlanVersion; items: ActionPlanItem[] }>(`${BASE}/versions/${versionId}/items`).then(r => r.data),
  versionChanges: (versionId: number) =>
    apiClient.get<ChangeLogRow[]>(`${BASE}/versions/${versionId}/changes`).then(r => r.data),
  dashboard: (year: number, f: { versionId?: number; ymFrom?: string; ymTo?: string; section?: string; owner?: string } = {}) =>
    apiClient.get<DashboardData>(`${BASE}/years/${year}/dashboard`, {
      params: {
        ...(f.versionId ? { version_id: f.versionId } : {}),
        ...(f.ymFrom ? { ym_from: f.ymFrom } : {}),
        ...(f.ymTo ? { ym_to: f.ymTo } : {}),
        ...(f.section ? { section: f.section } : {}),
        ...(f.owner ? { owner: f.owner } : {}),
      },
    }).then(r => r.data),
  exportExcel: (versionId: number) =>
    apiClient.get(`${BASE}/versions/${versionId}/export`, { responseType: 'blob' }).then(r => r.data as Blob),
}
