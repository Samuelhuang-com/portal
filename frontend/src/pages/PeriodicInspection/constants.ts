import type { PeriodicInspResultStatus, PeriodicInspSite, PeriodicInspStatus } from '@/api/periodicInspection'
import { NAV_PAGE } from '@/constants/navLabels'

export const SITE_CONFIG: Record<PeriodicInspSite, { title: string; floorMapModule: string }> = {
  mall: { title: NAV_PAGE.mallPeriodicInspection,         floorMapModule: 'mall_periodic_inspection' },
  full: { title: NAV_PAGE.fullBuildingPeriodicInspection, floorMapModule: 'full_building_periodic_inspection' },
}

// 已完成=綠、進行中=藍、非本月=灰、待排程=黃（docs/PROTECTED.md 工作狀態色彩）
export const STATUS_COLOR: Record<PeriodicInspStatus, string> = {
  completed:   '#52C41A',
  in_progress: '#4BA8E8',
  overdue:     '#FF4D4F',
  scheduled:   '#1B3A5C',
  unscheduled: '#FAAD14',
  not_due:     '#999999',
}

export const RESULT_COLOR: Record<PeriodicInspResultStatus, string> = {
  normal:   '#52C41A',
  abnormal: '#FF4D4F',
  measure:  '#4BA8E8',
  '':       '#d9d9d9',
}
