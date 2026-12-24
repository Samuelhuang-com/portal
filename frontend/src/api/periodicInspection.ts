/**
 * 商場／全棟週期巡檢 API
 * Prefix: /api/v1/periodic-inspection/{site}
 */
import apiClient from '@/api/client'
import type { CalendarCellData } from '@/components/MonthlyCalendarGrid'

export type PeriodicInspSite = 'mall' | 'full'
export type PeriodicInspStatus = 'completed' | 'in_progress' | 'overdue' | 'scheduled' | 'unscheduled' | 'not_due'
export type PeriodicInspResultStatus = 'normal' | 'abnormal' | 'measure' | ''

export interface PeriodicInspKpi {
  total_items:     number
  due:             number
  completed:       number
  in_progress:     number
  overdue:         number
  pending:         number
  abnormal:        number
  completion_rate: number
}

export interface PeriodicInspGroup extends PeriodicInspKpi {
  key:         string
  floor:       string
  parent:      string
  label:       string
  system:      string
  frequencies: string[]
  latest_date: string
}

export interface PeriodicInspCalendarCell extends CalendarCellData {
  item_ids: string[]
}

export interface PeriodicInspDashboard {
  site:      PeriodicInspSite
  month:     string
  months:    string[]
  ragic_url: string
  kpi:       PeriodicInspKpi
  groups:    PeriodicInspGroup[]
  calendar:  {
    max_day: number
    rows:    { key: string; label: string; daily: Record<string, PeriodicInspCalendarCell> }[]
  }
}

export interface PeriodicInspItem {
  ragic_id:          string
  ragic_url:         string
  group_key:         string
  group_label:       string
  seq_no:            number
  floor:             string
  parent_item:       string
  child_item:        string
  frequency:         string
  exec_months:       number[]
  scheduled_date:    string
  schedule_end_date: string
  scheduler_name:    string
  inspector_name:    string
  status:            PeriodicInspStatus
  status_label:      string
  result_raw:        string
  result_status:     PeriodicInspResultStatus
  temperature:       string
  humidity:          string
  estimated_minutes: number
  actual_minutes:    number
}

export interface PeriodicInspWorklog {
  ragic_id:    string
  record_note: string
  start_time:  string
  end_time:    string
  staff_name:  string
  minutes:     number
}

export interface PeriodicInspItemDetail extends PeriodicInspItem {
  detail:   Record<string, string>
  worklogs: PeriodicInspWorklog[]
}

export interface PeriodicInspImage {
  url:      string
  filename: string
}

const base = (site: PeriodicInspSite) => `/periodic-inspection/${site}`

export async function fetchPeriodicInspDashboard(site: PeriodicInspSite, month: string): Promise<PeriodicInspDashboard> {
  const { data } = await apiClient.get<PeriodicInspDashboard>(`${base(site)}/dashboard`, { params: { month } })
  return data
}

export async function fetchPeriodicInspItems(site: PeriodicInspSite, month: string): Promise<PeriodicInspItem[]> {
  const { data } = await apiClient.get<PeriodicInspItem[]>(`${base(site)}/items`, { params: { month } })
  return data
}

export async function fetchPeriodicInspItem(site: PeriodicInspSite, id: string): Promise<PeriodicInspItemDetail> {
  const { data } = await apiClient.get<PeriodicInspItemDetail>(`${base(site)}/items/${id}`)
  return data
}

export async function fetchPeriodicInspImages(site: PeriodicInspSite, id: string): Promise<PeriodicInspImage[]> {
  const { data } = await apiClient.get<PeriodicInspImage[]>(`${base(site)}/items/${id}/db-images`)
  return data
}
