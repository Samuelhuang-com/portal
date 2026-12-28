#!/usr/bin/env python3
"""
Portal 同步管理工具
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
獨立 Python GUI 程式，完全脫離 Web 伺服器
• 直接讀取 backend/.env 設定
• 操作同一份 SQLite 資料庫
• 呼叫同一組 Ragic API sync 服務
• 每次啟動 → portal/logs/YYYYMMDD_HHMMSS.log
• 每次同步 → portal/logs/YYYYMMDD_HHMMSS_manual.log
• 支援自動同步間隔（15分/30分/1小時/2小時/4小時/8小時）

執行方式：
  cd portal
  python sync_tool.py          # 或直接雙擊 run_sync_tool.bat
"""

# ── Python 環境自動修正（必須在所有其他 import 之前）────────────────────────
# 若以系統 Python（如 C:\Python314）執行且 sqlalchemy 不可用，
# 自動找到安裝有套件的 Python（venv312 優先）並重新啟動本腳本。
import os as _os
import sys as _sys
import pathlib as _pathlib

def _check_and_relaunch():
    """若 sqlalchemy 不可用，找到正確 Python 後用 os.execv 重新啟動。"""
    try:
        import importlib.util as _ilu
        if _ilu.find_spec("sqlalchemy") is not None:
            return  # 已可用，不需處理
    except Exception:
        pass

    _script = _pathlib.Path(__file__).resolve()
    _portal  = _script.parent
    _backend = _portal / "backend"

    # 候選 Python 清單（依優先序）
    _candidates = [
        _backend / "venv312" / "Scripts" / "python.exe",  # 正式區 venv312
        _portal  / "backend" / "venv312" / "Scripts" / "python.exe",
        _backend / "venv311" / "Scripts" / "python.exe",
        _backend / "venv"    / "Scripts" / "python.exe",
        _backend / ".venv"   / "Scripts" / "python.exe",
        _pathlib.Path(r"C:\Users\admin\AppData\Local\Programs\Python\Python312\python.exe"),
        _pathlib.Path(r"C:\Users\admin\AppData\Local\Programs\Python\Python311\python.exe"),
        _pathlib.Path(r"C:\Python312\python.exe"),
        _pathlib.Path(r"C:\Python311\python.exe"),
    ]

    # glob 也掃 venv3* 目錄（捕捉任意版本號命名）
    for _vd in sorted(_backend.glob("venv3*"), reverse=True):
        _p = _vd / "Scripts" / "python.exe"
        if _p not in _candidates:
            _candidates.insert(2, _p)

    for _py in _candidates:
        if not _pathlib.Path(_py).exists():
            continue
        # 確認該 Python 有 sqlalchemy
        import subprocess as _sp
        _r = _sp.run(
            [str(_py), "-c", "import sqlalchemy"],
            capture_output=True,
        )
        if _r.returncode == 0:
            print(f"[SyncTool] 自動切換 Python：{_py}")
            _os.execv(str(_py), [str(_py)] + _sys.argv)
            # execv 成功後不會執行到這行

    print("[SyncTool] ⚠ 找不到含 sqlalchemy 的 Python！請確認 venv312 已建立並安裝套件。")
    print(f"[SyncTool]   目前 Python：{_sys.executable}")

_check_and_relaunch()
# ─────────────────────────────────────────────────────────────────────────────

import asyncio
import importlib
import inspect
import json
import logging
import os
import pathlib
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from datetime import date, datetime

# ── 路徑設定：讓 app.* 可以被 import ─────────────────────────────────────────
# 注意：所有路徑先解析為絕對路徑，再切換 CWD。
_HERE    = pathlib.Path(__file__).resolve().parent   # portal/ 絕對路徑
_BACKEND = _HERE / "backend"                          # portal/backend/ 絕對路徑
_LOG_DIR     = _HERE / "logs"                          # portal/logs/ 絕對路徑
_CONFIG_PATH = _HERE / "sync_tool_config.json"        # 暫停模組設定檔

# ⚠️ 必須在 import 任何 app.* 之前切換 CWD 到 backend/
#    原因：app.core.config 的 env_file=".env" 與 DATABASE_URL="sqlite:///./portal.db"
#    都是基於 CWD 的相對路徑，需與 uvicorn 啟動位置一致（portal/backend/）。
os.chdir(_BACKEND)

# ── 自動注入 venv site-packages（若存在）────────────────────────────────────
# 正式區通常有獨立 venv，套件不在系統 Python 裡。
# 支援常見目錄名稱：venv / .venv / env
def _inject_site_packages() -> str | None:
    """
    注入 site-packages 到 sys.path。
    優先順序：
      1. venv（backend/venv312, backend/venv, backend/.venv 等，以及 portal/ 同名目錄）
      2. 與執行中 Python 同版本的 site-packages（系統 Python 無 venv 時）
      3. 正式機固定備援路徑（Python311 → Python312）
    """
    # ── 1. 掃描 venv（含版本號命名如 venv312）───────────────────────────────
    search_roots = [_BACKEND, _BACKEND.parent]
    # 明確名稱優先（最常用的在前）；也 glob venv3* 捕捉 venv310/venv311/venv312/venv313
    explicit_names = ("venv312", "venv311", "venv310", "venv", ".venv", "env")
    for root in search_roots:
        # 先試明確名稱
        for venv_name in explicit_names:
            site_pkgs = root / venv_name / "Lib" / "site-packages"
            if not site_pkgs.exists():
                lib_dir = root / venv_name / "lib"
                if lib_dir.exists():
                    matches = list(lib_dir.glob("python*/site-packages"))
                    site_pkgs = matches[0] if matches else site_pkgs
            if site_pkgs.exists():
                if str(site_pkgs) not in sys.path:
                    sys.path.insert(0, str(site_pkgs))
                return str(site_pkgs)
        # glob 捕捉其他版本號格式（如 venv313、venv38 等）
        for venv_dir in sorted(root.glob("venv3*"), reverse=True):
            if not venv_dir.is_dir():
                continue
            site_pkgs = venv_dir / "Lib" / "site-packages"
            if site_pkgs.exists():
                if str(site_pkgs) not in sys.path:
                    sys.path.insert(0, str(site_pkgs))
                return str(site_pkgs)

    # ── 2. 從目前執行的 python.exe 反推 site-packages ────────────────────────
    py_exe = pathlib.Path(sys.executable)
    # Windows：python.exe → ../Lib/site-packages
    candidate = py_exe.parent.parent / "Lib" / "site-packages"
    if candidate.exists():
        # 確認此 site-packages 有 sqlalchemy（避免用到沒有套件的全新 Python）
        if (candidate / "sqlalchemy").exists():
            if str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
            return str(candidate)

    # ── 3. 正式機固定備援路徑（依序嘗試常見安裝位置）──────────────────────
    fallbacks = [
        pathlib.Path(r"C:\Users\admin\AppData\Local\Programs\Python\Python312\Lib\site-packages"),
        pathlib.Path(r"C:\Users\admin\AppData\Local\Programs\Python\Python311\Lib\site-packages"),
        pathlib.Path(r"C:\Python312\Lib\site-packages"),
        pathlib.Path(r"C:\Python311\Lib\site-packages"),
    ]
    for fallback in fallbacks:
        if fallback.exists() and (fallback / "sqlalchemy").exists():
            if str(fallback) not in sys.path:
                sys.path.insert(0, str(fallback))
            return str(fallback)

    return None

_venv_path = _inject_site_packages()
if _venv_path:
    print(f"[SyncTool] site-packages 注入：{_venv_path}")
else:
    print(f"[SyncTool] ⚠ 未找到 site-packages，使用系統 Python：{sys.executable}")

if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_LOG_DIR.mkdir(parents=True, exist_ok=True)


def _stock_refresh_hook(name: str) -> None:
    """庫存管理（2026-11-17）：採購單／請款單同步成功後，自動重新產生「進貨匯入」待匯入清單。

    只在 stock_import_service.STOCK_REFRESH_TRIGGERS 內的模組才會動作；失敗只記 log，不影響同步結果。
    """
    try:
        from app.services.stock_import_service import refresh_after_sync
        r = refresh_after_sync(name)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("  ↳ %s：重新產生待匯入清單失敗：%s", name, exc)
        return
    if r is None:
        return
    parts = []
    for code, st in r.items():
        if "error" in st:
            parts.append(f"{code} 失敗（{st['error'][:80]}）")
        else:
            parts.append(f"{code} 新增 {st.get('inserted', 0)}／更新 {st.get('updated', 0)}")
    logging.getLogger(__name__).info("  ↳ %s：已重新產生進貨匯入待匯入清單：%s", name, "；".join(parts))


def _log_sync_errors(name: str, errors) -> None:
    """同步結果的 errors 是明細清單時，把前 3 筆寫進 log（2026-11-10：原本只記筆數，看不出原因，
    例如飯店每日巡檢在 Alembic hdi1 未執行時會回「舊場次 ID 尚未改寫」）。"""
    if isinstance(errors, (list, tuple)) and errors:
        _lg = logging.getLogger(__name__)
        for msg in list(errors)[:3]:
            _lg.warning("    ↳ %s：%s", name, str(msg)[:300])
        if len(errors) > 3:
            _lg.warning("    ↳ %s：……另有 %d 筆錯誤", name, len(errors) - 3)

# ── 同步模組清單（與 main.py _auto_sync 保持一致）────────────────────────────
MODULES: list[tuple[str, str, str]] = [
    ("客房保養",       "app.services.room_maintenance_sync",          "sync_from_ragic"),
    ("倉庫庫存",       "app.services.inventory_sync",                 "sync_from_ragic"),
    ("客房保養明細",   "app.services.room_maintenance_detail_sync",   "sync_from_ragic"),
    ("飯店週期保養",   "app.services.periodic_maintenance_sync",      "sync_from_ragic"),
    ("B4F巡檢",       "app.services.b4f_inspection_sync",            "sync_from_ragic"),
    ("RF巡檢",        "app.services.rf_inspection_sync",             "sync_from_ragic"),
    ("B2F巡檢",       "app.services.b2f_inspection_sync",            "sync_from_ragic"),
    ("B1F巡檢",       "app.services.b1f_inspection_sync",            "sync_from_ragic"),
    ("B1~B4巡檢",     "app.services.b1b4_inspection_sync",           "sync_from_ragic"),
    ("商場週期保養",   "app.services.mall_periodic_maintenance_sync", "sync_from_ragic"),
    ("全棟例行維護",   "app.services.full_building_maintenance_sync", "sync_from_ragic"),
    ("大直工務報修",   "app.services.dazhi_repair_sync",              "sync_from_ragic"),
    ("商場工務報修",   "app.services.luqun_repair_sync",              "sync_from_ragic"),
    ("保全巡檢",       "app.services.security_patrol_sync",           "sync_all"),
    ("充電樁CPMS",     "app.services.ev_cpms_sync",                   "sync_from_cpms"),
    ("台北月均溫CWA",  "app.services.utility_cwa_temp",               "sync_from_cwa"),
    ("商場工務巡檢",   "app.services.mall_facility_inspection_sync",  "sync_all"),
    ("商場週期巡檢",   "app.services.periodic_inspection_sync",       "sync_mall"),
    ("全棟週期巡檢",   "app.services.periodic_inspection_sync",       "sync_full"),
    # 飯店每日巡檢：2026-11-10 改接 main-project-inspection/17、28～33＋archive-old-data/31～40
    #   （來源見 app/services/hotel_daily_inspection_sources.py）；Alembic hdi1 未跑時同步會自行拒絕並回報錯誤
    ("飯店每日巡檢",   "app.services.hotel_daily_inspection_sync",    "sync_all"),
    ("每日數值登錄",   "app.services.hotel_meter_readings_sync",      "sync_all"),
    ("IHG客房保養",   "app.services.ihg_room_maintenance_sync",      "sync_from_ragic"),
    ("核准請購單清單", "app.services.purchase_request_sync",              "sync_list_only"),
    ("核准請款單清單", "app.services.claim_request_sync",               "sync_list_only"),
    ("日曜請購單清單", "app.services.nichiyo_purchase_request_sync",    "sync_list_only"),
    ("日曜請款單清單", "app.services.nichiyo_claim_request_sync",       "sync_list_only"),
    ("台中核准請購單清單", "app.services.taichung_purchase_request_sync", "sync_list_only"),
    ("台中核准請款單清單", "app.services.taichung_claim_request_sync",    "sync_list_only"),
    # ── 四個「完整同步」（清單 + Detail API 品項補全）─────────────────────────
    # ⚠️ 2026-08-30 補登錄。這四個先前只掛在 main.py 的 APScheduler
    #    （`purchase_full_sync` 等，每 45 分一次），而正式區與 DEV 都是
    #    `SCHEDULER_ENABLED=false` —— **等於從未執行**。後果是請購／請款
    #    只同步了「清單」，品項明細從來沒有補進來。
    #    這與 2026-08-13 補登錄那四個 OHIP 模組是同一個坑，當時只補了一半。
    #
    # ⚠️ 必須排在對應的「清單」之後：full 是 list 的超集（清單 + Detail API），
    #    順序顛倒會讓明細補完又被清單覆寫。
    #
    # ⚠️ full 比 list 重很多（要逐筆打 Detail API），原設計是 list 每 15 分、
    #    full 每 45 分。建議在「排程設定」裡給它們較長的間隔，不要跟 list 同頻。
    ("核准請購單", "app.services.purchase_request_sync",            "sync_from_ragic"),
    ("核准請款單", "app.services.claim_request_sync",               "sync_from_ragic"),
    ("日曜核准請購單", "app.services.nichiyo_purchase_request_sync",    "sync_all"),
    ("日曜核准請款單", "app.services.nichiyo_claim_request_sync",       "sync_all"),
    ("台中核准請購單", "app.services.taichung_purchase_request_sync",   "sync_from_ragic"),
    ("台中核准請款單", "app.services.taichung_claim_request_sync",      "sync_from_ragic"),
    # 庫存管理 Phase 1（2026-11-17，docs/SPEC_stock_management.md）：三家公司 Ragic 採購單（清單 API 已含子表）
    ("Ragic採購單",        "app.services.ragic_po_sync",                "sync_from_ragic"),
    # 退件統計（2026-11-02）：讀取上面六組同步表的 raw_data_json，另抓用印 17 張。必須排在這些之後。
    ("退件統計",           "app.services.return_stats_sync",            "sync_return_stats"),
    ("主管交辦／緊急事件", "app.services.other_tasks_sync",             "sync_from_ragic"),
    ("週期保養預排",       "app.services.pm_plan_sync",                 "sync_from_ragic"),
    ("飯店例行維護",       "app.services.hotel_routine_pm_sync",        "sync_from_ragic"),
    ("廠商資料",           "app.services.vendor_sync",                  "sync_from_ragic"),
    # ⚠ 必須排在「廠商資料」之後：來源是 portal.db vendors（非 Ragic），
    #   先跑會同步到上一輪的舊資料。詳見 cycle_purchase_vendor_sync.py 檔頭。
    ("週期採購供應商",     "app.services.cycle_purchase_vendor_sync",   "sync_from_contract"),
    # 週採料號主檔 → Ragic 春大直零件耗材表（2026-12-28）。⚠ 這支是「寫出去」到 Ragic；
    #   backend/.env 的 RAGIC_CP_ITEMS_PUSH_ENABLED 未開啟時只做比對、不寫入。
    #   排在供應商同步之後，製造商欄才會帶到最新的供應商名稱。
    ("料號同步至Ragic",   "app.services.cycle_purchase_item_ragic_push", "push_to_ragic"),
    # ⚠ 來源是 portal.db Company/RefDepartment（系統設定 → 公司/部門管理，
    #   非 Ragic）。跟「週期採購供應商」同一批次，兩者互不相依。
    #   詳見 cycle_purchase_department_sync.py 檔頭。
    # ("週期採購部門", ...) 已停用：2026-09-22 Samuel 裁示：週採部門改為全部本地自建，停用「週期採購部門」同步
    # ⚠ 來源同上（portal.db Company，系統設定 → 公司/部門管理，非 Ragic）。
    #   跟「週期採購部門」同一批次，兩者互不相依。
    #   目的：人員管理「所屬據點」下拉＝公司名稱清單。
    #   詳見 tenant_company_sync.py 檔頭。
    ("使用者據點",         "app.services.tenant_company_sync",           "sync_from_reference"),
    # ⚠️ 必須排在最後 —— 它檢查的是「前面那些模組跑得怎麼樣」。
    #    同一個問題一天只寄一次（Memo 去重），沒設 ALERT_EMAIL_TO 就靜默跳過。
    ("同步告警檢查",       "app.services.sync_alert_service",           "check_and_alert"),
    # 戰情 KPI 異常告警（2026-10-10）。auto_send 預設關閉＝只乾跑不寄信，
    # 要在 Portal「戰情 KPI → 告警 → 設定」打開才會自動寄。建議排程：
    #   嚴重掃描＝每 30 分；每日彙整＝每天 08:30（在本工具「排程設定」裡設定）。
    ("戰情告警-嚴重掃描",  "app.services.war_room_alert_service",       "scan_critical"),
    ("戰情告警-每日彙整",  "app.services.war_room_alert_service",       "daily_digest"),
    ("Ragic簽核掃描",  "app.services.ragic_signoff_scan_sync",        "sync_from_ragic"),
]

# ── 報修報表寄信排程 key（非同步模組，獨立處理）─────────────────────────────
MAIL_KEY = "📧 報修未完成報表寄信"

# ── 右鍵快捷可選的間隔（分鐘）─────────────────────────────────────────────
# ⚠️ 2026-08-30：原本是頂部工具列「自動同步間隔」按鈕用的常數，該功能已移除。
#    移除理由：它的語意等同「把所有模組都設成 interval 模式」，本來就是
#    「排程設定」的一個特例，卻被做成另一顆獨立旋鈕擺在旁邊 —— 兩個控制
#    同一件事的旋鈕並排，按哪個都對也都不完全對。而且排程在畫面上沒有任何
#    可見狀態，只有間隔有倒數，於是使用者只會去按看得見的那個，然後兩套
#    機制打架（interval 模組撞上全體同步會**整輪跳過**、排程模組被重複同步）。
#    現在所有自動執行都只在「排程設定」裡，主畫面只剩手動。
QUICK_INTERVALS: list[tuple[str, int]] = [
    ("每 15 分",  15),
    ("每 30 分",  30),
    ("每 1 小時", 60),
    ("每 2 小時", 120),
    ("每 4 小時", 240),
    ("每 8 小時", 480),
]

# ── 排程任務等待全體同步的逾時（秒）───────────────────────────────────────
# 全體同步 30 餘個模組通常遠超過 60 秒，逾時過短會讓 daily/weekly 排程
# 因撞上全體同步而被「等待逾時，略過」，且 dedup key 已標記，當天不會補跑。
SCHED_WAIT_TIMEOUT_SEC = 1800   # 30 分鐘

# ── 顏色常數 ──────────────────────────────────────────────────────────────────
C_BG      = "#1e1e1e"
C_PANEL   = "#252526"
C_HEADER  = "#1B3A5C"
C_ACCENT  = "#4BA8E8"
C_BTN     = "#0e639c"
C_TEXT    = "#d4d4d4"
C_DIM     = "#888888"
C_SUCCESS  = "#4ec9b0"
C_WARN     = "#f0c040"
C_ERROR    = "#f04040"
C_INFO     = "#d4d4d4"
C_DISABLED = "#555555"   # 暫停模組的文字顏色


# ─────────────────────────────────────────────────────────────────────────────
# 同步鎖持有者查詢
# ─────────────────────────────────────────────────────────────────────────────
def _process_cmdline(pid: int) -> str:
    """Windows：回傳該 PID 的命令列；查不到回傳空字串。"""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
        capture_output=True, text=True, errors="replace", timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return out.stdout.strip()


def _find_sync_lock_holder() -> tuple[str, int, str] | None:
    """
    同步鎖由「本機另一個 sync_tool 行程」持有時回傳 (模組, PID, 取得時間)，
    其他情況（沒人持有、非 PostgreSQL、非 Windows、持有者不是 sync_tool）回傳 None。
    """
    if sys.platform != "win32":
        return None
    from sqlalchemy import text
    from app.core import sync_lock as sl
    from app.core.database import engine
    from app.core.proc import worker_identity

    if not sl._is_pg():
        return None
    with engine.connect() as conn:
        query = conn.execute(text(
            "SELECT a.query FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
            "WHERE l.locktype = 'advisory' AND l.granted "
            "  AND l.classid = 0 AND l.objid = :k AND l.objsubid = 1 "
            "  AND a.datname = current_database()"
        ), {"k": sl._PG_LOCK_KEY}).scalar()
    if not query or sl._PG_OWNER_TAG not in query:
        return None
    parts = query.split(sl._PG_OWNER_TAG, 1)[1].split("*/", 1)[0].strip("\t ").split("\t")
    if len(parts) < 4:
        return None
    module, host, pid_text, started = (p.strip() for p in parts[:4])
    this_host, this_pid = worker_identity()
    if host != this_host or not pid_text.isdigit() or int(pid_text) == this_pid:
        return None
    if not re.search(r"sync_tool\w*\.py", _process_cmdline(int(pid_text))):
        return None
    return module, int(pid_text), started


# ─────────────────────────────────────────────────────────────────────────────
# GUI Log Handler
# ─────────────────────────────────────────────────────────────────────────────
class _GuiLogHandler(logging.Handler):
    _COLORS = {
        logging.DEBUG:    C_DIM,
        logging.INFO:     C_INFO,
        logging.WARNING:  C_WARN,
        logging.ERROR:    C_ERROR,
        logging.CRITICAL: C_ERROR,
    }

    def __init__(self, text_widget: scrolledtext.ScrolledText,
                 buffer: list | None = None):
        super().__init__()
        self._w      = text_widget
        self._buffer = buffer          # list of (msg, color, levelno) — 供篩選重繪用
        self.pending: queue.Queue = queue.Queue()   # 只由主執行緒取出
        self.setFormatter(logging.Formatter(
            "%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
            datefmt="%H:%M:%S",
        ))

    def emit(self, record: logging.LogRecord):
        msg   = self.format(record) + "\n"
        color = self._COLORS.get(record.levelno, C_INFO)
        if self._buffer is not None:
            self._buffer.append((msg, color, record.levelno))
        # ⚠️ 任何執行緒都不可在這裡呼叫 tkinter：視窗銷毀時會卡死並占住同步鎖
        self.pending.put((msg, color))

    def drain(self, limit: int = 1000) -> bool:
        """主執行緒呼叫：把佇列內容寫到畫面；回傳是否還有剩。"""
        for _ in range(limit):
            try:
                msg, color = self.pending.get_nowait()
            except queue.Empty:
                return False
            self._append(msg, color)
        return True

    def _append(self, msg: str, color: str):
        tag = f"c{color[1:]}"
        self._w.config(state=tk.NORMAL)
        self._w.tag_config(tag, foreground=color)
        self._w.insert(tk.END, msg, tag)
        self._w.see(tk.END)
        self._w.config(state=tk.DISABLED)


# ─────────────────────────────────────────────────────────────────────────────
# 主視窗
# ─────────────────────────────────────────────────────────────────────────────
class SyncApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Portal 同步管理工具")
        self.geometry("1380x820")
        self.minsize(900, 580)
        self.configure(bg=C_BG)

        self._running          = False
        self._sched_refresh_job = None      # 「排程」欄定期刷新的 after() job id
        self._sched_text_cache: dict[str, str] = {}   # 模組 → 「排程」欄顯示文字
        self._startup_fh: logging.FileHandler | None = None
        self._gui_handler: _GuiLogHandler | None     = None
        self._filter_active    = False      # True = 只顯示錯誤列
        self._last_results: list[dict] = [] # 最近一次同步結果（供篩選用）
        self._log_buffer: list[tuple[str, str, int]] = []  # (msg, color, levelno)
        self._log_filter_active = False     # True = Log 面板只顯示 WARNING+
        self._disabled_modules: set[str] = self._load_disabled()  # 暫停同步的模組名稱集合
        self._single_syncing: set[str] = set()  # 正在單獨同步中的模組名稱
        self._module_order: list[str] = self._compute_module_order()  # 使用者自訂同步順序（可拖曳調整）
        self._drag_data: dict = {}  # 拖曳排序暫存狀態

        # ── 排程執行緒狀態 ────────────────────────────────────────────────────
        # 間隔模式：上次執行時間（從 config 還原，見 _load_sched_last_run 的說明）
        self._sched_last_interval: dict[str, datetime] = self._load_sched_last_run()
        self._sched_daily_done:    dict[str, tuple[date, str]] = {}  # 每日模式：(已觸發日期, 設定時間)
        self._sched_thread_running = True

        # FIFO 任務佇列：scheduler tick 入佇列，runner thread 依序取出執行
        self._task_queue: queue.Queue = queue.Queue()

        self._sched_thread = threading.Thread(
            target=self._scheduler_loop, daemon=True, name="SyncScheduler",
        )
        self._runner_thread = threading.Thread(
            target=self._task_runner_loop, daemon=True, name="SyncTaskRunner",
        )

        self._closing = False
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self._setup_logging()
        self._update_sync_btn_label()   # 若有暫停模組，按鈕立即顯示數量
        self._check_env()
        self._ensure_db_schema()        # 確保 DB Schema 與 ORM 模型一致（migration）

        # 「排程」欄首次填值 + 啟動定期刷新（排到 mainloop 之後才動 tkinter）
        self.after(100, self._refresh_schedule_column)

        # ⚠️ 必須在 _build_ui() 之後啟動，確保 _lbl_bottom 等 UI 元件已建立完成
        self._sched_thread.start()
        self._runner_thread.start()

        # 開啟時檢查：有沒有舊的同步工具行程占住同步鎖（排在 mainloop 之後執行）
        self.after(200, self._check_stale_sync_lock)

    # ─────────────────────────────────────────────────────────────────────────
    # UI 建構
    # ─────────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        # ── 標題列 ──────────────────────────────────────────────────────────
        hdr = tk.Frame(self, bg=C_HEADER, pady=8)
        hdr.pack(fill=tk.X)

        tk.Label(
            hdr, text="⚡  Portal 同步管理工具",
            bg=C_HEADER, fg="white",
            font=("Microsoft JhengHei UI", 13, "bold"),
        ).pack(side=tk.LEFT, padx=16)

        self._lbl_logpath = tk.Label(
            hdr, text="", bg=C_HEADER, fg=C_DIM,
            font=("Consolas", 9),
        )
        self._lbl_logpath.pack(side=tk.RIGHT, padx=16)

        self._lbl_status = tk.Label(
            hdr, text="就緒", bg=C_HEADER, fg=C_ACCENT,
            font=("Microsoft JhengHei UI", 10),
        )
        self._lbl_status.pack(side=tk.RIGHT, padx=4)

        # 即時時鐘（YYYYMMDD  HH:MM:SS）
        self._lbl_clock = tk.Label(
            hdr, text="",
            bg=C_HEADER, fg="#90c0e8",
            font=("Consolas", 11, "bold"),
        )
        self._lbl_clock.pack(side=tk.RIGHT, padx=(24, 4))
        self._tick_clock()   # 啟動每秒更新

        # ── 控制列 ──────────────────────────────────────────────────────────
        ctrl = tk.Frame(self, bg=C_PANEL, pady=7, padx=14)
        ctrl.pack(fill=tk.X)

        self._btn_sync = tk.Button(
            ctrl,
            text="▶  立即同步所有模組",
            bg=C_BTN, fg="white",
            activebackground="#1177bb", activeforeground="white",
            font=("Microsoft JhengHei UI", 11, "bold"),
            relief=tk.FLAT, padx=18, pady=5,
            command=self._on_sync,
            cursor="hand2",
        )
        self._btn_sync.pack(side=tk.LEFT, padx=(0, 10))

        # ■ 停止同步（2026-12-03）：不中斷正在執行的 SQL，之後的 SQL 與剩餘模組一律停止
        self._btn_stop = tk.Button(
            ctrl,
            text="■  停止同步",
            bg="#c0392b", fg="white",
            activebackground="#a93226", activeforeground="white",
            font=("Microsoft JhengHei UI", 11, "bold"),
            relief=tk.FLAT, padx=18, pady=5,
            command=self._on_stop_sync,
            cursor="hand2", state=tk.DISABLED,
        )
        self._btn_stop.pack(side=tk.LEFT, padx=(0, 10))

        tk.Button(
            ctrl, text="清除 Log",
            bg="#3c3c3c", fg=C_TEXT,
            activebackground="#555555",
            font=("Microsoft JhengHei UI", 10),
            relief=tk.FLAT, padx=10, pady=5,
            command=self._on_clear, cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 12))

        self._btn_send_repair = tk.Button(
            ctrl,
            text="📧 寄送報修未完成報表",
            bg="#1a4a2e", fg="#4ec9b0",
            activebackground="#1e6038", activeforeground="white",
            font=("Microsoft JhengHei UI", 10),
            relief=tk.FLAT, padx=12, pady=5,
            command=self._on_send_repair_report,
            cursor="hand2",
        )
        self._btn_send_repair.pack(side=tk.LEFT, padx=(0, 12))

        tk.Button(
            ctrl,
            text="⚙ 排程設定",
            bg="#3a3a5c", fg="#c0c0e0",
            activebackground="#4a4a7c", activeforeground="white",
            font=("Microsoft JhengHei UI", 10),
            relief=tk.FLAT, padx=12, pady=5,
            command=self._open_schedule_dialog,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 12))

        self._progress = ttk.Progressbar(ctrl, mode="indeterminate", length=180)
        self._progress.pack(side=tk.LEFT, padx=(0, 8))

        self._lbl_module = tk.Label(
            ctrl, text="", bg=C_PANEL, fg=C_ACCENT,
            font=("Microsoft JhengHei UI", 10),
        )
        self._lbl_module.pack(side=tk.LEFT)

        # ── 排程總覽列（原本是「自動同步間隔」按鈕列，2026-08-30 改）──────────
        # 這一列現在是**唯讀的狀態顯示**，不是控制項。所有自動執行的設定都在
        # 「⚙ 排程設定」對話框或表格右鍵，主畫面只留手動的「立即同步所有模組」。
        sched_outer = tk.Frame(self, bg="#1a1a2e", pady=6)
        sched_outer.pack(fill=tk.X)

        tk.Label(
            sched_outer, text="🕐  排程：",
            bg="#1a1a2e", fg=C_DIM,
            font=("Microsoft JhengHei UI", 10),
        ).pack(side=tk.LEFT, padx=(14, 4))

        self._lbl_sched_summary = tk.Label(
            sched_outer, text="讀取中…",
            bg="#1a1a2e", fg=C_TEXT,
            font=("Microsoft JhengHei UI", 9),
        )
        self._lbl_sched_summary.pack(side=tk.LEFT, padx=(0, 12))

        tk.Label(
            sched_outer,
            text="（每個模組各自設定頻率：右鍵表格任一列，或按上方「⚙ 排程設定」）",
            bg="#1a1a2e", fg=C_DIM,
            font=("Microsoft JhengHei UI", 8),
        ).pack(side=tk.LEFT)

        self._lbl_sched_next = tk.Label(
            sched_outer, text="",
            bg="#1a1a2e", fg=C_WARN,
            font=("Consolas", 10),
        )
        self._lbl_sched_next.pack(side=tk.RIGHT, padx=(4, 14))

        # ── 主區域（左：Log，右：結果表）────────────────────────────────────
        paned = tk.PanedWindow(
            self, orient=tk.HORIZONTAL,
            bg=C_BG, sashwidth=5, sashrelief=tk.FLAT,
        )
        paned.pack(fill=tk.BOTH, expand=True, padx=0, pady=0)

        # 左：Log 輸出
        log_frame = tk.Frame(paned, bg=C_BG)
        paned.add(log_frame, stretch="always", minsize=400)

        # Log 標題列（含錯誤篩選按鈕）
        log_hdr = tk.Frame(log_frame, bg=C_PANEL, pady=4)
        log_hdr.pack(fill=tk.X)

        tk.Label(
            log_hdr, text="Log 輸出",
            bg=C_PANEL, fg=C_DIM,
            font=("Microsoft JhengHei UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=4)

        self._btn_log_filter = tk.Button(
            log_hdr,
            text="⚠  只顯示錯誤 Log",
            bg="#3c2020", fg=C_ERROR,
            activebackground="#5a2020", activeforeground=C_ERROR,
            font=("Microsoft JhengHei UI", 9),
            relief=tk.FLAT, padx=8, pady=2,
            cursor="hand2",
            command=self._toggle_log_filter,
        )
        self._btn_log_filter.pack(side=tk.RIGHT, padx=4)

        self._log_text = scrolledtext.ScrolledText(
            log_frame,
            bg=C_BG, fg=C_TEXT,
            font=("Consolas", 10),
            state=tk.DISABLED,
            relief=tk.FLAT,
            wrap=tk.NONE,
            insertbackground=C_ACCENT,
        )
        self._log_text.pack(fill=tk.BOTH, expand=True)

        hbar = tk.Scrollbar(log_frame, orient=tk.HORIZONTAL,
                            command=self._log_text.xview)
        hbar.pack(fill=tk.X)
        self._log_text.configure(xscrollcommand=hbar.set)

        # 右：同步結果統計表
        tbl_frame = tk.Frame(paned, bg=C_PANEL)
        paned.add(tbl_frame, stretch="never", minsize=560)

        tbl_hdr = tk.Frame(tbl_frame, bg=C_PANEL)
        tbl_hdr.pack(fill=tk.X, padx=6, pady=(6, 2))

        tk.Label(
            tbl_hdr, text="同步結果",
            bg=C_PANEL, fg=C_DIM,
            font=("Microsoft JhengHei UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=4)

        tk.Label(
            tbl_hdr, text="（可拖曳列調整順序，或右鍵選單上移／下移）",
            bg=C_PANEL, fg=C_DIM,
            font=("Microsoft JhengHei UI", 8),
        ).pack(side=tk.LEFT, padx=(4, 0))

        self._btn_filter = tk.Button(
            tbl_hdr,
            text="⚠  只顯示錯誤",
            bg="#3c2020", fg=C_ERROR,
            activebackground="#5a2020", activeforeground=C_ERROR,
            font=("Microsoft JhengHei UI", 9),
            relief=tk.FLAT, padx=8, pady=2,
            cursor="hand2",
            command=self._toggle_filter,
        )
        self._btn_filter.pack(side=tk.RIGHT, padx=4)

        # Treeview 表格
        # ⚠️ 「排程」緊跟在「模組」後面：使用者最需要一眼掃出「哪些有排、下次幾點」。
        #    點擊判斷用的是**欄位名稱**（見 _on_tree_button_press），不是硬編索引，
        #    所以插欄不會弄壞「操作」欄的點擊。
        cols = ("模組", "排程", "狀態", "開始時間", "耗時(秒)", "撈取", "寫入", "錯誤", "觸發", "操作")
        self._tree = ttk.Treeview(
            tbl_frame,
            columns=cols,
            show="headings",
            height=22,
        )

        # 欄寬 & 標題
        col_cfg = {
            "模組":    (110, tk.W),
            "排程":    (118, tk.W),
            "狀態":    ( 58, tk.CENTER),
            "開始時間": ( 75, tk.CENTER),
            "耗時(秒)": ( 68, tk.E),
            "撈取":    ( 52, tk.E),
            "寫入":    ( 52, tk.E),
            "錯誤":    ( 48, tk.E),
            "觸發":    ( 52, tk.CENTER),
            "操作":    ( 58, tk.CENTER),
        }
        for col, (w, anchor) in col_cfg.items():
            self._tree.heading(col, text=col)
            self._tree.column(col, width=w, minwidth=w, anchor=anchor)

        # Treeview 樣式
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Treeview",
            background=C_PANEL, fieldbackground=C_PANEL,
            foreground=C_TEXT, rowheight=24,
            font=("Microsoft JhengHei UI", 9),
        )
        style.configure("Treeview.Heading",
            background="#2d2d2d", foreground=C_DIM,
            font=("Microsoft JhengHei UI", 9, "bold"),
            relief="flat",
        )
        style.map("Treeview",
            background=[("selected", "#094771")],
            foreground=[("selected", "white")],
        )

        # tag 顏色
        self._tree.tag_configure("success",  foreground=C_SUCCESS)
        self._tree.tag_configure("partial",  foreground=C_WARN)
        self._tree.tag_configure("error",    foreground=C_ERROR)
        self._tree.tag_configure("pending",  foreground=C_DIM)
        self._tree.tag_configure("running",  foreground=C_ACCENT)
        self._tree.tag_configure("disabled", foreground=C_DISABLED)

        # 左鍵按下/拖曳/放開（拖曳排序 + 操作欄同步按鈕點擊）
        self._tree.bind("<ButtonPress-1>", self._on_tree_button_press)
        self._tree.bind("<B1-Motion>", self._on_tree_button_motion)
        self._tree.bind("<ButtonRelease-1>", self._on_tree_button_release)
        # 滑鼠移動（游標提示）
        self._tree.bind("<Motion>", self._on_tree_motion)
        # 右鍵選單綁定
        self._tree.bind("<Button-3>", self._on_tree_right_click)

        vsb = ttk.Scrollbar(tbl_frame, orient=tk.VERTICAL,
                            command=self._tree.yview)
        self._tree.configure(yscrollcommand=vsb.set)

        vsb.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 4))
        self._tree.pack(fill=tk.BOTH, expand=True, padx=(4, 0), pady=(0, 4))

        # 初始填滿所有模組列（依使用者自訂順序，狀態為「—」，已暫停者標灰）
        self._tree_ids: dict[str, str] = {}
        for name in self._module_order:
            is_disabled = name in self._disabled_modules
            iid = self._tree.insert(
                "", tk.END,
                values=(name, "—",
                        "⏸ 暫停" if is_disabled else "—",
                        "—", "—", "—", "—", "—", "—",
                        "" if is_disabled else "▶ 同步"),
                tags=("disabled" if is_disabled else "pending",),
            )
            self._tree_ids[name] = iid

        # ── 底部狀態列 ───────────────────────────────────────────────────
        self._lbl_bottom = tk.Label(
            self, text="就緒", bg="#007acc", fg="white",
            font=("Microsoft JhengHei UI", 9),
            anchor=tk.W, padx=8, pady=2,
        )
        self._lbl_bottom.pack(fill=tk.X, side=tk.BOTTOM)

    # ─────────────────────────────────────────────────────────────────────────
    # 即時時鐘
    # ─────────────────────────────────────────────────────────────────────────
    def _tick_clock(self):
        """每秒更新 Header 時鐘標籤。"""
        self._lbl_clock.config(text=datetime.now().strftime("%Y%m%d  %H:%M:%S"))
        self.after(1000, self._tick_clock)

    # ─────────────────────────────────────────────────────────────────────────
    # Logging 設定
    # ─────────────────────────────────────────────────────────────────────────
    def _pump_gui_log(self):
        more = self._gui_handler.drain()
        self.after(10 if more else 100, self._pump_gui_log)

    def _setup_logging(self):
        fmt = logging.Formatter(
            "%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        self._gui_handler = _GuiLogHandler(self._log_text, buffer=self._log_buffer)
        self._gui_handler.setLevel(logging.DEBUG)

        ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_path = _LOG_DIR / f"{ts}.log"
        self._startup_fh = logging.FileHandler(log_path, encoding="utf-8")
        self._startup_fh.setLevel(logging.DEBUG)
        self._startup_fh.setFormatter(fmt)

        root = logging.getLogger()
        root.setLevel(logging.DEBUG)
        root.addHandler(self._gui_handler)
        root.addHandler(self._startup_fh)
        self.after(100, self._pump_gui_log)
        logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO)

        self._lbl_logpath.config(text=f"Log：{log_path.name}")
        self._lbl_bottom.config(text=f"啟動 log：{log_path}")

        logger = logging.getLogger(__name__)
        logger.info("━━━  Portal 同步管理工具 啟動  ━━━")
        logger.info(f"Backend 路徑：{_BACKEND}")
        logger.info(f"Log 資料夾  ：{_LOG_DIR}")
        logger.info(f"本次啟動 Log：{log_path}")

    def _check_env(self):
        logger = logging.getLogger(__name__)
        try:
            from app.core.config import settings
            logger.info("資料庫：%s", re.sub(r"(://[^:/@]+:).*@", r"\1***@", settings.DATABASE_URL))
            logger.info(f"環境  ：{getattr(settings, 'ENV', 'unknown')}")
            logger.info("設定載入成功 ✓")
            self._lbl_status.config(text="就緒 ✓", fg=C_SUCCESS)
        except Exception as exc:
            logger.error(f"設定載入失敗：{exc}")
            self._lbl_status.config(text="⚠ 設定錯誤", fg=C_ERROR)
            self._lbl_bottom.config(text=f"⚠ 無法載入 app.core.config：{exc}")

    def _ensure_db_schema(self):
        """
        確保 SQLite DB Schema 與目前 ORM 模型一致（獨立於 FastAPI lifespan）。

        執行順序（與 main.py lifespan 保持一致）：
          1. import 所有 ORM model → Base.metadata 知道所有表格
          2. hotel_mr_reading 舊版偵測 + DROP（必須在 create_all 之前）
          3. Base.metadata.create_all → 建立尚未存在的表格（不影響已有表格）
          4. hotel_mr_batch 時間欄位補丁（ALTER TABLE，必須在 create_all 之後）
        """
        logger = logging.getLogger(__name__)

        # ⚠️ create_all 會對**每一張表**查一次 pg_catalog.pg_class，39 張表就是
        #    數百行 SQL，在 GUI 的 Log 面板上會把真正的啟動訊息整片沖掉
        #    （使用者一開程式看到的全是 pg_class 查詢）。
        # ⚠️ 只壓這一段。同步期間的 SQL log 是刻意開著的（見 _sync_thread 的
        #    sa_logger.setLevel(INFO)），那是查同步問題的依據，不能一起關掉。
        _sa_logger = logging.getLogger("sqlalchemy.engine")
        _sa_prev_level = _sa_logger.level
        _sa_logger.setLevel(logging.WARNING)
        try:
            from app.core.database import Base, engine
            from sqlalchemy import text

            # ── 1. import 所有 ORM models ────────────────────────────────────
            import app.models.room_maintenance          # noqa
            import app.models.inventory                # noqa
            import app.models.room_maintenance_detail  # noqa
            import app.models.room                     # noqa
            import app.models.periodic_maintenance     # noqa
            import app.models.mall_periodic_maintenance  # noqa
            import app.models.full_building_maintenance  # noqa
            import app.models.b4f_inspection           # noqa
            import app.models.rf_inspection            # noqa
            import app.models.b2f_inspection           # noqa
            import app.models.b1f_inspection           # noqa
            import app.models.b1b4_inspection          # noqa
            import app.models.security_patrol          # noqa
            import app.models.approval                 # noqa
            import app.models.memo                     # noqa
            import app.models.memo_file                # noqa
            import app.models.calendar_event           # noqa
            import app.models.dazhi_repair             # noqa
            import app.models.luqun_repair             # noqa
            import app.models.module_sync_log          # noqa
            import app.models.ragic_app_directory      # noqa
            import app.models.mall_facility_inspection  # noqa
            import app.models.periodic_inspection       # noqa
            import app.models.hotel_daily_inspection   # noqa
            import app.models.module_tab_label         # noqa  頁籤自訂名稱（2026-11-10，Alembic hdi3）
            import app.models.hotel_meter_readings     # noqa
            import app.models.ihg_room_maintenance     # noqa
            import app.models.menu_config              # noqa
            import app.models.role_permission          # noqa
            import app.models.wiki                     # noqa
            import app.models.purchase_request         # noqa
            import app.models.claim_request            # noqa
            import app.models.nichiyo_purchase_request  # noqa
            import app.models.nichiyo_claim_request    # noqa
            import app.models.taichung_purchase_request  # noqa
            import app.models.ragic_purchase_order  # noqa  庫存管理 Ragic 採購單（2026-11-17）
            import app.models.taichung_claim_request   # noqa
            import app.models.return_stats             # noqa  退件統計（2026-11-02）
            import app.models.ragic_sheet_config       # noqa
            import app.models.other_tasks              # noqa
            import app.models.pm_plan                  # noqa
            import app.models.hotel_routine_pm         # noqa
            import app.models.hotel_routine_pm_schedule  # noqa
            import app.models.contract                 # noqa
            import app.models.reference_data           # noqa  Company/RefDepartment（據點鏡像來源）
            import app.models.tenant                   # noqa  據點主檔（Company 鏡像，2026-09-01）
            import app.models.user_department          # noqa  使用者↔部門多對多（2026-09-01）
            import app.models.ragic_signoff_scan       # noqa  Ragic 簽核掃描（2026-11-12）

            # ── PostgreSQL：只建表，跳過底下所有 PRAGMA 補丁 ─────────────────
            #
            # ⚠️⚠️ 第 2、4～7 節全部用 `PRAGMA table_info(...)`，**那是 SQLite
            #    專屬語法**，PostgreSQL 直接 `syntax error at or near "PRAGMA"`
            #    （2026-08-29 測試區切換後跑 sync_tool.py 就是炸在這裡）。
            #
            # ⚠️ 這些補丁跟 Phase 0 從 `main.py` 移除的 30 個 `_migrate_*` 是
            #    **同一類東西** —— 手寫的「偵測欄位不存在就 ALTER TABLE」。
            #    現在 schema 由 **Alembic** 管理（`alembic upgrade head`），
            #    而且那四個欄位（hotel_mr_batch.start_time、
            #    calendar_custom_events.zone、vendors.ragic_id、
            #    ota_sync_logs.worker_host）model 都已宣告、
            #    `check_schema_drift.py` 也回報乾淨 —— 它們現在全是空轉。
            #
            # ⚠️ 這裡選擇**方言判斷**而不是直接刪除：SQLite 還在時它們仍是
            #    唯一的保險（本檔案原註解說明過：只跑 sync_tool 的機器不會經過
            #    後端 lifespan）。等 SQLite 完全退場再一併移除。
            if engine.dialect.name != "sqlite":
                Base.metadata.create_all(bind=engine)
                logger.info("[DB] 資料表確認完成（create_all，dialect=%s，"
                            "已跳過 SQLite 專屬的 PRAGMA 補丁）", engine.dialect.name)
                return

            # ── 2. hotel_mr_reading 舊版偵測 → DROP（在 create_all 之前）────
            with engine.connect() as conn:
                try:
                    result = conn.execute(text("PRAGMA table_info(hotel_mr_reading)"))
                    cols = {row[1] for row in result.fetchall()}
                    if cols and "meter_name" in cols:
                        conn.execute(text("DROP TABLE IF EXISTS hotel_mr_reading"))
                        conn.commit()
                        logger.info("[DB] hotel_mr_reading（舊版 per-meter）已刪除，等待重建")
                except Exception as e:
                    logger.warning("[DB] hotel_mr_reading 遷移檢查失敗：%s", e)

            # ── 3. create_all：建立尚未存在的表格 ─────────────────────────────
            Base.metadata.create_all(bind=engine)
            logger.info("[DB] 資料表確認完成（create_all）")

            # ── 4. hotel_mr_batch 時間欄位補丁（ALTER TABLE）────────────────
            new_cols = [
                ("start_time", "TEXT NOT NULL DEFAULT ''"),
                ("end_time",   "TEXT NOT NULL DEFAULT ''"),
                ("work_hours", "TEXT NOT NULL DEFAULT ''"),
            ]
            with engine.connect() as conn:
                result = conn.execute(text("PRAGMA table_info(hotel_mr_batch)"))
                existing = {row[1] for row in result.fetchall()}
                for col, typedef in new_cols:
                    if col not in existing:
                        conn.execute(
                            text(f"ALTER TABLE hotel_mr_batch ADD COLUMN {col} {typedef}")
                        )
                        conn.commit()
                        logger.info("[DB] hotel_mr_batch.%s 欄位已新增", col)

            # ── 5. calendar_custom_events.zone 欄位補丁（區域別）─────────────
            with engine.connect() as conn:
                result = conn.execute(text("PRAGMA table_info(calendar_custom_events)"))
                existing = {row[1] for row in result.fetchall()}
                if "zone" not in existing:
                    conn.execute(text(
                        "ALTER TABLE calendar_custom_events "
                        "ADD COLUMN zone TEXT NOT NULL DEFAULT '其它'"
                    ))
                    conn.commit()
                    logger.info("[DB] calendar_custom_events.zone 欄位已新增")

            # ── 6. vendors.ragic_id 欄位補丁（廠商資料表同步比對用，2026-07-30）─
            with engine.connect() as conn:
                result = conn.execute(text("PRAGMA table_info(vendors)"))
                existing = {row[1] for row in result.fetchall()}
                if "ragic_id" not in existing:
                    conn.execute(text("ALTER TABLE vendors ADD COLUMN ragic_id VARCHAR(50)"))
                    conn.commit()
                    logger.info("[DB] vendors.ragic_id 欄位已新增")
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_vendors_ragic_id ON vendors (ragic_id)"
                ))
                conn.commit()

            logger.info("[DB] Schema 確認完成 ✓")

        except Exception as exc:
            logger.error("[DB] Schema 確認失敗：%s", exc, exc_info=True)
            self._lbl_bottom.config(text=f"⚠ DB Schema 確認失敗：{exc}")
        finally:
            # 一定要還原：後續同步階段仰賴 INFO 級別的 SQL log
            _sa_logger.setLevel(_sa_prev_level)

    # ─────────────────────────────────────────────────────────────────────────
    # 同步控制
    # ─────────────────────────────────────────────────────────────────────────
    def _update_sync_btn_label(self):
        """更新同步按鈕標題，顯示有效/總模組數。"""
        active = len(MODULES) - len(self._disabled_modules)
        total  = len(MODULES)
        suffix = f"（{active}/{total}）" if self._disabled_modules else ""
        self._btn_sync.config(text=f"▶  立即同步所有模組{suffix}")

    def _refresh_stop_btn(self):
        """停止按鈕：全體或單一同步進行中才可按。"""
        busy = self._running or bool(self._single_syncing)
        self._btn_stop.config(state=tk.NORMAL if busy else tk.DISABLED, text="■  停止同步")

    def _ensure_poll(self):
        """啟動進度輪詢（已在排程中就不重複排程）。"""
        if getattr(self, "_poll_job", None) is None:
            self._poll_job = self.after(500, self._poll_progress)

    def _poll_progress(self):
        """每 0.5 秒讀取模組進度，表格列隨寫入逐筆更新（寫完一張表就顯示一張）。"""
        from app.core.sync_progress import snapshot
        self._poll_job = None
        for name, st in snapshot().items():
            iid = self._tree_ids.get(name)
            if not iid:
                continue
            vals = self._tree.item(iid, "values")
            triggered = vals[8] if len(vals) > 8 else ""
            elapsed = (datetime.now() - st["started"]).total_seconds()
            total = st["total"]
            status_txt = f"⟳ {st['done']}/{total}" if total else "⟳ 進行中"
            self._tree.item(
                iid,
                values=(name, self._sched_cell(name), status_txt,
                        st["started"].strftime("%H:%M:%S"), f"{elapsed:.1f}",
                        st["fetched"], st["upserted"], str(st["errors"]),
                        triggered, "⟳"),
                tags=("running",),
            )
            if st.get("detail"):
                self._lbl_module.config(text=f"{name}：{st['detail']}")
        if self._running or self._single_syncing:
            self._ensure_poll()

    def _on_stop_sync(self):
        """■ 停止同步：正在執行的 SQL 完成後中止，之後不再送出新的 SQL。"""
        from app.core.sync_stop import request_stop
        request_stop()
        self._btn_stop.config(state=tk.DISABLED, text="停止中…")
        self._lbl_status.config(text="停止中（正在執行的 SQL 完成後中止）…", fg=C_ACCENT)
        logging.getLogger(__name__).warning(
            "■ 使用者要求停止同步：正在執行的 SQL 完成後中止，之後不再送出新的 SQL")

    def _on_sync(self):
        self._trigger_sync("手動")

    def _trigger_sync(self, triggered_by: str = "手動"):
        if self._running:
            return
        self._running = True
        self._btn_sync.config(state=tk.DISABLED, text="同步中…")
        from app.core.sync_stop import clear as _clear_stop
        _clear_stop()
        self._btn_stop.config(state=tk.NORMAL, text="■  停止同步")
        self._ensure_poll()
        self._progress.start(12)
        self._lbl_status.config(text="同步中…", fg=C_ACCENT)
        # 重置表格狀態（已暫停模組保持灰色，不改為「⟳」）
        for name in self._tree_ids:
            if name in self._disabled_modules:
                self._tree.item(
                    self._tree_ids[name],
                    values=(name, self._sched_cell(name), "⏸ 暫停",
                            "—", "—", "—", "—", "—", "—", ""),
                    tags=("disabled",),
                )
            else:
                self._tree.item(
                    self._tree_ids[name],
                    values=(name, self._sched_cell(name), "⟳",
                            "—", "—", "—", "—", "—", triggered_by, "⟳"),
                    tags=("running",),
                )
        threading.Thread(
            target=self._sync_thread,
            args=(triggered_by,),
            daemon=True,
        ).start()

    def _sync_thread(self, triggered_by: str):
        logger = logging.getLogger(__name__)

        ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_path = _LOG_DIR / f"{ts}_manual.log"
        fmt      = logging.Formatter(
            "%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)

        root      = logging.getLogger()
        sa_logger = logging.getLogger("sqlalchemy.engine")
        prev_sa   = sa_logger.level
        root.addHandler(fh)
        sa_logger.setLevel(logging.INFO)

        self.after(0, self._lbl_logpath.config, {"text": f"Log：{log_path.name}"})
        self.after(0, self._lbl_bottom.config,  {"text": f"同步中… → {log_path}"})
        skipped_cnt = len(self._disabled_modules)
        active_cnt  = len(MODULES) - skipped_cnt
        logger.info(
            f"━━━  同步開始（{triggered_by}）"
            f"  有效：{active_cnt}  暫停：{skipped_cnt}  ━━━  log：{log_path}"
        )

        results: list[dict] = []
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._run_all_modules(results, triggered_by))
        except Exception as exc:
            logger.error(f"同步主流程異常：{exc}", exc_info=True)
        finally:
            from app.core.sync_stop import clear as _clear_stop
            _clear_stop()
            loop.close()
            sa_logger.setLevel(prev_sa)
            root.removeHandler(fh)
            fh.close()

        ok      = sum(1 for r in results if r["status"] == "success")
        partial = sum(1 for r in results if r["status"] == "partial")
        err     = sum(1 for r in results if r["status"] == "error")
        logger.info(f"━━━  同步完成 ── 成功：{ok}  部分：{partial}  失敗：{err}  ━━━")

        self.after(0, self._on_sync_done, ok, partial, err, log_path, results)

        # 全體同步剛把所有模組都跑過一遍了，把 interval 模式模組的計時歸零，
        # 否則 14:00 手動全跑、14:05 排程又把同一個模組再跑一次。
        # ⚠️ daily / weekly **不能碰**：它的語意是「每天的這個時間」而不是
        #    「距上次多久」，手動跑過不該讓今天的排程消失。
        self.after(0, self._reset_interval_timers_after_full_sync)

    async def _run_all_modules(self, results: list[dict], triggered_by: str):
        logger = logging.getLogger(__name__)
        # 依使用者自訂順序（self._module_order）排列，只計算「有效」模組數量
        modules_map = {n: (m, f) for n, m, f in MODULES}
        active_modules = [
            (n, modules_map[n][0], modules_map[n][1])
            for n in self._module_order
            if n not in self._disabled_modules and n in modules_map
        ]
        total = len(active_modules)

        for i, (name, mod_path, func_name) in enumerate(active_modules, 1):
            from app.core.sync_stop import is_stop_requested
            if is_stop_requested():
                logger.warning(f"■ 已停止，略過剩餘模組（從 {name} 起）")
                break
            self.after(0, self._lbl_module.config,
                       {"text": f"[{i}/{total}]  {name}"})
            self.after(0, self._lbl_status.config, {"text": f"{name}…"})

            logger.info(f"[{i:02d}/{total}] 開始：{name}")
            t0       = datetime.now()
            status   = "success"
            fetched  = upserted = err_count = 0

            try:
                # 2026-07-15：跨行程鎖，避免與後端排程同時寫入 portal.db
                from app.core.sync_lock import async_sync_lock

                mod  = importlib.import_module(mod_path)
                func = getattr(mod, func_name)
                async with async_sync_lock(name):
                    if inspect.iscoroutinefunction(func):
                        result = await func()
                    else:
                        result = await asyncio.to_thread(func)

                duration = round((datetime.now() - t0).total_seconds(), 2)

                if isinstance(result, dict):
                    fetched   = result.get("fetched",  0)
                    upserted  = result.get("upserted", 0)
                    _e        = result.get("errors",   0)
                    # 相容 int（計數）或 list（明細）兩種格式
                    err_count = _e if isinstance(_e, int) else len(_e)
                else:
                    err_count = 0

                if err_count > 0:
                    status = "partial"
                    logger.warning(
                        f"  ✗ {name}：fetched={fetched}, "
                        f"upserted={upserted}, errors={err_count}, {duration}s"
                    )
                    _log_sync_errors(name, result.get("errors") if isinstance(result, dict) else None)
                else:
                    logger.info(
                        f"  ✓ {name}：fetched={fetched}, "
                        f"upserted={upserted}, {duration}s"
                    )

                if isinstance(result, dict) and result.get("stopped") and status != "error":
                    status = "stopped"
            except Exception as exc:
                duration  = round((datetime.now() - t0).total_seconds(), 2)
                from app.core.sync_stop import SyncStopped
                if isinstance(exc, SyncStopped):
                    status    = "stopped"
                    err_count = 0
                    logger.warning(f"  ■ {name} 已停止（正在執行的 SQL 已完成，之後的 SQL 未送出）")
                else:
                    status    = "error"
                    err_count = 1
                    logger.error(f"  ✗ {name} 異常：{exc}", exc_info=True)

            if status not in ("error", "stopped"):
                await asyncio.to_thread(_stock_refresh_hook, name)

            results.append({
                "name": name, "status": status,
                "duration": duration, "fetched": fetched,
                "upserted": upserted, "err_count": err_count,
                "triggered_by": triggered_by,
            })

            # 更新表格
            status_txt = {"success": "✓ 成功", "partial": "~ 部分", "error": "✗ 失敗", "stopped": "■ 已停止"}[status]
            start_str  = t0.strftime("%H:%M:%S")
            self.after(0, self._update_tree_row, name, status, status_txt,
                       start_str, f"{duration:.1f}", fetched, upserted,
                       err_count, triggered_by)

    def _update_tree_row(self, name: str, tag: str, status_txt: str,
                         start_str: str, dur: str,
                         fetched: int, upserted: int, err_count: int,
                         triggered_by: str, sync_btn: str = "▶ 同步"):
        iid = self._tree_ids.get(name)
        if iid:
            err_disp = str(err_count) if err_count else "0"
            self._tree.item(
                iid,
                values=(name, self._sched_cell(name), status_txt, start_str, dur,
                        fetched, upserted, err_disp, triggered_by, sync_btn),
                tags=(tag,),
            )

    def _on_sync_done_single(self, name: str, tag: str, status_txt: str,
                             start_str: str, dur: str,
                             fetched: int, upserted: int, err_count: int):
        """單一模組同步完成後的 UI 更新。"""
        self._single_syncing.discard(name)
        self._refresh_stop_btn()
        self._update_tree_row(
            name, tag, status_txt, start_str, dur,
            fetched, upserted, err_count, "手動",
            sync_btn="▶ 同步",
        )

    def _on_sync_done(self, ok: int, partial: int, err: int,
                      log_path: pathlib.Path, results: list[dict]):
        self._running = False
        self._btn_sync.config(state=tk.NORMAL)
        self._refresh_stop_btn()
        self._update_sync_btn_label()
        self._progress.stop()
        self._lbl_module.config(text="")

        # 儲存本次結果供篩選使用
        self._last_results = results

        # 若篩選模式開啟，自動重新套用（同步後立刻更新）
        if self._filter_active:
            self._apply_filter(active=True)

        # 更新篩選按鈕提示（顯示錯誤/部分數量）
        bad = err + partial
        if bad > 0:
            self._btn_filter.config(
                text=f"⚠  只顯示錯誤（{bad}）",
                state=tk.NORMAL,
            )
        else:
            self._btn_filter.config(
                text="✓  無錯誤",
                bg="#1a2e1a", fg=C_SUCCESS,
                state=tk.DISABLED,
            )
            # 若原本篩選中，自動關閉
            if self._filter_active:
                self._filter_active = False

        ts = datetime.now().strftime("%H:%M:%S")
        if err == 0 and partial == 0:
            self._lbl_status.config(text=f"✓ 完成  {ts}", fg=C_SUCCESS)
            self._lbl_bottom.config(
                text=f"同步完成 ── {ok} 個模組全部成功  ({ts})  ← {log_path}"
            )
        else:
            self._lbl_status.config(
                text=f"⚠ 完成  {ts}（失敗：{err}）", fg=C_WARN
            )
            self._lbl_bottom.config(
                text=(f"同步完成 ── 成功：{ok}  部分：{partial}  "
                      f"失敗：{err}  ({ts})  ← {log_path}")
            )
        self._lbl_logpath.config(text=f"Log：{log_path.name}")

    # ── 拖曳排序 + 單一模組同步（操作欄點擊）───────────────────────────────────
    def _on_tree_button_press(self, event: tk.Event):
        """按下左鍵：記錄起始列與欄位，供拖曳排序 / 操作欄點擊共用判斷。"""
        iid = self._tree.identify_row(event.y)
        col_name = None
        if self._tree.identify_region(event.x, event.y) == "cell":
            col_id = self._tree.identify_column(event.x)
            cols = self._tree["columns"]
            try:
                col_idx = int(col_id.lstrip("#")) - 1
                col_name = cols[col_idx]
            except (ValueError, IndexError):
                col_name = None
        self._drag_data = {
            "iid": iid or None,
            "col": col_name,
            "moved": False,
            # 篩選模式下部分列被 detach，順序不完整，不允許拖曳排序
            "draggable": not self._filter_active,
        }

    def _on_tree_button_motion(self, event: tk.Event):
        """按住左鍵移動：即時調整列順序（篩選模式下停用）。"""
        data = self._drag_data
        if not data or not data.get("iid") or not data.get("draggable"):
            return
        iid = data["iid"]
        target = self._tree.identify_row(event.y)
        if not target or target == iid:
            return
        self._tree.move(iid, "", self._tree.index(target))
        data["moved"] = True

    def _on_tree_button_release(self, event: tk.Event):
        """放開左鍵：若剛才是拖曳則存檔新順序，否則比照原本操作欄點擊邏輯。"""
        data = self._drag_data
        self._drag_data = {}
        if not data or not data.get("iid"):
            return

        if data.get("moved"):
            self._persist_module_order()
            logging.getLogger(__name__).info("↕ 已調整模組同步順序")
            return

        if data.get("col") != "操作":
            return
        iid = data["iid"]
        values = self._tree.item(iid, "values")
        if not values:
            return
        name = values[0]
        if not name:
            return
        # 已暫停、或全體同步中、或本模組正在單同步 → 忽略
        if (name in self._disabled_modules
                or self._running
                or name in self._single_syncing):
            return
        self._trigger_single_module_sync(name)

    def _on_tree_motion(self, event: tk.Event):
        """滑鼠移到「操作」欄且可點擊時，游標顯示 hand2。"""
        region = self._tree.identify_region(event.x, event.y)
        if region != "cell":
            self._tree.config(cursor="")
            return
        col_id = self._tree.identify_column(event.x)
        cols = self._tree["columns"]
        try:
            col_idx = int(col_id.lstrip("#")) - 1
            col_name = cols[col_idx]
        except (ValueError, IndexError):
            self._tree.config(cursor="")
            return
        if col_name != "操作":
            self._tree.config(cursor="")
            return
        iid = self._tree.identify_row(event.y)
        if not iid:
            self._tree.config(cursor="")
            return
        name = self._tree.item(iid, "values")[0]
        if (name in self._disabled_modules
                or self._running
                or name in self._single_syncing):
            self._tree.config(cursor="")
        else:
            self._tree.config(cursor="hand2")

    def _trigger_single_module_sync(self, name: str):
        """觸發單一模組同步（背景執行）。"""
        self._single_syncing.add(name)
        from app.core.sync_stop import clear as _clear_stop
        _clear_stop()
        self._refresh_stop_btn()
        self._ensure_poll()
        # 更新操作欄顯示
        iid = self._tree_ids.get(name)
        if iid:
            vals = list(self._tree.item(iid, "values"))
            vals[8] = "⟳"
            self._tree.item(iid, values=vals)
        logging.getLogger(__name__).info("▶ 單一同步開始：%s", name)
        threading.Thread(
            target=self._single_module_thread,
            args=(name,),
            daemon=True,
        ).start()

    def _single_module_thread(self, name: str):
        """單一模組同步執行緒（背景）。"""
        logger = logging.getLogger(__name__)
        # 找對應的 service module/function
        entry = next(((m, f) for n, m, f in MODULES if n == name), None)
        if entry is None:
            logger.error("找不到模組定義：%s", name)
            self._single_syncing.discard(name)
            return

        mod_path, func_name = entry
        t0 = datetime.now()
        status = "success"
        fetched = upserted = err_count = 0
        duration = 0.0

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # 2026-07-15：跨行程鎖，避免與後端排程同時寫入 portal.db
            from app.core.sync_lock import sync_lock

            mod  = importlib.import_module(mod_path)
            func = getattr(mod, func_name)
            with sync_lock(name):
                if inspect.iscoroutinefunction(func):
                    result = loop.run_until_complete(func())
                else:
                    result = func()
            duration = round((datetime.now() - t0).total_seconds(), 2)
            if isinstance(result, dict):
                fetched   = result.get("fetched",  0)
                upserted  = result.get("upserted", 0)
                _e        = result.get("errors",   0)
                # 相容 int（計數）或 list（明細）兩種格式
                err_count = _e if isinstance(_e, int) else len(_e)
                if err_count > 0:
                    status = "partial"
                    _log_sync_errors(name, _e)
            if isinstance(result, dict) and result.get("stopped") and status != "error":
                status = "stopped"
        except Exception as exc:
            duration  = round((datetime.now() - t0).total_seconds(), 2)
            from app.core.sync_stop import SyncStopped
            if isinstance(exc, SyncStopped):
                status    = "stopped"
                err_count = 0
                logger.warning("單一同步 ■ %s 已停止（正在執行的 SQL 已完成，之後的 SQL 未送出）", name)
            else:
                status    = "error"
                err_count = 1
                logger.error("單一同步 ✗ %s：%s", name, exc, exc_info=True)
        finally:
            loop.close()
        if status not in ("error", "stopped"):
            _stock_refresh_hook(name)

        status_txt = {"success": "✓ 成功", "partial": "~ 部分", "error": "✗ 失敗", "stopped": "■ 已停止"}[status]
        start_str  = t0.strftime("%H:%M:%S")
        logger.info(
            "單一同步 %s %s fetched=%d upserted=%d dur=%.1fs",
            name, status_txt, fetched, upserted, duration,
        )

        self.after(
            0, self._on_sync_done_single,
            name, status, status_txt, start_str,
            f"{duration:.1f}", fetched, upserted, err_count,
        )

    # ── 錯誤篩選 ─────────────────────────────────────────────────────────────
    def _toggle_filter(self):
        """切換「只顯示錯誤」/「全部顯示」。"""
        self._filter_active = not self._filter_active
        self._apply_filter(active=self._filter_active)

    def _apply_filter(self, active: bool):
        """
        active=True  → detach 所有非 error/partial 的列（只留錯誤）
        active=False → reattach 所有列，按原始模組順序排列
        """
        if active:
            # 先確保全部都在（以免重複 detach）
            self._apply_filter(active=False)
            # 取得這次有錯誤的模組名稱集合
            error_names = {
                r["name"] for r in self._last_results
                if r["status"] in ("error", "partial")
            }
            for name, iid in self._tree_ids.items():
                if name not in error_names:
                    self._tree.detach(iid)
            # 更新按鈕外觀（啟用中）
            self._btn_filter.config(
                bg=C_ERROR, fg="white",
                text=f"✕  取消篩選（顯示全部）",
            )
        else:
            # 按使用者自訂順序（self._module_order）reattach 所有列
            for idx, name in enumerate(self._module_order):
                iid = self._tree_ids.get(name)
                if iid:
                    # reattach 若已在樹中不會出錯（tkinter 會忽略）
                    try:
                        self._tree.reattach(iid, "", idx)
                    except tk.TclError:
                        pass
            # 更新按鈕外觀（未啟用）
            bad = sum(
                1 for r in self._last_results
                if r["status"] in ("error", "partial")
            )
            if bad > 0:
                self._btn_filter.config(
                    bg="#3c2020", fg=C_ERROR,
                    text=f"⚠  只顯示錯誤（{bad}）",
                    state=tk.NORMAL,
                )
            else:
                self._btn_filter.config(
                    text="⚠  只顯示錯誤",
                    bg="#3c2020", fg=C_ERROR,
                    state=tk.NORMAL,
                )

    # ── 模組暫停 / 恢復 ──────────────────────────────────────────────────────
    # ─────────────────────────────────────────────────────────────────────────
    # Config 讀寫（disabled_modules + module_schedules 合併存一個 JSON）
    # ─────────────────────────────────────────────────────────────────────────
    def _load_config(self) -> dict:
        """讀取 sync_tool_config.json，回傳完整 dict。"""
        try:
            if _CONFIG_PATH.exists():
                return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}

    def _save_config(self, data: dict):
        """將 config dict 寫回 sync_tool_config.json。"""
        try:
            _CONFIG_PATH.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logging.getLogger(__name__).warning("無法儲存設定：%s", exc)

    @staticmethod
    def _load_disabled() -> set[str]:
        """從 sync_tool_config.json 讀取暫停模組清單。"""
        try:
            if _CONFIG_PATH.exists():
                data = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
                return set(data.get("disabled_modules", []))
        except Exception:
            pass
        return set()

    def _save_disabled(self):
        """將目前暫停清單合併寫回 sync_tool_config.json（保留其他欄位）。"""
        try:
            data = self._load_config()
            data["disabled_modules"] = sorted(self._disabled_modules)
            self._save_config(data)
        except Exception as exc:
            logging.getLogger(__name__).warning("無法儲存暫停設定：%s", exc)

    # ── 排程 last_run 持久化 ─────────────────────────────────────────────────
    # ⚠️ 為什麼要存檔：interval 模式的「上次執行時間」原本只在記憶體，於是
    #    ① 畫面上算不出「下次什麼時候跑」（使用者看不到排程活著，就會去按
    #       自動同步間隔，兩套機制打架）
    #    ② 程式一開，所有 interval 模組的 elapsed 都是無限大 → **全部立刻
    #       一起觸發**，而且每次重開都來一次
    #    ③ 各模組的計時被迫在開機時同步化，本來自然錯開的變成擠在同一分鐘
    @staticmethod
    def _load_sched_last_run() -> dict[str, datetime]:
        """從 config 讀取各模組的上次排程執行時間。"""
        out: dict[str, datetime] = {}
        try:
            if _CONFIG_PATH.exists():
                data = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
                for name, iso in (data.get("sched_last_run") or {}).items():
                    try:
                        out[name] = datetime.fromisoformat(iso)
                    except (ValueError, TypeError):
                        # 單一筆壞掉不影響其他筆；當成「沒跑過」處理
                        continue
        except Exception:
            pass
        return out

    def _save_sched_last_run(self, name: str | list[str], when: datetime):
        """把上次排程執行時間合併寫回 config（保留其他欄位）。

        name 可以是單一模組，也可以是一串 —— 全體同步結束後要一次更新
        數十個模組，逐一寫檔會開關檔案數十次。
        """
        names = [name] if isinstance(name, str) else list(name)
        if not names:
            return
        try:
            data = self._load_config()
            runs = data.get("sched_last_run") or {}
            for n in names:
                runs[n] = when.isoformat(timespec="seconds")
            # 已從 MODULES 移除的模組不必永久留著
            valid = {n for n, _, _ in MODULES} | {MAIL_KEY}
            data["sched_last_run"] = {k: v for k, v in runs.items() if k in valid}
            self._save_config(data)
        except Exception as exc:
            logging.getLogger(__name__).warning("無法儲存排程執行時間：%s", exc)

    # ── 模組同步順序（可拖曳排序 / 右鍵上移下移）────────────────────────────────
    @staticmethod
    def _compute_module_order() -> list[str]:
        """
        讀取 sync_tool_config.json 的 module_order，並與目前 MODULES 清單同步：
          - 已儲存且仍存在的模組 → 依儲存順序排列
          - 新增到 MODULES 但尚未存在於儲存順序的模組 → 附加於清單末端
          - 已從 MODULES 移除的模組名稱 → 自動濾除
        """
        try:
            data = json.loads(_CONFIG_PATH.read_text(encoding="utf-8")) if _CONFIG_PATH.exists() else {}
        except Exception:
            data = {}
        saved = data.get("module_order", [])
        current_names = [n for n, _, _ in MODULES]
        current_set = set(current_names)
        order = [n for n in saved if n in current_set]
        order_set = set(order)
        for n in current_names:
            if n not in order_set:
                order.append(n)
        return order

    def _persist_module_order(self):
        """讀取目前 Treeview 顯示順序，更新記憶體排序並寫回 config（下次同步依此順序執行）。"""
        order = [self._tree.item(iid, "values")[0] for iid in self._tree.get_children()]
        order = [n for n in order if n]
        self._module_order = order
        data = self._load_config()
        data["module_order"] = order
        self._save_config(data)

    def _move_module(self, name: str, delta: int):
        """右鍵選單「上移一項 / 下移一項」：調整模組同步順序並存檔。"""
        if self._filter_active:
            logging.getLogger(__name__).warning("篩選模式下無法調整順序，請先取消篩選")
            return
        try:
            idx = self._module_order.index(name)
        except ValueError:
            return
        new_idx = idx + delta
        if new_idx < 0 or new_idx >= len(self._module_order):
            return
        self._module_order[idx], self._module_order[new_idx] = (
            self._module_order[new_idx], self._module_order[idx],
        )
        iid = self._tree_ids.get(name)
        if iid:
            self._tree.move(iid, "", new_idx)
        data = self._load_config()
        data["module_order"] = self._module_order
        self._save_config(data)
        logging.getLogger(__name__).info("↕ 已調整模組順序：%s", name)

    def get_module_schedules(self) -> dict:
        """讀取 module_schedules 設定，回傳 dict[module_name, schedule_dict]。"""
        return self._load_config().get("module_schedules", {})

    def save_module_schedules(self, schedules: dict):
        """將 module_schedules 合併寫回 config（保留 disabled_modules 等其他欄位）。"""
        data = self._load_config()
        data["module_schedules"] = schedules
        self._save_config(data)

    def _on_tree_right_click(self, event: tk.Event):
        """右鍵點擊 Treeview 行 → 彈出暫停/恢復選單。"""
        iid = self._tree.identify_row(event.y)
        if not iid:
            return
        name = self._tree.item(iid, "values")[0]
        if not name:
            return

        menu = tk.Menu(self, tearoff=0,
                       bg=C_PANEL, fg=C_TEXT,
                       activebackground="#094771", activeforeground="white",
                       relief=tk.FLAT, bd=1)

        if name in self._disabled_modules:
            menu.add_command(
                label=f"▶  恢復同步：{name}",
                command=lambda: self._set_module_disabled(name, False),
            )
        else:
            menu.add_command(
                label=f"⏸  暫停同步：{name}",
                command=lambda: self._set_module_disabled(name, True),
            )

        menu.add_separator()
        if self._disabled_modules:
            menu.add_command(
                label="▶  恢復全部已暫停模組",
                command=self._enable_all_modules,
            )

        # ── 排程快捷（單模組，不必開整批對話框）──────────────────────────
        menu.add_separator()
        cur      = (self.get_module_schedules().get(name) or {})
        cur_mode = cur.get("mode", "off")
        cur_ivl  = cur.get("interval_minutes")

        sched_menu = tk.Menu(menu, tearoff=0,
                             bg=C_PANEL, fg=C_TEXT,
                             activebackground="#094771", activeforeground="white",
                             relief=tk.FLAT, bd=1)
        sched_menu.add_command(
            label=("●  " if cur_mode == "off" else "    ") + "關閉（僅手動）",
            command=lambda: self._quick_set_schedule(name, "off"),
        )
        sched_menu.add_separator()
        for _lbl, _mins in QUICK_INTERVALS:
            _mark = "●  " if (cur_mode == "interval" and cur_ivl == _mins) else "    "
            sched_menu.add_command(
                label=_mark + _lbl,
                command=lambda m=_mins: self._quick_set_schedule(
                    name, "interval", interval_minutes=m),
            )
        sched_menu.add_separator()
        sched_menu.add_command(
            label=("●  " if cur_mode == "daily" else "    ") + "每日指定時間…",
            command=lambda: self._quick_set_daily(name),
        )
        if cur_mode == "weekly":
            sched_menu.add_command(
                label="●  每週（請用「⚙ 排程設定」調整）", state=tk.DISABLED,
            )
        menu.add_cascade(
            label=f"🕐  排程：{self._sched_cell(name)}", menu=sched_menu,
        )

        menu.add_separator()
        menu.add_command(
            label="⬆  上移一項",
            command=lambda: self._move_module(name, -1),
        )
        menu.add_command(
            label="⬇  下移一項",
            command=lambda: self._move_module(name, 1),
        )

        menu.tk_popup(event.x_root, event.y_root)

    def _set_module_disabled(self, name: str, disabled: bool):
        """設定單一模組的暫停/啟用狀態，並更新 UI 和設定檔。"""
        iid = self._tree_ids.get(name)
        if not iid:
            return

        if disabled:
            self._disabled_modules.add(name)
            self._tree.item(
                iid,
                values=(name, self._sched_cell(name), "⏸ 暫停",
                        "—", "—", "—", "—", "—", "—", ""),
                tags=("disabled",),
            )
            logging.getLogger(__name__).info("⏸  已暫停模組：%s", name)
        else:
            self._disabled_modules.discard(name)
            self._tree.item(
                iid,
                values=(name, self._sched_cell(name), "—",
                        "—", "—", "—", "—", "—", "—", "▶ 同步"),
                tags=("pending",),
            )
            logging.getLogger(__name__).info("▶  已恢復模組：%s", name)

        self._save_disabled()
        self._update_sync_btn_label()

    # ── 排程快捷設定（右鍵）──────────────────────────────────────────────────
    def _quick_set_schedule(self, name: str, mode: str, **kw):
        """從右鍵選單直接設定單一模組的排程，寫檔後立即刷新「排程」欄。"""
        schedules = self.get_module_schedules()
        if mode == "off":
            schedules[name] = {"mode": "off"}
        elif mode == "interval":
            schedules[name] = {"mode": "interval",
                               "interval_minutes": int(kw["interval_minutes"])}
        elif mode == "daily":
            schedules[name] = {"mode": "daily", "time": kw["time"]}
        else:
            return
        self.save_module_schedules(schedules)

        # ⚠️ 改成 interval 時把計時歸零，否則若上次執行時間是很久以前，
        #    下一次 tick（最多 30 秒後）會立刻觸發 —— 使用者剛按完設定
        #    就看到它開始同步，會以為是自己按錯了。
        if mode == "interval":
            now = datetime.now()
            self._sched_last_interval[name] = now
            self._save_sched_last_run(name, now)

        logging.getLogger(__name__).info(
            "[排程] 已設定 %s → %s", name, schedules[name],
        )
        self._refresh_schedule_column()
        self._lbl_bottom.config(text=f"[排程] {name}：{self._sched_cell(name)}")

    def _quick_set_daily(self, name: str):
        """右鍵 →「每日指定時間…」：問一個 HH:MM 就好。"""
        import re as _re
        from tkinter import messagebox, simpledialog

        cur = (self.get_module_schedules().get(name) or {}).get("time", "08:00")
        val = simpledialog.askstring(
            "每日排程",
            f"{name}\n\n每天幾點執行？（24 小時制 HH:MM）",
            initialvalue=cur, parent=self,
        )
        if val is None:
            return
        val = val.strip()
        if not _re.match(r"^\d{1,2}:\d{2}$", val):
            messagebox.showerror("格式錯誤", "請輸入 HH:MM，例如 08:00", parent=self)
            return
        h, m = (int(x) for x in val.split(":"))
        if not (0 <= h <= 23 and 0 <= m <= 59):
            messagebox.showerror("時間超出範圍", "小時 0–23、分鐘 0–59", parent=self)
            return
        self._quick_set_schedule(name, "daily", time=f"{h:02d}:{m:02d}")

    def _enable_all_modules(self):
        """恢復全部已暫停模組。"""
        for name in list(self._disabled_modules):
            self._set_module_disabled(name, False)

    # ── Log 錯誤篩選 ─────────────────────────────────────────────────────────
    def _toggle_log_filter(self):
        """切換 Log 面板「只顯示錯誤」/「顯示全部」。"""
        self._log_filter_active = not self._log_filter_active
        self._apply_log_filter(active=self._log_filter_active)

    def _apply_log_filter(self, active: bool):
        """
        active=True  → ScrolledText 只重繪 WARNING / ERROR / CRITICAL 條目
        active=False → ScrolledText 重繪所有 buffer 條目
        """
        self._log_filter_active = active
        self._log_text.config(state=tk.NORMAL)
        self._log_text.delete("1.0", tk.END)

        entries = self._log_buffer
        if active:
            entries = [(m, c, lv) for (m, c, lv) in entries
                       if lv >= logging.WARNING]
            self._btn_log_filter.config(
                bg=C_ERROR, fg="white",
                text="✕  取消篩選（顯示全部 Log）",
            )
        else:
            self._btn_log_filter.config(
                bg="#3c2020", fg=C_ERROR,
                text="⚠  只顯示錯誤 Log",
            )

        for msg, color, _ in entries:
            tag = f"c{color[1:]}"
            self._log_text.tag_config(tag, foreground=color)
            self._log_text.insert(tk.END, msg, tag)

        self._log_text.see(tk.END)
        self._log_text.config(state=tk.DISABLED)

    # ── 寄送報修未完成報表 ───────────────────────────────────────────────────
    def _on_send_repair_report(self):
        """點擊「寄送報修未完成報表」按鈕。"""
        if self._running:
            logging.getLogger(__name__).warning("同步中，請稍後再寄送報表")
            return
        self._btn_send_repair.config(state=tk.DISABLED, text="寄送中…")
        self._lbl_status.config(text="寄送報修報表…", fg=C_ACCENT)
        threading.Thread(target=self._send_repair_report_thread, daemon=True).start()

    def _send_repair_report_thread(self):
        """
        背景執行 force_send_now（強制寄送，不檢查 is_enabled / 不防重複）。
        完成後還原按鈕狀態並在 Log 顯示結果。
        """
        logger = logging.getLogger(__name__)
        now = datetime.now()
        year, month = now.year, now.month
        logger.info("━━━  手動觸發：寄送報修未完成報表（%d年%02d月）  ━━━", year, month)
        t0 = datetime.now()
        try:
            from app.core.database import SessionLocal as _SL
            from app.services.repair_report_service import force_send_now as _send
            with _SL() as db:
                result = _send(db, year=year, month=month)
            dur = round((datetime.now() - t0).total_seconds(), 1)
            sent, failed = result.get("sent", 0), result.get("failed", 0)
            if failed == 0:
                logger.info("✓ 報修未完成報表寄送完成：sent=%d failed=%d（%.1fs）", sent, failed, dur)
            else:
                logger.warning("⚠ 報修未完成報表寄送部分失敗：sent=%d failed=%d（%.1fs）", sent, failed, dur)
            self.after(0, self._on_send_repair_done, failed == 0, dur)
        except Exception as exc:
            dur = round((datetime.now() - t0).total_seconds(), 1)
            logger.error("✗ 寄送失敗：%s", exc, exc_info=True)
            self.after(0, self._on_send_repair_done, False, dur)

    def _on_send_repair_done(self, success: bool, dur: float):
        """寄送完成後更新 UI（必須在主執行緒呼叫）。"""
        ts = datetime.now().strftime("%H:%M:%S")
        if success:
            self._lbl_status.config(text=f"✓ 報表寄送完成  {ts}", fg=C_SUCCESS)
            self._lbl_bottom.config(text=f"報修未完成報表寄送完成（{dur:.1f}s）  {ts}")
        else:
            self._lbl_status.config(text=f"⚠ 報表寄送失敗  {ts}", fg=C_ERROR)
            self._lbl_bottom.config(text=f"⚠ 報修未完成報表寄送失敗，請查看 Log  {ts}")
        self._btn_send_repair.config(state=tk.NORMAL, text="📧 寄送報修未完成報表")

    # ── 「排程」欄顯示 ───────────────────────────────────────────────────────
    def _schedule_text(self, name: str, schedules: dict | None = None) -> str:
        """該模組的排程摘要，例如「每60分 · 14:30」「每日 08:00 · 明天」。

        ⚠️ 這一欄是整個改版的重點。原本排程設定完關掉對話框，主畫面上一點
           痕跡都沒有，只有「自動同步間隔」有倒數在跑 —— **看得見的那個就贏了**，
           使用者只會去按它，然後兩套機制打架。
        """
        from datetime import timedelta

        if schedules is None:
            schedules = self.get_module_schedules()
        cfg  = schedules.get(name) or {}
        mode = cfg.get("mode", "off")
        now  = datetime.now()

        if mode == "interval":
            ivl = int(cfg.get("interval_minutes") or 0)
            if ivl <= 0:
                return "—"
            last = self._sched_last_interval.get(name)
            if last is None:
                return f"每{ivl}分 · 待命"
            nxt = last + timedelta(minutes=ivl)
            if nxt <= now:
                return f"每{ivl}分 · 即將"
            if nxt.date() != now.date():
                return f"每{ivl}分 · {nxt:%m/%d %H:%M}"
            return f"每{ivl}分 · {nxt:%H:%M}"

        if mode == "daily":
            t = cfg.get("time") or "--:--"
            done = self._sched_daily_done.get(name)
            # dedup key 與 _scheduler_tick 的寫法一致：(日期, 設定時間)
            if done and done[0] == now.date() and done[1] == t:
                return f"每日 {t} · 明天"
            return f"每日 {t} · 今天"

        if mode == "weekly":
            t  = cfg.get("time") or "--:--"
            wd = int(cfg.get("weekday") or 0)
            names_wd = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
            wd_name = names_wd[wd] if 0 <= wd <= 6 else "?"
            return f"每{wd_name} {t}"

        return "—"

    def _sched_cell(self, name: str) -> str:
        """給各處組 values 用的快取讀取（避免每列都去讀一次設定檔）。"""
        return self._sched_text_cache.get(name, "—")

    def _refresh_schedule_column(self):
        """更新所有列的「排程」欄與頂部總覽（每 30 秒一次，設定變更後也會呼叫）。

        ⚠️ 只讀一次設定檔，再套用到 39 列 —— 逐列讀檔等於一次刷新開關檔案 39 次。
        """
        # ⚠️ 先取消既有的排程刷新 job。本函式除了自己每 30 秒排一次，還會被
        #    設定變更、同步完成等處呼叫 —— 不取消就會愈疊愈多，跟 [1.96.41]
        #    修掉的 _schedule_next_auto 計時器疊加是同一個坑。
        if self._sched_refresh_job is not None:
            try:
                self.after_cancel(self._sched_refresh_job)
            except Exception:
                pass
            self._sched_refresh_job = None

        try:
            schedules = self.get_module_schedules()
        except Exception:
            schedules = {}

        enabled = 0
        for name, iid in list(self._tree_ids.items()):
            txt = self._schedule_text(name, schedules)
            self._sched_text_cache[name] = txt
            if txt != "—":
                enabled += 1
            try:
                vals = list(self._tree.item(iid, "values"))
                if len(vals) >= 2 and vals[1] != txt:
                    vals[1] = txt
                    self._tree.item(iid, values=tuple(vals))
            except tk.TclError:
                continue   # 列已被 detach（篩選模式）或視窗關閉中

        # 報修寄信不在表格裡，但要算進總覽
        mail_txt = self._schedule_text(MAIL_KEY, schedules)
        self._sched_text_cache[MAIL_KEY] = mail_txt
        if mail_txt != "—":
            enabled += 1

        try:
            total = len(MODULES) + 1        # +1 = 報修報表寄信
            if enabled == 0:
                self._lbl_sched_summary.config(
                    text=f"未設定任何排程（{total} 個項目全部只能手動執行）",
                    fg=C_WARN,
                )
            else:
                self._lbl_sched_summary.config(
                    text=f"{enabled} / {total} 個項目已排程", fg=C_TEXT,
                )
            qsize = self._task_queue.qsize()
            self._lbl_sched_next.config(
                text=f"佇列 {qsize} 項待執行" if qsize else ""
            )
        except tk.TclError:
            return

        self._sched_refresh_job = self.after(30_000, self._refresh_schedule_column)

    def _reset_interval_timers_after_full_sync(self):
        """全體同步結束後，把 interval 模式模組的計時歸零。

        ⚠️ 否則 14:00 手動全跑、14:05 排程又把同一個模組再跑一次。
        ⚠️ **daily / weekly 不能碰**：它的語意是「每天的這個時間」而不是
           「距上次多久」，手動跑過不該讓今天的排程消失。
        """
        now = datetime.now()
        names = [
            n for n, cfg in self.get_module_schedules().items()
            if cfg.get("mode") == "interval" and n not in self._disabled_modules
        ]
        if names:
            for n in names:
                self._sched_last_interval[n] = now
            self._save_sched_last_run(names, now)   # 一次寫檔
            logging.getLogger(__name__).info(
                "[排程] 全體同步完成，%d 個間隔模組的計時已歸零", len(names)
            )
        self._refresh_schedule_column()

    # ── 排程執行緒 ───────────────────────────────────────────────────────────
    def _scheduler_loop(self):
        """
        背景排程主迴圈，每 30 秒 tick 一次。
        讀取 sync_tool_config.json 的 module_schedules，依模式觸發任務。
        """
        import time
        logger = logging.getLogger(__name__)
        logger.info("[排程] 排程執行緒啟動（每 30 秒檢查一次）")
        while self._sched_thread_running:
            try:
                self._scheduler_tick()
            except Exception as exc:
                logger.error("[排程] tick 發生例外：%s", exc, exc_info=True)
            time.sleep(30)
        logger.info("[排程] 排程執行緒結束")

    def _scheduler_tick(self):
        """
        單次排程檢查：
          - interval 模式：距上次執行已超過設定分鐘數 → 觸發
          - daily 模式：目前時間在設定 HH:MM 同一分鐘內、且今天尚未觸發 → 觸發
        """
        schedules = self.get_module_schedules()
        if not schedules:
            return

        now   = datetime.now()
        today = now.date()
        logger = logging.getLogger(__name__)

        for module_name, cfg in schedules.items():
            mode = cfg.get("mode", "off")
            if mode == "off":
                continue

            if mode == "interval":
                ivl = cfg.get("interval_minutes", 0)
                if ivl <= 0:
                    continue
                # 全體同步中或此模組正在單獨同步中 → 跳過，下次再試
                if self._running or module_name in self._single_syncing:
                    continue
                last = self._sched_last_interval.get(module_name)
                elapsed = (now - last).total_seconds() if last else float("inf")
                if elapsed >= ivl * 60:
                    self._sched_last_interval[module_name] = now
                    self._save_sched_last_run(module_name, now)
                    logger.info("[排程] ⏱ 間隔觸發：%s（%d 分鐘）", module_name, ivl)
                    self.after(0, self._lbl_bottom.config,
                               {"text": f"[排程] ⏱ 觸發：{module_name}"})
                    self._trigger_scheduled(module_name)

            elif mode == "daily":
                time_str = cfg.get("time", "")
                if not time_str:
                    continue
                try:
                    h, m = map(int, time_str.split(":"))
                except ValueError:
                    logger.warning("[排程] 指定時間格式錯誤（%s）：%s", module_name, time_str)
                    continue
                # 目前時間在目標分鐘內，且 (今天, 設定時間) 組合尚未觸發
                # ⚠️ dedup key 包含 time_str：改了時間後同一天仍可重新觸發
                done_key = self._sched_daily_done.get(module_name)
                if (now.hour == h and now.minute == m
                        and done_key != (today, time_str)):
                    self._sched_daily_done[module_name] = (today, time_str)
                    logger.info("[排程] 🕐 每日觸發：%s（設定 %s）", module_name, time_str)
                    self.after(0, self._lbl_bottom.config,
                               {"text": f"[排程] 🕐 觸發：{module_name}（{time_str}）"})
                    self._trigger_scheduled(module_name)

            elif mode == "weekly":
                time_str = cfg.get("time", "07:00")
                try:
                    weekday = int(cfg.get("weekday", 0))  # 0=週一, 6=週日
                    h, m = map(int, time_str.split(":"))
                except (ValueError, TypeError):
                    logger.warning("[排程] 每週設定格式錯誤（%s）：weekday=%s time=%s",
                                   module_name, cfg.get("weekday"), time_str)
                    continue
                _WD_NAMES = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
                wd_name   = _WD_NAMES[weekday] if 0 <= weekday <= 6 else f"weekday={weekday}"
                # dedup key 格式與 daily 不同，避免互相覆蓋
                dedup_val = f"weekly:{weekday}:{time_str}"
                done_key  = self._sched_daily_done.get(module_name)
                if (now.weekday() == weekday
                        and now.hour == h and now.minute == m
                        and done_key != (today, dedup_val)):
                    self._sched_daily_done[module_name] = (today, dedup_val)
                    logger.info("[排程] 📅 每週觸發：%s（%s %s）", module_name, wd_name, time_str)
                    self.after(0, self._lbl_bottom.config,
                               {"text": f"[排程] 📅 觸發：{module_name}（{wd_name} {time_str}）"})
                    self._trigger_scheduled(module_name)

    def _trigger_scheduled(self, module_name: str):
        """將排程任務加入 FIFO 佇列，由 runner thread 依序執行（避免 SQLite 競爭）。"""
        logger = logging.getLogger(__name__)
        if module_name == MAIL_KEY:
            self._task_queue.put((module_name, self._scheduled_mail_thread, ()))
        else:
            if module_name in self._disabled_modules:
                logger.info("[排程] 模組已暫停，跳過：%s", module_name)
                return
            self._task_queue.put((module_name, self._scheduled_sync_thread, (module_name,)))
        qsize = self._task_queue.qsize()
        logger.info("[排程] 加入佇列：%s（佇列共 %d 項）", module_name, qsize)
        self.after(0, self._lbl_bottom.config,
                   {"text": f"[排程] 佇列：{module_name}（共 {qsize} 項待執行）"})

    def _task_runner_loop(self):
        """
        FIFO 任務 runner（獨立 thread，永久執行）。
        scheduler tick 只負責入佇列，本 thread 依序取出並執行，
        確保同一時間絕不會有兩個同步/寄信任務並發，避免 SQLite 鎖定。
        """
        logger = logging.getLogger(__name__)
        logger.info("[排程] 任務 runner 執行緒啟動")
        while self._sched_thread_running:
            try:
                module_name, func, args = self._task_queue.get(timeout=1)
                remaining = self._task_queue.qsize()
                logger.info("[排程] ▶ 開始執行：%s（佇列剩 %d 項）",
                            module_name, remaining)
                self.after(0, self._lbl_bottom.config,
                           {"text": f"[排程] ▶ 執行中：{module_name}（佇列剩 {remaining} 項）"})
                try:
                    func(*args)
                except Exception as exc:
                    logger.error("[排程] 執行例外 %s：%s", module_name, exc, exc_info=True)
                finally:
                    self._task_queue.task_done()
            except queue.Empty:
                pass   # 沒有任務，繼續等
        logger.info("[排程] 任務 runner 執行緒結束")

    def _scheduled_sync_thread(self, name: str):
        """排程觸發的單一模組同步（背景執行緒）。"""
        import time as _time
        logger = logging.getLogger(__name__)
        entry = next(((m, f) for n, m, f in MODULES if n == name), None)
        if entry is None:
            logger.error("[排程] 找不到模組定義：%s", name)
            return

        # 若全體同步進行中，先排隊等待（逾時見 SCHED_WAIT_TIMEOUT_SEC）
        wait = 0
        while self._running and wait < SCHED_WAIT_TIMEOUT_SEC:
            if wait == 0:
                logger.info("[排程] 全體同步進行中，%s 等待中…", name)
            _time.sleep(5); wait += 5
        if self._running:
            logger.warning("[排程] 等待全體同步逾時（%d 秒），略過：%s",
                           SCHED_WAIT_TIMEOUT_SEC, name)
            return
        if self._closing:
            return
        if wait > 0:
            logger.info("[排程] 已等待全體同步 %d 秒，開始執行：%s", wait, name)

        self._single_syncing.add(name)
        from app.core.sync_stop import clear as _clear_stop
        _clear_stop()
        self._refresh_stop_btn()
        self._ensure_poll()
        mod_path, func_name = entry
        t0       = datetime.now()
        status   = "success"
        fetched  = upserted = err_count = 0
        duration = 0.0

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # 2026-07-15：跨行程鎖，避免與後端排程同時寫入 portal.db
            from app.core.sync_lock import sync_lock

            mod  = importlib.import_module(mod_path)
            func = getattr(mod, func_name)
            with sync_lock(name):
                if inspect.iscoroutinefunction(func):
                    result = loop.run_until_complete(func())
                else:
                    result = func()
            duration = round((datetime.now() - t0).total_seconds(), 2)
            if isinstance(result, dict):
                fetched   = result.get("fetched",  0)
                upserted  = result.get("upserted", 0)
                _e        = result.get("errors",   0)
                err_count = _e if isinstance(_e, int) else len(_e)
                if err_count > 0:
                    status = "partial"
                    _log_sync_errors(name, _e)
        except Exception as exc:
            duration  = round((datetime.now() - t0).total_seconds(), 2)
            status    = "error"
            err_count = 1
            logger.error("[排程] 同步失敗 %s：%s", name, exc, exc_info=True)
        finally:
            loop.close()
        if status != "error":
            _stock_refresh_hook(name)

        status_txt = {"success": "✓ 成功", "partial": "~ 部分", "error": "✗ 失敗", "stopped": "■ 已停止"}[status]
        logger.info("[排程] 同步完成 %s %s fetched=%d upserted=%d dur=%.1fs",
                    name, status_txt, fetched, upserted, duration)
        start_str = t0.strftime("%H:%M:%S")
        self.after(
            0, self._on_sync_done_single,
            name, status, status_txt, start_str,
            f"{duration:.1f}", fetched, upserted, err_count,
        )

    def _scheduled_mail_thread(self):
        """排程觸發的報修報表寄信（背景執行緒）。"""
        logger = logging.getLogger(__name__)
        now = datetime.now()
        year, month = now.year, now.month
        logger.info("[排程] 📧 報修未完成報表寄信觸發（%d年%02d月）", year, month)
        t0 = datetime.now()
        try:
            from app.core.database import SessionLocal as _SL
            from app.services.repair_report_service import force_send_now as _send
            with _SL() as db:
                result = _send(db, year=year, month=month)
            dur  = round((datetime.now() - t0).total_seconds(), 1)
            sent = result.get("sent", 0)
            fail = result.get("failed", 0)
            if fail == 0:
                logger.info("[排程] 📧 寄信完成：sent=%d（%.1fs）", sent, dur)
                self.after(0, self._lbl_bottom.config,
                           {"text": f"[排程] 📧 報修報表寄信完成 sent={sent}（{dur:.1f}s）"})
            else:
                logger.warning("[排程] 📧 寄信部分失敗：sent=%d failed=%d（%.1fs）",
                               sent, fail, dur)
                self.after(0, self._lbl_bottom.config,
                           {"text": f"⚠ [排程] 📧 報修報表寄信部分失敗 sent={sent} failed={fail}"})
        except Exception as exc:
            dur = round((datetime.now() - t0).total_seconds(), 1)
            logger.error("[排程] 📧 寄信失敗：%s", exc, exc_info=True)
            self.after(0, self._lbl_bottom.config,
                       {"text": "⚠ [排程] 📧 報修報表寄信失敗，請查看 Log"})

    # ── 排程設定對話框 ────────────────────────────────────────────────────────
    def _open_schedule_dialog(self):
        """開啟「每模組排程設定」對話框。"""
        dlg = tk.Toplevel(self)
        dlg.title("⚙ 排程設定")
        dlg.configure(bg=C_BG)
        dlg.resizable(True, True)
        dlg.grab_set()   # modal

        # ── 說明 ──────────────────────────────────────────────────────────────
        tk.Label(
            dlg,
            text="各模組可獨立設定排程模式。設定後由 sync_tool 的排程 thread 執行。",
            bg=C_BG, fg=C_DIM,
            font=("Microsoft JhengHei UI", 9),
            wraplength=700,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, padx=16, pady=(10, 0))

        # ── 可捲動區域 ────────────────────────────────────────────────────────
        outer = tk.Frame(dlg, bg=C_BG)
        outer.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        canvas = tk.Canvas(outer, bg=C_BG, highlightthickness=0)
        vsb = tk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        inner = tk.Frame(canvas, bg=C_BG)
        canvas_win = canvas.create_window((0, 0), window=inner, anchor=tk.NW)

        def _on_inner_configure(event):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _on_canvas_configure(event):
            canvas.itemconfig(canvas_win, width=event.width)

        inner.bind("<Configure>", _on_inner_configure)
        canvas.bind("<Configure>", _on_canvas_configure)

        # 滑鼠滾輪支援
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

        # ── 表頭 ──────────────────────────────────────────────────────────────
        hdr_cfg = [
            ("模組名稱",         220, tk.W),
            ("模式",             240, tk.CENTER),
            ("間隔（分鐘）",     130, tk.CENTER),
            ("星期",             110, tk.CENTER),
            ("時間（HH:MM）",   130, tk.CENTER),
        ]
        for col_idx, (text, width, anchor) in enumerate(hdr_cfg):
            lbl = tk.Label(
                inner, text=text,
                bg="#2d2d2d", fg=C_DIM,
                font=("Microsoft JhengHei UI", 9, "bold"),
                width=width // 10, anchor=anchor,
                relief=tk.FLAT, padx=6, pady=4,
            )
            lbl.grid(row=0, column=col_idx, padx=2, pady=(0, 2), sticky=tk.EW)

        # ── 載入已儲存設定 ────────────────────────────────────────────────────
        saved = self.get_module_schedules()

        # 排程項目 = 所有同步模組 + 報修報表寄信（使用 module-level MAIL_KEY）
        sched_items = [(name,) for name, _, _ in MODULES] + [(MAIL_KEY,)]

        INTERVAL_CHOICES = [
            ("關閉（僅手動）", 0),
            ("15 分", 15),
            ("30 分", 30),
            ("1 小時", 60),
            ("2 小時", 120),
            ("4 小時", 240),
            ("8 小時", 480),
        ]
        INTERVAL_VALUES = [v for _, v in INTERVAL_CHOICES]
        INTERVAL_LABELS = [l for l, _ in INTERVAL_CHOICES]

        WEEKDAY_LABELS = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
        WEEKDAY_VALUES = [0, 1, 2, 3, 4, 5, 6]

        # 存放每列的控制變數
        row_vars: list[dict] = []   # [{mode_var, interval_var, time_var, ...}, ...]

        for row_idx, (name,) in enumerate(sched_items, start=1):
            cfg = saved.get(name, {})
            mode_val = cfg.get("mode", "off")  # off | interval | daily
            ivl_val  = cfg.get("interval_minutes", 60)
            time_val = cfg.get("time", "08:00")

            # 模組名稱
            is_mail = (name == MAIL_KEY)
            row_bg = "#1a2e1a" if is_mail else (C_PANEL if row_idx % 2 == 0 else C_BG)

            tk.Label(
                inner, text=name,
                bg=row_bg, fg="#4ec9b0" if is_mail else C_TEXT,
                font=("Microsoft JhengHei UI", 9, "bold" if is_mail else "normal"),
                anchor=tk.W, padx=6, pady=4,
            ).grid(row=row_idx, column=0, padx=2, pady=1, sticky=tk.EW)

            # 讀取 weekly 設定（weekday 預設週一=0）
            wd_val = cfg.get("weekday", 0)

            # 模式 Radiobuttons（關閉 / 間隔 / 指定時間 / 每週）
            mode_var = tk.StringVar(value=mode_val)
            mode_frame = tk.Frame(inner, bg=row_bg)
            mode_frame.grid(row=row_idx, column=1, padx=2, pady=1, sticky=tk.EW)

            for m_label, m_val in [
                ("關閉", "off"), ("間隔", "interval"),
                ("每日", "daily"), ("每週", "weekly"),
            ]:
                tk.Radiobutton(
                    mode_frame, text=m_label, variable=mode_var, value=m_val,
                    bg=row_bg, fg=C_TEXT, selectcolor="#094771",
                    activebackground=row_bg, activeforeground=C_ACCENT,
                    font=("Microsoft JhengHei UI", 9),
                ).pack(side=tk.LEFT, padx=3)

            # 間隔 Combobox
            interval_var = tk.StringVar()
            # 找對應 label
            try:
                ivl_label = INTERVAL_LABELS[INTERVAL_VALUES.index(ivl_val)]
            except ValueError:
                ivl_label = INTERVAL_LABELS[0]
            interval_var.set(ivl_label)

            ivl_cb = ttk.Combobox(
                inner, textvariable=interval_var,
                values=INTERVAL_LABELS,
                width=12, state="readonly",
                font=("Microsoft JhengHei UI", 9),
            )
            ivl_cb.grid(row=row_idx, column=2, padx=6, pady=1)

            # 星期 Combobox（供 weekly 模式使用）
            weekday_var = tk.StringVar()
            try:
                wd_label = WEEKDAY_LABELS[WEEKDAY_VALUES.index(int(wd_val))]
            except (ValueError, IndexError):
                wd_label = WEEKDAY_LABELS[0]
            weekday_var.set(wd_label)

            wd_cb = ttk.Combobox(
                inner, textvariable=weekday_var,
                values=WEEKDAY_LABELS,
                width=7, state="readonly",
                font=("Microsoft JhengHei UI", 9),
            )
            wd_cb.grid(row=row_idx, column=3, padx=4, pady=1)

            # 指定時間 Entry (HH:MM) — daily 與 weekly 共用
            time_var = tk.StringVar(value=time_val)
            time_entry = tk.Entry(
                inner, textvariable=time_var,
                width=8,
                bg="#2d2d2d", fg=C_TEXT,
                insertbackground=C_ACCENT,
                font=("Consolas", 10),
                relief=tk.FLAT,
            )
            time_entry.grid(row=row_idx, column=4, padx=6, pady=1)

            # 動態啟用/停用控制項
            # ⚠️ 必須用 closure factory，避免 trace_add 傳入的 3 個位置參數
            def _make_state_updater(_mv, _cb, _wd_cb, _entry):
                def _update(*_args):
                    m = _mv.get()
                    _cb.configure(state="readonly" if m == "interval" else "disabled")
                    _wd_cb.configure(state="readonly" if m == "weekly" else "disabled")
                    _entry.configure(
                        state=tk.NORMAL if m in ("daily", "weekly") else tk.DISABLED
                    )
                return _update

            _updater = _make_state_updater(mode_var, ivl_cb, wd_cb, time_entry)
            mode_var.trace_add("write", _updater)
            _updater()   # 初始套用

            row_vars.append({
                "name":         name,
                "mode_var":     mode_var,
                "interval_var": interval_var,
                "weekday_var":  weekday_var,
                "time_var":     time_var,
            })

        # ── 按鈕列 ────────────────────────────────────────────────────────────
        btn_frame = tk.Frame(dlg, bg=C_BG, pady=8)
        btn_frame.pack(fill=tk.X, padx=16)

        def _on_save():
            import re as _re
            result = {}
            for rv in row_vars:
                name     = rv["name"]
                mode     = rv["mode_var"].get()
                ivl_lbl  = rv["interval_var"].get()
                wd_lbl   = rv["weekday_var"].get()
                time_str = rv["time_var"].get().strip()

                # 驗證指定時間格式（daily / weekly 共用）
                if mode in ("daily", "weekly"):
                    if not _re.match(r"^\d{2}:\d{2}$", time_str):
                        from tkinter import messagebox
                        messagebox.showerror("格式錯誤", f"「{name}」的指定時間格式必須為 HH:MM，例如 07:00", parent=dlg)
                        return

                try:
                    ivl_val = INTERVAL_VALUES[INTERVAL_LABELS.index(ivl_lbl)]
                except ValueError:
                    ivl_val = 0

                try:
                    wd_val = WEEKDAY_VALUES[WEEKDAY_LABELS.index(wd_lbl)]
                except ValueError:
                    wd_val = 0

                entry = {"mode": mode}
                if mode == "interval":
                    entry["interval_minutes"] = ivl_val
                elif mode == "daily":
                    entry["time"] = time_str
                elif mode == "weekly":
                    entry["weekday"] = wd_val
                    entry["time"]    = time_str
                result[name] = entry

            self.save_module_schedules(result)
            logging.getLogger(__name__).info(
                "[排程設定] 已儲存 %d 個模組排程設定", len(result)
            )
            canvas.unbind_all("<MouseWheel>")
            dlg.destroy()
            self._refresh_schedule_column()   # 存檔後「排程」欄立即反映

        def _on_cancel():
            canvas.unbind_all("<MouseWheel>")
            dlg.destroy()

        tk.Button(
            btn_frame, text="✓  儲存",
            bg=C_BTN, fg="white",
            activebackground="#1177bb", activeforeground="white",
            font=("Microsoft JhengHei UI", 10, "bold"),
            relief=tk.FLAT, padx=18, pady=5,
            command=_on_save, cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            btn_frame, text="取消",
            bg="#3c3c3c", fg=C_TEXT,
            activebackground="#555555",
            font=("Microsoft JhengHei UI", 10),
            relief=tk.FLAT, padx=12, pady=5,
            command=_on_cancel, cursor="hand2",
        ).pack(side=tk.LEFT)

        # ── 視窗大小與置中 ────────────────────────────────────────────────────
        dlg.update_idletasks()
        row_count   = len(sched_items) + 1   # +1 表頭
        dlg_height  = min(row_count * 34 + 130, 700)
        dlg.geometry(f"860x{dlg_height}")
        # 置中於主視窗
        x = self.winfo_x() + (self.winfo_width()  - 860) // 2
        y = self.winfo_y() + (self.winfo_height() - dlg_height) // 2
        dlg.geometry(f"860x{dlg_height}+{max(0,x)}+{max(0,y)}")
        dlg.minsize(700, 400)

    # ── 清除 Log ─────────────────────────────────────────────────────────────
    def _on_clear(self):
        self._log_buffer.clear()
        self._log_filter_active = False
        self._btn_log_filter.config(
            bg="#3c2020", fg=C_ERROR,
            text="⚠  只顯示錯誤 Log",
        )
        self._log_text.config(state=tk.NORMAL)
        self._log_text.delete("1.0", tk.END)
        self._log_text.config(state=tk.DISABLED)

    # ── 開啟時：清掉占住同步鎖的舊行程 ──────────────────────────────────────
    def _check_stale_sync_lock(self):
        """
        同步鎖若被「本機另一個 sync_tool 行程」占住，詢問後結束它。
        PID 由鎖的持有者資訊查出，並確認命令列是 sync_tool 才動手
        （後端服務、其他機器、PID 已換人使用的行程都不會被結束）。
        """
        logger = logging.getLogger(__name__)
        try:
            holder = _find_sync_lock_holder()
            if holder is None:
                return
            module, pid, started = holder
            if not messagebox.askyesno(
                    "同步鎖被占用",
                    f"另一個同步工具行程（PID {pid}）自 {started} 起占住同步鎖"
                    f"（模組：{module}）。\n\n"
                    "如果您沒有另一個正在同步的視窗，請按「是」結束它。\n"
                    "要結束這個行程嗎？",
                    parent=self):
                logger.warning("同步鎖仍由 PID %d 占用，使用者選擇不結束", pid)
                return
            # 對話框開著的期間狀況可能已改變，結束前再確認一次
            holder = _find_sync_lock_holder()
            if holder is None or holder[1] != pid:
                logger.info("同步鎖已釋放或換人持有，不結束任何行程")
                return
            os.kill(pid, signal.SIGTERM)   # Windows 上等同 Stop-Process
            logger.warning("已結束占住同步鎖的舊行程 PID %d（%s，自 %s）", pid, module, started)
        except Exception as exc:
            logger.warning("檢查同步鎖持有者失敗（不影響使用）：%s", exc)

    # ── 關閉視窗 ─────────────────────────────────────────────────────────────
    def _on_close(self):
        if self._closing:
            return
        busy = self._running or bool(self._single_syncing)
        if busy and not messagebox.askyesno(
                "同步進行中", "要停止同步並關閉視窗嗎？", parent=self):
            return
        self._closing = True
        self._sched_thread_running = False
        while not self._task_queue.empty():      # 丟掉尚未開始的排程
            try:
                self._task_queue.get_nowait()
            except queue.Empty:
                break
        if self._running or self._single_syncing:
            self._on_stop_sync()
        self._wait_then_close(time.monotonic() + 120)

    def _wait_then_close(self, deadline: float):
        if (self._running or self._single_syncing) and time.monotonic() < deadline:
            self.after(500, self._wait_then_close, deadline)
            return
        self.destroy()

    # ── 關閉時清理 ───────────────────────────────────────────────────────────
    def destroy(self):
        self._sched_thread_running = False   # 通知排程 thread 結束
        if self._sched_refresh_job:
            try:
                self.after_cancel(self._sched_refresh_job)
            except Exception:
                pass
        root = logging.getLogger()
        if self._gui_handler:
            root.removeHandler(self._gui_handler)
        if self._startup_fh:
            root.removeHandler(self._startup_fh)
            self._startup_fh.close()
        super().destroy()


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = SyncApp()
    app.mainloop()
    # 保底：即使還有執行緒卡住也結束行程，資料庫連線一斷 PostgreSQL 就放鎖。
    # 用 os._exit 是為了跳過 logging.shutdown（上次就卡在那裡）。
    os._exit(0)
