# 水電管理 → 月結與請款 → 電表請款：評估計劃

> 狀態：**評估計劃（尚未實作）**　｜　建立日期：2026-12-19　｜　資料基準：Portal 本機 DB 唯讀匯出（2025-12 ～ 2026-12）

## 1. 目標

1. 在 **水電管理 → 月結與請款** 頁新增 Tab「**電表請款**」。
2. 內容依 Portal 水電 `utility` 模組的資料（電表主檔、抄錶讀數、單價）計算，取代目前 Excel 人工計算。
3. 最終可**匯出 Excel**，版型必須與 `202610專櫃水電費計收表.xlsx` 的 `2026年電表` 工作表相同，且是**一年份一個檔（12 個月）**。

## 2. 已確認的決策（使用者回覆）

| # | 問題 | 決策 |
|---|------|------|
| 1 | 「抄錶」讀數是否為 Portal 月底讀數？12/25 基準從 Portal 取或手填？ | Portal 月底讀數；基準從 Portal 取 |
| 2 | 「\*1.14」是什麼？ | 找不到對應公式，**保留數據**；單價以 `utility/settings?period=2026-11&tab=tenants_power` 的「電錶與生效月份」對應月份為準 |
| 3 | 4/15、10/15 切換月如何拆？ | **保留夏季、非夏季兩列** |
| 4 | 10 月 `1-01` 公式 `=BU3-BU4` 錯誤？ | **修正**（匯出時不沿用錯誤公式） |
| 5 | 標題「25抄錶」、「2024012單價」要不要更正？ | 保留為歷史命名（屬歷史電費單價名稱，不改） |
| 6 | 快閃櫃、餐車、飯店空調是否納入？ | **不納入，仍手填** |
| 7 | 「整年一份」？ | 匯出 **一個檔、含 12 個月** |
| 8 | 已結案月份是否鎖定？ | **不鎖定** |
| 9 | 店家主檔是否已建？ | 已建；**缺的不補、不加** |

## 3. 現況盤點（唯讀匯出結果）

匯出檔：`Temp/utility_meter_billing_dump.json`（僅 SELECT，未寫入任何資料）

| 資料表 | 筆數 | 用途 |
|--------|------|------|
| `utility_meters`（kind = tenant_power / tenant_water） | 108（電 75 / 水 33） | 電表主檔；`excel_ref` 已記錄對應 Excel 儲存格 |
| `utility_tenant_names` | 42 | 店家名稱（含生效日） |
| `utility_tenant_prices` | 47 | 電費單價（夏季／非夏季）、生效日 |
| `utility_tenant_water_prices` | 34 | 水費單價 |
| `utility_sessions` | 50 | 每月抄錶批次（2025-12 ～ 2026-12） |
| `utility_readings` | 461 | 各錶每次抄錶讀數 |
| `utility_params` | 45 | 系統參數 |

- 43 家店（tenant_code 去重後）。
- 電表 `excel_ref` 範例：`202610專櫃水電費計收表.xlsx｜2026年電表!BU3／BU4` → 已有 Excel 與 Portal 的對應關係，可作為**對帳依據**。
- 資料表 `utility_excel_checkpoints` 已存在，可用來逐月比對 Portal 計算值與 Excel 值。

## 4. 現行 Excel 版型（`2026年電表`）

- 工作表尺寸 A1:DK79，**12 個月區塊，每月 8 欄**：`X/25抄錶`（2 欄：1MGL、1MEL）｜`N月使用度數`（2 欄）｜`單價`｜`N月收費度數`｜`N月收費`。
- 每家店 **2 列**：非夏季列（上）、夏季列（下）；每家店 **2 支錶**（MGL、MEL）。
- 使用度數 = 本月抄錶 − 上月抄錶（1 月基準為 12/25 抄錶）。
- 收費度數 = MGL 度數 + MEL 度數；收費 = `ROUND(單價 × 收費度數, 0)`。
- 單價：非夏季 **6.73**、夏季 **7.67**（與 DB `utility_tenant_prices` 的 price_nonsummer / price_summer 一致）。
- **跨列合計**：部分月份（如 `AK3`、`CA3`、`CH3`）的收費公式為 `ROUND(AI3*AJ3 + AI4*AJ4, 0)`，即把**非夏季列 + 夏季列合併成一筆收費**。計劃需保留此「同店同月合併收費」的邏輯。
- **已知錯誤**：10 月 `1-01` 的 `BW3 = BU3-BU4`、`BX3 = BV3-BV4` 應為本店 MGL/MEL 與上月的差值（使用者已決定修正）。

## 5. 建議設計

### 5.1 計算（後端）

- 新增 service（暫定 `backend/app/services/utility_meter_billing_service.py`）：
  - 讀取 `utility_readings` + `utility_sessions` + `utility_meters`，依月份、錶、夏/非夏（以 4/15、10/15 判定）算出**每錶每月度數**。
  - 使用度數 = 本月讀數 − 上月讀數；1 月基準取 2025-12 讀數；考慮 `multiplier`、`max_reading`（rollover）。
  - 單價依 `utility_tenant_prices` 取生效月份之值。
  - 收費：同店同月（夏／非夏分列）合併，`ROUND(單價 × 度數, 0)`。
- 不新增資料表：結果由讀數與單價即時計算（先不做快照）。若之後需要鎖定，再評估 `utility_bills`（已存在，`bill_type` + `data` JSON）。

### 5.2 API（後端）

- `GET /api/v1/utility/meter-billing?year=2026`：回傳 12 個月 × 店家 × 夏／非夏的明細與合計（前綴依 CLAUDE.md 使用 `/api/v1/`）。
- `GET /api/v1/utility/meter-billing/export?year=2026`：產出 Excel（見 §5.4）。
- Schema 用 Pydantic；所有端點掛 `Depends(get_current_user)` / `require_permission`。

### 5.3 前端

- 於 `月結與請款` 頁加入 Tab「電表請款」：年份選擇、表格（店家、夏／非夏、各月抄錶／度數／單價／收費）、匯出按鈕。
- API 呼叫統一放 `@/api/` 封裝；狀態用 `useState`。
- 若只是既有頁面新增 Tab，**沿用既有權限 key**；若新增獨立路由，依 CLAUDE.md §3 同步 `MainLayout.tsx`、`role_permissions.py`、`navLabels.ts`、`RagicConnections.tsx`（屬模組新增時才需要）。

### 5.4 匯出 Excel（版型一致）

- 以 `202610專櫃水電費計收表.xlsx` 為**樣板**載入（`openpyxl`），保留 `2026年水費` 工作表與版面、格式、欄寬、合併儲存格。
- 寫入 `2026年電表` 的抄錶值、單價與**公式**（與樣板同樣的公式結構），而非只寫數值，讓使用者開檔後仍可追蹤。
- 10 月 `1-01` 公式依 §2 第 4 點修正；`*1.14` 欄位保留原值。
- 產出為**一個檔、12 個月**。
- 匯出後以 LibreOffice 或 openpyxl 重算一次，比對與 Portal 計算值一致（見 §6）。

## 6. 驗證計劃

1. **逐月對帳**：Portal 計算的每店每月度數、收費 vs. Excel 既有值（2026-01 ～ 2026-10）；差異寫入 `utility_excel_checkpoints` 的 `known_diff` 並說明原因。
2. **樣板一致性**：匯出檔與 `202610…xlsx` 比對欄位、列數、儲存格位置與格式。
3. **跨列合併**：確認夏季列與非夏季列合併收費的金額與 Excel 相同。
4. **邊界**：4/15、10/15 切換月、rollover（讀數歸零）、缺讀數月份（應顯示「—」而非 0）。

## 7. 待確認 / 風險

- 11、12 月的 Excel 資料是否已有？目前匯出的讀數只到 2026-12，但 `utility_sessions` 中實際有資料的月份需在實作前確認（**待確認**）。
- 「25抄錶」等歷史欄名保留，不影響計算。
- 快閃櫃、餐車、飯店空調不納入，維持手填（與 §2 第 6 點一致）。
- 未鎖定已結案月份（§2 第 8 點）：若結案後讀數被改，匯出會跟著變動，需在畫面提示。

## 8. 實作順序（確認本計劃後開工）

1. 後端計算 service + 單元測試（用 dump 的資料做對帳）。
2. API `meter-billing` 與 `export`。
3. 前端 Tab「電表請款」。
4. 匯出樣板套用與 Excel 比對。
5. 文件更新：`README.md`、`docs/CHANGELOG.md`（含開發時間與 `> 路由：` 行）、`docs/TECH_SPEC.md`（新增計算與匯出方式）。
