/**
 * 技術教學 — 課程資料
 *
 * 只放公司內網、給接手的工程師看。
 * ⚠️ 這個檔案會打包進前端，不可寫入密碼、金鑰、連線字串或真實資料。
 * 程式碼片段是從 Portal 原始碼節錄（2026-12-23～25），原檔改版時要一起更新。
 */

export interface CodeSample {
  file: string
  code: string
  notes: string[]
}

export interface Lesson {
  id: string
  title: string
  goal: string
  learn: string[]
  /** 這一課會經過的層，依序 */
  flow: string[]
  steps: { text: string; command?: string }[]
  expected: string
  samples: CodeSample[]
  pitfalls: string[]
}

export interface Track {
  key: string
  name: string
  desc: string
  color: string
  /** 尚未寫好的課只有 id 與標題 */
  lessons: { id: string; title: string }[]
}

export const TRACKS: Track[] = [
  {
    key: 'intro', name: '入門', desc: '環境、全貌、第一次修改', color: '#1B3A5C',
    lessons: [
      { id: '00', title: '準備環境' },
      { id: '01', title: 'Portal 全貌' },
      { id: '02', title: '本機啟動' },
      { id: '03', title: '第一次修改與提交' },
    ],
  },
  {
    key: 'python', name: 'Python 與 FastAPI', desc: '後端 API', color: '#2f855a',
    lessons: [
      { id: 'P1', title: '看懂 Portal 的 Python' },
      { id: 'P2', title: '第一支 API' },
      { id: 'P3', title: '資料驗證（Pydantic）' },
      { id: 'P4', title: '分層與依賴注入' },
      { id: 'P5', title: '登入與權限' },
      { id: 'P6', title: '操作紀錄與錯誤處理' },
      { id: 'P7', title: '測試' },
    ],
  },
  {
    key: 'db', name: '資料庫（PostgreSQL）', desc: 'SQL、模型、migration', color: '#2b6cb0',
    lessons: [
      { id: 'D1', title: 'SQL 基礎' },
      { id: 'D2', title: 'SQLAlchemy 模型與查詢' },
      { id: 'D3', title: '彙總與效能' },
      { id: 'D4', title: '改資料表（Alembic）' },
      { id: 'D5', title: '鎖與同步互斥' },
      { id: 'D6', title: '備份與還原' },
    ],
  },
  {
    key: 'ragic', name: 'Ragic 整合與排程', desc: '同步、排程、對數字', color: '#b7791f',
    lessons: [
      { id: 'R1', title: 'Ragic 表單與欄位對應' },
      { id: 'R2', title: '讀懂一支同步程式' },
      { id: 'R3', title: '同步工具與排程' },
      { id: 'R4', title: '對數字' },
    ],
  },
  {
    key: 'ts', name: 'TypeScript 與 React', desc: 'TSX 前端', color: '#0987a0',
    lessons: [
      { id: 'T1', title: 'TypeScript 與 TSX 語法' },
      { id: 'T2', title: '元件與狀態' },
      { id: 'T3', title: '呼叫 API' },
      { id: 'T4', title: '路由、選單與權限鍵' },
      { id: 'T5', title: '登入狀態（Zustand）' },
      { id: 'T6', title: 'Ant Design 5' },
      { id: 'T7', title: '打包與端對端測試' },
    ],
  },
  {
    key: 'css', name: 'CSS 與版面', desc: '樣式與響應式', color: '#97266d',
    lessons: [
      { id: 'C1', title: 'CSS 基礎' },
      { id: 'C2', title: '行內樣式與品牌色' },
      { id: 'C3', title: '手機版與響應式' },
    ],
  },
  {
    key: 'adv', name: '進階功能（選修）', desc: '匯出、圖表、3D、AI', color: '#6b46c1',
    lessons: [
      { id: 'X1', title: '匯出 Excel、PowerPoint、Word' },
      { id: 'X2', title: '圖表、行事曆與關聯圖' },
      { id: 'X3', title: '地圖與 3D 巡檢城市' },
      { id: 'X4', title: 'AI 功能串接' },
    ],
  },
  {
    key: 'ops', name: '部署與維運', desc: '上線、排錯、安全', color: '#c53030',
    lessons: [
      { id: 'O1', title: '測試區到正式區' },
      { id: 'O2', title: '服務啟停與健康檢查' },
      { id: 'O3', title: '排錯案例' },
      { id: 'O4', title: '安全' },
    ],
  },
  {
    key: 'final', name: '結業專題', desc: '從零做一個模組', color: '#4a5568',
    lessons: [{ id: 'Z1', title: '從零做一個小模組' }],
  },
]

export const LESSONS: Record<string, Lesson> = {
  '00': {
    id: '00',
    title: '準備環境',
    goal: '裝好開發 Portal 需要的工具，並確認版本。',
    learn: ['Python 虛擬環境', 'Node.js 與 npm', 'Git', '.env 的角色'],
    flow: ['你的電腦', 'Python（後端）', 'Node.js（前端）', 'PostgreSQL（資料）'],
    steps: [
      { text: '安裝 Python 3.11 或 3.12（正式區更新腳本兩者都認得）。', command: 'python --version' },
      { text: '安裝 Node.js（LTS 版）。', command: 'node -v' },
      { text: '安裝 PostgreSQL 與 Git。', command: 'git --version' },
      { text: '安裝後端套件。', command: String.raw`cd backend
pip install -r requirements.txt` },
      { text: '安裝前端套件。', command: String.raw`cd frontend
npm install` },
      { text: '向系統管理員取得測試區用的 backend/.env。這個檔案不進 Git，也不要貼到任何文件或聊天。' },
    ],
    expected: '三個版本指令都印出版本號，兩個安裝指令沒有紅字錯誤。',
    samples: [
      {
        file: '.gitignore（節錄）',
        code: String.raw`venv/
.env
.env.*
!.env.example

node_modules/
dist/`,
        notes: [
          '.env 放資料庫位置與 Ragic 金鑰，每台機器各自一份。',
          '套件資料夾與打包結果都能重新產生，所以不進版本控制。',
        ],
      },
    ],
    pitfalls: [
      '新機器少裝 alembic 時，資料庫結構更新會失敗。以 requirements.txt 為準安裝。',
      'docs/TECH_SPEC.md 的版本表已過時，版本以 requirements.txt 與 package.json 為準。',
    ],
  },
  '01': {
    id: '01',
    title: 'Portal 全貌',
    goal: '知道按下一個按鈕之後，資料經過哪些地方。',
    learn: ['前後端分離', 'REST API', '資料快照', '資料夾地圖'],
    flow: ['瀏覽器（React 頁面）', 'frontend/src/api', '/api/v1（FastAPI router）', 'service', 'PostgreSQL'],
    steps: [
      { text: '打開 frontend/src/pages/Memos/List.tsx，找到畫面。' },
      { text: '打開 frontend/src/api/memos.ts，找到它呼叫的網址。' },
      { text: '打開 backend/app/routers/memos.py，找到接這個網址的函式。' },
      { text: '打開 backend/app/services/memo_service.py，找到查資料庫的程式。' },
      { text: '打開 backend/app/models/memo.py，找到資料表定義。' },
    ],
    expected: '你能不看提示，依序說出上面五個檔案各做什麼。',
    samples: [
      {
        file: '資料夾地圖',
        code: String.raw`portal/
├─ backend/app/
│  ├─ routers/    接收 API 請求
│  ├─ services/   商業邏輯、Ragic 同步
│  ├─ models/     資料表定義
│  ├─ schemas/    請求與回應格式
│  └─ core/       設定、資料庫、安全
├─ frontend/src/
│  ├─ pages/      各功能頁面
│  ├─ api/        呼叫後端的函式
│  ├─ router/     網址對應頁面
│  └─ components/ 共用元件與版型
└─ sync_tool.py   桌面同步工具`,
        notes: [
          'Ragic 是作業系統，Portal 把資料同步成快照後做查詢、報表與整合。',
          '多數畫面讀資料庫，不即時呼叫 Ragic。',
        ],
      },
    ],
    pitfalls: ['資料夾裡有檔名帶 -SamuelHuang 的副本與 .bak 檔，不是系統實際載入的檔案，不要改錯份。'],
  },
  '02': {
    id: '02',
    title: '本機啟動',
    goal: '在自己的電腦跑起後端與前端。',
    learn: ['uvicorn', 'Vite 開發伺服器', 'proxy', 'port'],
    flow: ['瀏覽器 :5300', 'Vite（proxy /api）', 'uvicorn :8000', 'PostgreSQL'],
    steps: [
      { text: '啟動後端。', command: String.raw`cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000` },
      { text: '另開一個終端機啟動前端。', command: String.raw`cd frontend
npm run dev` },
      { text: '瀏覽器打開 http://127.0.0.1:5300，用你的測試帳號登入。' },
      { text: '打開 http://127.0.0.1:8000/api/docs 看 API 清單（只有開發模式有）。' },
    ],
    expected: '看到登入頁，登入後側邊選單出現。API 文件頁列出「公告系統」等分類。',
    samples: [
      {
        file: 'frontend/vite.config.ts（節錄）',
        code: String.raw`const proxy = {
  '/api': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
}

export default defineConfig({
  server: { host: '127.0.0.1', port: 5300, strictPort: true, proxy },
})`,
        notes: [
          '前端只打 /api，Vite 代為轉給後端，所以瀏覽器不會遇到跨網域限制。',
          'strictPort：5300 被占用時直接失敗，不會自動換一個。',
        ],
      },
    ],
    pitfalls: [
      'start-dev.bat 的提示文字寫 5173，實際以 vite.config.ts 的 5300 為準。',
      '畫面出現新面板但沒資料，通常是後端沒重啟。',
    ],
  },
  '03': {
    id: '03',
    title: '第一次修改與提交',
    goal: '改一個畫面上的字，確認後提交到 Git。',
    learn: ['熱更新', 'git status', 'git diff', 'git commit'],
    flow: ['修改 .tsx', 'Vite 熱更新', '瀏覽器確認', 'git commit（main）'],
    steps: [
      { text: '打開 frontend/src/pages/Memos/List.tsx，把標題「公告牆」改成「公告牆（練習）」。' },
      { text: '回瀏覽器看公告牆，畫面會自動更新。' },
      { text: '查看改了什麼。', command: String.raw`git status
git diff frontend/src/pages/Memos/List.tsx` },
      { text: '這是練習，還原它。', command: 'git restore frontend/src/pages/Memos/List.tsx' },
      { text: '正式修改時，只加入自己改的檔案再提交。', command: String.raw`git add <你改的檔案>
git commit -m "fix(memos): 說明改了什麼"` },
    ],
    expected: '還原後 git status 不再列出 List.tsx。',
    samples: [
      {
        file: '提交訊息的寫法（本專案慣例）',
        code: String.raw`feat(header-weather): 天氣圖示動畫與基本設定開關
fix(exec-work-dashboard): 隱藏「異常提醒」區塊`,
        notes: [
          'feat 是新功能，fix 是修正；括號內是模組名稱。',
          '每次改程式還要更新 README.md 與 docs/CHANGELOG.md（見 CLAUDE.md）。',
        ],
      },
    ],
    pitfalls: [
      '不要用 git add -A：資料夾裡常有其他人還沒提交的檔案。',
      '出現 index.lock 時，先確認沒有其他 git 工具在執行。',
    ],
  },
  P1: {
    id: 'P1',
    title: '看懂 Portal 的 Python',
    goal: '用一個很短的檔案，認識後端最常出現的語法。',
    learn: ['import', '函式與 return', '型別標註', 'docstring', '裝飾器', '例外'],
    flow: ['終端機', 'python', 'app.core.time', '印出台灣時間'],
    steps: [
      { text: '打開 backend/app/core/time.py，找出 import、常數、函式各在哪裡。' },
      { text: '在 backend 資料夾執行這個函式。', command: String.raw`cd backend
python -c "from app.core.time import twnow; print(twnow())"` },
      { text: '在 routers/memos.py 找裝飾器 @router.get，說出它裝飾哪個函式。' },
      { text: '在 routers/memos.py 找 raise HTTPException，說出什麼情況會回 404。' },
    ],
    expected: '印出一個台灣時間，格式像 2026-12-25 08:07:04.792423。',
    samples: [
      {
        file: 'backend/app/core/time.py（節錄）',
        code: String.raw`from datetime import datetime, timedelta, timezone

# 台灣時間常數（UTC+8）
TW_TZ = timezone(timedelta(hours=8))


def twnow() -> datetime:
    """回傳台灣當地時間，不含時區資訊（naive datetime）。"""
    return datetime.now(TW_TZ).replace(tzinfo=None)`,
        notes: [
          'from … import … 把別處寫好的東西拿來用。',
          '全大寫的名稱（TW_TZ）習慣上代表常數。',
          '-> datetime 是型別標註：告訴讀的人和工具回傳什麼，執行時不會強制。',
          '三個引號包住的說明叫 docstring。',
          '縮排決定程式區塊，不能隨意增減空格。',
        ],
      },
      {
        file: 'backend/app/routers/memos.py（節錄）',
        code: String.raw`@router.get("/{memo_id}", response_model=MemoDetail, summary="公告詳情")
def get_memo(memo_id: str, ...):
    detail = svc.get_memo(memo_id, current_user, db)
    if detail is None:
        raise HTTPException(status_code=404, detail="公告不存在或無權限查閱")
    return detail`,
        notes: [
          '@ 開頭的是裝飾器：在函式外面多加一層行為，這裡是登記成 API。',
          'raise 拋出例外，後面的程式不再執行。',
          '判斷「沒有值」用 is None。',
        ],
      },
    ],
    pitfalls: [
      '要在 backend 資料夾執行，否則會出現 No module named app。',
      '時間一律用 twnow()，不要用 datetime.utcnow()，否則會差 8 小時。',
    ],
  },
  P2: {
    id: 'P2',
    title: '第一支 API',
    goal: '看懂「公告清單」這支 API 從網址到回應的寫法。',
    learn: ['APIRouter', '裝飾器', 'Query 參數', 'Depends', 'response_model'],
    flow: ['GET /api/v1/memos', 'main.py 掛載 router', 'routers/memos.py', 'memo_service', 'JSON 回應'],
    steps: [
      { text: '啟動後端，打開 http://127.0.0.1:8000/api/docs，展開「公告系統」的清單 API。' },
      { text: '按 Authorize 貼上你的測試帳號權杖（登入後在瀏覽器 localStorage 的 access_token），再按 Try it out 執行。權杖不要貼給別人。' },
      { text: '把 per_page 改成 2 執行，觀察錯誤訊息（下限是 5）。' },
      { text: '把 per_page 改成 5，再看回應裡的 total、page、items。' },
    ],
    expected: 'per_page=2 回 422 驗證錯誤；per_page=5 回 200，items 最多 5 筆。',
    samples: [
      {
        file: 'backend/app/main.py（節錄）',
        code: String.raw`API_PREFIX = "/api/v1"

app.include_router(
    memos.router,
    prefix=f"{API_PREFIX}/memos",
    tags=["公告系統"],
)`,
        notes: ['每個模組是一個 router，在 main.py 掛上網址前綴。所有 API 都以 /api/v1 開頭。'],
      },
      {
        file: 'backend/app/routers/memos.py（節錄）',
        code: String.raw`router = APIRouter()

@router.get("", response_model=MemoListResponse, summary="公告清單")
def list_memos(
    q: str = Query("", description="關鍵字（主旨/內文/作者）"),
    visibility: str = Query("all", description="all|org|restricted"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=5, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return svc.list_memos(
        user=current_user, db=db, q=q,
        visibility=visibility, page=page, per_page=per_page,
    )`,
        notes: [
          '@router.get 把函式登記成 GET 端點。',
          'Query(…, ge=5, le=100) 由 FastAPI 自動檢查範圍，不合就回 422。',
          'Depends 代表「呼叫我之前先準備好」：登入者與資料庫連線。',
          '函式用 def 而不是 async def，因為資料庫存取是同步的。',
          'router 只收參數與回應，查詢邏輯放在 service。',
        ],
      },
    ],
    pitfalls: [
      '在 async def 裡直接呼叫同步的 db.query() 會卡住整個伺服器，本專案修過這個問題。',
      '新增端點後記得檢查權限：只有 get_current_user 代表任何登入者都能呼叫。',
    ],
  },
  P3: {
    id: 'P3',
    title: '資料驗證（Pydantic）',
    goal: '看懂 schema 怎麼決定 API 收什麼、回什麼。',
    learn: ['BaseModel', '必填與預設值', 'Optional', 'response_model', '422 錯誤'],
    flow: ['請求 JSON', 'MemoCreate 檢查', 'router', 'MemoDetail 過濾', '回應 JSON'],
    steps: [
      { text: '打開 backend/app/schemas/memo.py，找出哪些欄位必填。' },
      { text: '建立一個只有標題的資料，看其他欄位的預設值。', command: String.raw`cd backend
python -c "from app.schemas.memo import MemoCreate; print(MemoCreate(title='測試'))"` },
      { text: '故意不給標題，讀懂錯誤訊息。', command: 'python -c "from app.schemas.memo import MemoCreate; MemoCreate()"' },
      { text: '把 visibility 給成 abc，觀察有沒有被擋。', command: String.raw`python -c "from app.schemas.memo import MemoCreate; print(MemoCreate(title='x', visibility='abc').visibility)"` },
    ],
    expected: '第一個指令印出 visibility 為 org；第二個指令出現 title Field required；第三個指令印出 abc，沒有被擋。',
    samples: [
      {
        file: 'backend/app/schemas/memo.py（節錄）',
        code: String.raw`class MemoCreate(BaseModel):
    title: str
    body: str = ""
    visibility: str = "org"      # org | restricted
    doc_no: str = ""
    recipient: str = ""


class MemoUpdate(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None`,
        notes: [
          '沒有預設值的欄位就是必填。',
          'MemoUpdate 全部是 Optional：只送要改的欄位。',
          '型別寫 str 只檢查是不是文字。要限制只能是某幾個值，得另外用 Literal 或驗證器。',
          'models 定義資料表，schemas 定義 API 的進出格式，兩者分開。',
        ],
      },
      {
        file: 'backend/app/routers/memos.py（節錄）',
        code: String.raw`def create_memo(payload: MemoCreate, ...):
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="標題不得為空")`,
        notes: ['型別檢查擋不掉「只有空白的標題」，這種業務規則要自己寫。'],
      },
    ],
    pitfalls: ['回應多了欄位卻沒出現在前端，多半是 response_model 的 schema 沒有加那個欄位。'],
  },
  P4: {
    id: 'P4',
    title: '分層與依賴注入',
    goal: '知道 router、service、model 各放什麼，以及 Depends 做了什麼。',
    learn: ['router', 'service', 'Depends', 'Session', 'commit 與 rollback'],
    flow: ['router（收參數）', 'get_db / get_current_user', 'service（規則）', 'model', '資料庫'],
    steps: [
      { text: '在 routers/memos.py 找 delete_memo，看它只做哪兩件事。' },
      { text: '在 services/memo_service.py 找 delete_memo，看權限規則寫在哪裡。' },
      { text: '在 core/database.py 找 get_db，說出成功與失敗各做什麼。' },
    ],
    expected: '你能說出：router 把 service 的結果轉成 HTTP 狀態碼；能不能刪由 service 決定。',
    samples: [
      {
        file: 'backend/app/routers/memos.py（節錄）',
        code: String.raw`def delete_memo(
    memo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ok, err = svc.delete_memo(memo_id, current_user, db)
    if not ok:
        raise HTTPException(status_code=403 if err == "permission_denied" else 404, detail=err)
    return {"ok": True}`,
        notes: [
          'Depends(get_db) 由 FastAPI 在每個請求呼叫，函式裡直接拿到可用的 db。',
          '同一個請求裡，get_current_user 與端點拿到的是同一個 db。',
          'router 不寫規則，只把結果翻成狀態碼。',
        ],
      },
      {
        file: 'backend/app/services/memo_service.py（節錄）',
        code: String.raw`def delete_memo(memo_id: str, user: User, db: Session) -> tuple[bool, str]:
    m = db.query(Memo).filter(Memo.id == memo_id).first()
    if not m:
        return False, "not_found"
    if m.author_id != user.id and not _is_admin(user, db):
        return False, "permission_denied"
    db.delete(m)
    db.commit()
    return True, ""`,
        notes: [
          'service 不認識 HTTP，只回傳成功與否，方便其他程式重用與測試。',
          '只有作者或管理者能刪。',
        ],
      },
    ],
    pitfalls: ['router 與 service 裡用 Depends(get_db) 給的 db，不要自己開 SessionLocal()（同步程式與背景寫入除外）。'],
  },
  P5: {
    id: 'P5',
    title: '登入與權限',
    goal: '看懂登入後每個請求怎麼確認「你是誰」和「你能做什麼」。',
    learn: ['JWT', '密碼雜湊', '401 與 403', '角色', 'permission_key'],
    flow: ['登入', '簽發 JWT', '請求帶 Bearer', 'get_current_user', 'require_permission', '端點'],
    steps: [
      { text: '打開 backend/app/core/security.py，找簽發與驗證權杖的兩個函式。' },
      { text: '打開 backend/app/dependencies.py，找 get_current_user 裡三種拒絕的情況。' },
      { text: '在 routers/role_permissions.py 搜尋 memos_view，看權限清單的格式。' },
      { text: '檢查 routers/memos.py 用的是哪一個依賴，想一想這代表誰能呼叫。' },
    ],
    expected: '你能說出 401 與 403 的差別，並指出公告 API 只要求「已登入」，可見範圍與能否修改由 service 判斷。',
    samples: [
      {
        file: 'backend/app/dependencies.py（節錄）',
        code: String.raw`def require_permission(permission_key: str):
    def checker(
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        permissions = get_user_permissions(current_user.id, db)
        if "*" in permissions:          # system_admin
            return current_user
        if permission_key not in permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"權限不足（需要 {permission_key}）",
            )
        return current_user

    return checker`,
        notes: [
          '401：不知道你是誰（權杖無效、過期、帳號停用）。403：知道你是誰，但不給做。',
          '函式回傳函式：require_permission("x") 產生一個專門檢查 x 的依賴。',
          '用法：Depends(require_permission("settings_users_manage"))。',
          '前端隱藏選單不算權限控管，後端端點也要檢查。',
        ],
      },
      {
        file: 'backend/app/core/security.py（節錄）',
        code: String.raw`def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)`,
        notes: [
          '資料庫只存雜湊值，沒有人能從中讀回密碼。',
          '簽章金鑰放在 .env，不寫在程式裡。',
        ],
      },
    ],
    pitfalls: [
      '只寫 Depends(get_current_user) 代表任何登入者都能呼叫。敏感資料要改用 require_permission 或 is_system_admin。',
      '新增 permission_key 時，role_permissions.py 與選單要用同一個字串。',
    ],
  },
  P6: {
    id: 'P6',
    title: '操作紀錄與錯誤處理',
    goal: '知道每個 API 請求留下什麼紀錄，出錯時怎麼查。',
    learn: ['Middleware', 'HTTPException', 'rollback', 'logging', '背景寫入'],
    flow: ['請求', 'AuditMiddleware', '端點', '回應', '背景寫入 api_access_logs'],
    steps: [
      { text: '打開 backend/app/middleware/audit_middleware.py，找出哪些路徑不記錄。' },
      { text: '開一次公告牆，再到「系統設定 → 使用監控」找這次的存取。' },
      { text: '在 API 文件頁查一個不存在的公告編號，看狀態碼與訊息。' },
      { text: '看啟動後端的終端機，找到同一個請求的那一行。' },
    ],
    expected: '不存在的公告回 404；使用監控看得到公告模組的存取紀錄。',
    samples: [
      {
        file: 'backend/app/middleware/audit_middleware.py（節錄）',
        code: String.raw`t0 = time.monotonic()
response = await call_next(request)
response_ms = int((time.monotonic() - t0) * 1000)

# 不等待寫入完成，不拖慢回應
asyncio.create_task(_write_log(
    user_id=user_id,
    module=module,
    method=method,
    path=path,
    status_code=response.status_code,
    response_ms=response_ms,
    ...
))`,
        notes: [
          'middleware 包在所有端點外層，所以不用每支 API 各寫一次。',
          '寫紀錄失敗只記 log，不影響使用者。',
          '實際寫入丟到執行緒池，避免資料庫等待時卡住整個伺服器。',
        ],
      },
      {
        file: 'backend/app/core/database.py（節錄）',
        code: String.raw`try:
    yield db
    db.commit()
except Exception:
    db.rollback()
    raise`,
        notes: ['端點丟出例外時復原未提交的變更，再把例外往外丟。已經 commit 的部分不會復原。'],
      },
    ],
    pitfalls: [
      '不要用空的 except 吞掉錯誤。本專案曾因此三週寫不進資料卻沒人發現。',
      'log 不可以印出密碼、權杖或連線字串。',
    ],
  },
  P7: {
    id: 'P7',
    title: '測試',
    goal: '會跑後端測試，並看懂一支測試的結構。',
    learn: ['pytest', 'assert', 'parametrize', 'pytest.raises', '純函式'],
    flow: ['pytest', 'tests/test_sql_guard.py', 'core/sql_guard.check_sql', '通過或失敗'],
    steps: [
      { text: '安裝 pytest（它不在 requirements.txt 裡）。', command: 'pip install pytest' },
      { text: '只跑 SQL 安全檢查這一支。', command: String.raw`cd backend
python -m pytest tests/test_sql_guard.py -q` },
      { text: '練習：在 ALLOWED_SELECT 加一行 "SELECT 2"，再跑一次，通過數多 1。' },
      { text: '還原練習的修改。', command: 'git restore tests/test_sql_guard.py' },
    ],
    expected: '最後一行顯示全部 passed（2026-12-25 為 105 項），沒有 failed。',
    samples: [
      {
        file: 'backend/tests/test_sql_guard.py（節錄）',
        code: String.raw`from app.core.sql_guard import SqlGuardError, check_sql

BLOCKED = [
    "DROP TABLE audit_cells",
    "TRUNCATE audit_cells",
    "DELETE FROM audit_cells WHERE 1=1",
]


@pytest.mark.parametrize("sql", BLOCKED)
def test_blocked(sql):
    with pytest.raises(SqlGuardError):
        check_sql(sql)`,
        notes: [
          '檔名與函式名以 test_ 開頭，pytest 才會找到。',
          'parametrize 讓同一個測試跑清單裡的每一筆。',
          'pytest.raises 表示「這裡一定要出錯，沒出錯就算失敗」。',
          '被測的函式不碰資料庫與網路，最容易測。寫規則時盡量拆成這樣的函式。',
        ],
      },
    ],
    pitfalls: ['不要拿正式區或測試區的資料庫跑會寫入資料的測試。'],
  },
  T2: {
    id: 'T2',
    title: '元件與狀態',
    goal: '看懂公告牆清單頁怎麼記住資料、何時重新讀取。',
    learn: ['函式元件', 'useState', 'useCallback', 'useEffect', 'Table columns'],
    flow: ['MemoListPage', 'useState', 'load()', 'fetchMemos()', 'Table'],
    steps: [
      { text: '打開 frontend/src/pages/Memos/List.tsx，數一數有幾個 useState。' },
      { text: '瀏覽器按 F12 開 Network，在公告牆按「搜尋」，找到 memos 請求。' },
      { text: '練習：把 perPage 的 20 改成 5，看清單與請求參數的變化。' },
      { text: '看完還原。', command: 'git restore frontend/src/pages/Memos/List.tsx' },
    ],
    expected: 'Network 裡看到 per_page=5，表格最多 5 列。',
    samples: [
      {
        file: 'frontend/src/pages/Memos/List.tsx（節錄）',
        code: String.raw`const [loading, setLoading] = useState(false)
const [items,   setItems]   = useState<MemoListItem[]>([])
const [q,       setQ]       = useState('')

const load = useCallback(async (p = page) => {
  setLoading(true)
  try {
    const res = await fetchMemos({ q, visibility, page: p, per_page: perPage })
    setItems(res.items)
    setTotal(res.total)
    setPage(p)
  } catch {
    setItems([])
  } finally {
    setLoading(false)
  }
}, [q, visibility, page, perPage])

useEffect(() => { load(1) }, [])`,
        notes: [
          'useState 的值一改變，React 就重畫用到它的畫面。',
          'load 負責讀資料；finally 保證轉圈一定會停。',
          '空陣列的 useEffect 只在頁面第一次出現時執行。',
          '元件不直接用 axios，一律呼叫 src/api 裡的函式。',
        ],
      },
      {
        file: 'frontend/src/api/memos.ts（節錄）',
        code: String.raw`const BASE = '/memos'

export async function fetchMemos(filters: MemoFilters = {}): Promise<MemoListResponse> {
  const { data } = await apiClient.get<MemoListResponse>(BASE, { params: filters })
  return data
}`,
        notes: ['apiClient 已設好 /api/v1 前綴、登入權杖與 401 導回登入頁（見 api/client.ts）。'],
      },
    ],
    pitfalls: ['改了下拉選單不會自動重查，要按「搜尋」。這頁的 useEffect 只在開頁時執行。'],
  },
  D2: {
    id: 'D2',
    title: 'SQLAlchemy 模型與查詢',
    goal: '看懂一張資料表怎麼用 Python 定義與查詢。',
    learn: ['ORM 模型', '欄位型別', 'filter', '分頁', 'Session'],
    flow: ['memo_service', 'Session（get_db）', 'Memo 模型', 'memos 資料表'],
    steps: [
      { text: '打開 backend/app/models/memo.py，對照欄位與畫面上的欄位。' },
      { text: '以系統管理員進「系統設定 → SQL 查詢工具」，在測試區執行唯讀查詢。', command: String.raw`SELECT title, visibility, created_at
FROM memos
ORDER BY created_at DESC
LIMIT 5;` },
      { text: '打開公告牆，比對前 5 筆是否一致。' },
    ],
    expected: '查詢結果的前幾筆標題，與公告牆最上面幾則相同。',
    samples: [
      {
        file: 'backend/app/models/memo.py（節錄）',
        code: String.raw`class Memo(Base):
    __tablename__ = "memos"

    id         = Column(String(36),  primary_key=True, default=_new_uuid)
    title      = Column(String(255), nullable=False, default="")
    body       = Column(Text,        nullable=False, default="")
    visibility = Column(String(20),  nullable=False, default="org")
    author_id  = Column(String(36),  nullable=False, default="")
    created_at = Column(DateTime,    nullable=False, default=_now)`,
        notes: [
          '一個類別對應一張表，一個 Column 對應一個欄位。',
          '時間用 twnow()（台灣時間），不要用 utcnow。',
        ],
      },
      {
        file: 'backend/app/services/memo_service.py（節錄）',
        code: String.raw`query = db.query(Memo)

if not is_admin:
    query = query.filter(
        (Memo.visibility == "org") | (Memo.author_id == user.id)
    )

total = query.count()
memos = (
    query.order_by(Memo.created_at.desc())
    .offset((page - 1) * per_page)
    .limit(per_page)
    .all()
)`,
        notes: [
          '條件可以一段段疊加，最後 count() 或 all() 才真的送出 SQL。',
          '可見範圍在後端過濾，不是靠前端隱藏。',
          'offset 與 limit 做分頁。',
        ],
      },
      {
        file: 'backend/app/core/database.py（節錄）',
        code: String.raw`def get_db():
    """FastAPI Depends — 同步 Session，每個 request 一個 session。"""
    db: Session = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise`,
        notes: ['請求成功就 commit，出錯就 rollback。'],
      },
    ],
    pitfalls: ['在既有資料表加欄位時，不可設 nullable=False 又沒有預設值。'],
  },
}
