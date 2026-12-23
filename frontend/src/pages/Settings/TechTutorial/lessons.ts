/**
 * 技術教學 — 課程資料
 *
 * 只放公司內網、給接手的工程師看。
 * ⚠️ 這個檔案會打包進前端，不可寫入密碼、金鑰、連線字串或真實資料。
 * 程式碼片段是從 Portal 原始碼節錄（2026-12-23），原檔改版時要一起更新。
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
