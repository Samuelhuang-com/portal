/**
 * 權限診斷：算出某位使用者的每個選單是否看得到，以及原因。
 * 可見與否一律以側邊欄實際使用的 applyMenuConfig()／filterMenuByPermissions() 為準，
 * 這裡只負責解釋原因，不另寫一套可見規則。
 */
import type { MenuConfigItem } from '@/api/menuConfig'
import type { UserDiagnosis } from '@/api/userDiagnosis'
import { menuItems, applyMenuConfig, filterMenuByPermissions } from '@/components/Layout/MainLayout'

export type MenuStatus = 'visible' | 'blocked' | 'hidden'

export interface MenuDiagnosisRow {
  key: string
  path: string
  status: MenuStatus
  reason: string
}

type Keys = string[]
const WAR_ROOM_KEYS = ['/war-room', '/war-room-v2']

const toKeys = (v: string | string[] | null | undefined): Keys => (!v ? [] : Array.isArray(v) ? v : [v])
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const staticKeys = (item: any): Keys => toKeys(item.permissionKeys ?? item.permissionKey)
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const labelOf = (item: any): string => (typeof item.label === 'string' ? item.label : item.key)

export function diagnoseMenus(d: UserDiagnosis, configs: MenuConfigItem[]): MenuDiagnosisRow[] {
  const dbPermMap = new Map<string, string | null>(configs.map((c) => [c.menu_key, c.permission_key]))
  const applied = configs.length > 0 ? applyMenuConfig(menuItems, configs) : menuItems

  const collect = (items: any[], into: Set<string>) => { // eslint-disable-line @typescript-eslint/no-explicit-any
    items.forEach((i) => { into.add(i.key); if (i.children) collect(i.children, into) })
    return into
  }
  const visible = collect(filterMenuByPermissions(applied, d.permissions, dbPermMap), new Set())

  const defs = new Map(d.definitions.map((x) => [x.key, x]))
  const nameOf = (k: string) => {
    const def = defs.get(k)
    return def ? `${def.group}／${def.label}` : k
  }
  const passes = (keys: Keys) =>
    keys.length === 0 || d.permissions.includes('*') || keys.some((k) => d.permissions.includes(k))

  const whyDenied = (keys: Keys): string => {
    if (keys.every((k) => k === 'system_admin_only')) return '僅系統管理員可用'
    if (d.roles.length === 0) return '此使用者未指派任何角色'
    const lockedGranted = keys.filter((k) => d.granted_keys.includes(k) && d.locked_keys.includes(k))
    if (lockedGranted.length) {
      return `角色已勾選，但模組被設為「限系統管理員」：${lockedGranted.map(nameOf).join('、')}`
    }
    const lockNote = keys.every((k) => d.locked_keys.includes(k)) ? '（此模組目前也設為「限系統管理員」）' : ''
    return `角色未勾選權限${keys.length > 1 ? '（任一即可）' : ''}：${keys.map(nameOf).join('、')}${lockNote}`
  }

  const rows: MenuDiagnosisRow[] = []
  const seen = new Set<string>()

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const walk = (items: any[], parents: string[], parentDenied: Keys | null) => {
    items.forEach((item) => {
      seen.add(item.key)
      const path = [...parents, labelOf(item)]
      const db = dbPermMap.get(item.key)
      const keys = db != null ? [db] : staticKeys(item)
      const denied = parentDenied ?? (passes(keys) ? null : keys)

      if (Array.isArray(item.children) && item.children.length > 0) {
        walk(item.children, path, denied)
        return
      }

      const row = { key: item.key, path: path.join(' › ') }
      if (!visible.has(item.key)) {
        rows.push({ ...row, status: 'hidden', reason: denied ? whyDenied(denied) : '上層選單未顯示' })
      } else if (WAR_ROOM_KEYS.includes(item.key) && !d.war_room_allowed) {
        rows.push({ ...row, status: 'hidden', reason: 'Email 不在白名單（.env WAR_ROOM_ALLOWED_EMAILS）' })
      } else if (item.key.startsWith('/utility/') && !d.utility_allowed) {
        rows.push({ ...row, status: 'blocked', reason: 'Email 不在白名單（.env UTILITY_ALLOWED_EMAILS），進入後讀不到資料' })
      } else if (item.key.startsWith('/cycle-purchase/') && !d.cycle_purchase.companies.some((c) => c.visible)) {
        rows.push({ ...row, status: 'blocked', reason: '角色未勾選任何「週採可見公司」，進入後讀不到資料' })
      } else if (db != null && !passes(staticKeys(item))) {
        // 選單管理改過權限 key，但頁面本身仍檢查程式內建的 key
        rows.push({ ...row, status: 'blocked', reason: `選單看得到，但頁面可能顯示「存取被拒絕」。${whyDenied(staticKeys(item))}` })
      } else {
        rows.push({ ...row, status: 'visible', reason: '' })
      }
    })
  }
  walk(applied, [], null)

  // 選單管理設為隱藏的項目：對所有人都不顯示，不在 applied 內
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const walkHidden = (items: any[], parents: string[]) => {
    items.forEach((item) => {
      const path = [...parents, labelOf(item)]
      if (Array.isArray(item.children) && item.children.length > 0) walkHidden(item.children, path)
      else if (!seen.has(item.key)) {
        rows.push({
          key: item.key, path: path.join(' › '), status: 'hidden',
          reason: '「選單管理」已設為隱藏（所有人都看不到）',
        })
      }
    })
  }
  walkHidden(menuItems, [])

  return rows
}
