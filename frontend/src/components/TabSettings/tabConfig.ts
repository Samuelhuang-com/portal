/**
 * 頁簽設定（共用，2026-12-22）— 名稱、顯示／隱藏、順序。
 *
 * ★ 共用聲明：戰情 KPI（pages/WarRoom）與集團決策 Dashboard（pages/ExecWorkDashboard）共用本檔與
 *   components/TabSettings/TabSettingsModal.tsx；後端對應 services/tab_config.py。
 *   兩個模組各自以「設定 key」區分（後端 war_room.tab_config／exec_work_dashboard.tab_config），
 *   權限仍由各模組的 API 決定。改一處兩邊同步。
 */

export interface TabDef {
  key: string
  defaultLabel: string
}

/** 後端回傳的頁簽設定（labels 只含有自訂名稱者；order 為已存的順序，可能不含新頁簽） */
export interface TabConfig {
  labels:     Record<string, string>
  hidden:     string[]
  order:      string[]
  /** 功能開關（只有提供開關的模組才有內容；沒有紀錄＝關閉） */
  options?:   Record<string, boolean>
  updated_at: string | null
  updated_by: string | null
}

/** 儲存時送出的內容（labels 留空字串＝恢復預設名稱） */
export interface TabConfigBody {
  labels: Record<string, string | null>
  hidden: string[]
  order:  string[]
  options?: Record<string, boolean>
}

/**
 * 依設定排出全部頁簽的順序：已存順序在前（忽略已移除的 key），
 * 沒出現在已存順序裡的新頁簽依預設順序排在最後。
 */
export function orderAll(defaultKeys: string[], config: TabConfig | null): string[] {
  const saved = (config?.order ?? []).filter(k => defaultKeys.includes(k))
  const rest = defaultKeys.filter(k => !saved.includes(k))
  return [...saved, ...rest]
}

/** 排好順序的全部頁簽（含隱藏者），附 label 與 hidden 旗標，給編輯對話框用 */
export function resolveTabs<T extends TabDef>(defs: T[], config: TabConfig | null, defaultHidden: string[]) {
  const byKey = new Map(defs.map(d => [d.key, d] as const))
  const hidden = new Set(config?.hidden ?? defaultHidden)
  return orderAll(defs.map(d => d.key), config).map(k => {
    const d = byKey.get(k)!
    return { ...d, label: config?.labels[k] || d.defaultLabel, hidden: hidden.has(k) }
  })
}

/** 套用到已建好的 Tabs items：排序、過濾隱藏、覆寫名稱。items 的 key 必須對應 defs。 */
export function arrangeItems<T extends { key: string; label: unknown }>(
  items: T[], config: TabConfig | null, defaultHidden: string[],
): T[] {
  const byKey = new Map(items.map(i => [i.key, i] as const))
  const hidden = new Set(config?.hidden ?? defaultHidden)
  return orderAll(items.map(i => i.key), config)
    .filter(k => !hidden.has(k))
    .map(k => {
      const it = byKey.get(k)!
      return { ...it, label: config?.labels[k] || it.label }
    })
}
