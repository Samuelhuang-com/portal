/**
 * 使用者權限診斷 API（唯讀，僅系統管理員）
 * 對應後端 GET /api/v1/user-diagnosis/{user_id}
 */
import apiClient from '@/api/client'

export type CpScope = 'all' | 'own' | 'none'

export interface CyclePurchaseScope {
  companies: { code: string; name: string; visible: boolean }[]
  /** 未切換公司時看到的公司 */
  default_code: string | null
  departments: {
    id: number
    name: string
    company_code: string
    company_name: string
    company_visible: boolean
    via: string[]
  }[]
  list_scope: CpScope
  edit_scope: CpScope
  create_scope: CpScope
}

export interface UserDiagnosis {
  user_id: string
  email: string
  full_name: string
  is_active: boolean
  must_change_password: boolean
  roles: string[]
  departments: { id: number; name: string; company: string }[]
  /** 實際生效的權限；system_admin 為 ["*"] */
  permissions: string[]
  /** 角色有勾選的 key（尚未扣除「限系統管理員」鎖定） */
  granted_keys: string[]
  locked_keys: string[]
  definitions: { key: string; label: string; group: string }[]
  war_room_allowed: boolean
  utility_allowed: boolean
  staff_path_allowed: boolean
  cycle_purchase: CyclePurchaseScope
}

export async function fetchUserDiagnosis(userId: string): Promise<UserDiagnosis> {
  const res = await apiClient.get<UserDiagnosis>(`/user-diagnosis/${userId}`)
  return res.data
}
