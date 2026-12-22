/**
 * 集團決策 Dashboard 頁簽定義（2026-12-22）— key 與後端 routers/exec_work_table.py 的 EXEC_TAB_KEYS 一致。
 * defaultLabel 為預設名稱；頁簽名稱、顯示／隱藏、順序由「編輯頁簽」（系統管理員）存在後端。
 * 「人員動態」只有白名單帳號才有，由頁面另行過濾（同 staff-path 的既有規則）。
 */
export const EXEC_TAB_DEFS = [
  { key: 'overview', defaultLabel: '集團工務概覽' },
  { key: 'journal', defaultLabel: '工作日誌' },
  { key: 'staff-path', defaultLabel: '人員動態' },
  { key: 'work-table', defaultLabel: '排班執行表' },
  { key: 'methodology', defaultLabel: '統計基準說明' },
] as const
