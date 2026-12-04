# -*- coding: utf-8 -*-
"""
唯讀檢查：某筆 Ragic 記錄為什麼沒有進 Portal 資料庫（退件統計 / 簽核掃描）。

只做 GET（Ragic）與 SELECT（資料庫），不寫入、不修改任何資料。

用法（在 Windows 本機執行，需已安裝 backend 的 Python 套件）：
    cd C:\\OneDrive\\_Ragic\\portal\\backend
    python check_return_record.py
    python check_return_record.py 13 97          # 指定表單路徑與記錄編號
    python check_return_record.py new-tab/13 97

環境變數 PORTAL_DIR 可指定 portal 資料夾（預設 C:\\OneDrive\\_Ragic\\portal）。
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PORTAL_DIR = os.environ.get("PORTAL_DIR", r"C:\OneDrive\_Ragic\portal")
BACKEND_DIR = os.path.join(PORTAL_DIR, "backend")
sys.path.insert(0, BACKEND_DIR)
os.chdir(BACKEND_DIR)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from sqlalchemy import text  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402

HOST = "ap12.ragic.com"
ACCOUNT = "soutlet001"
APPROVER = "楊國鼎"
DEFAULT_PATH = "new-tab/13"
DEFAULT_RID = "97"
COMPANY = "樂群"
FORM_TYPE = "memo"


def line(title=""):
    print("\n" + "=" * 70)
    if title:
        print(title)
        print("=" * 70)


def ragic_get(path: str, params: dict) -> dict | list | None:
    """唯讀 GET。Authorization 直接用 RAGIC_API_KEY，不做 base64（依專案規範）。"""
    url = f"https://{HOST}/{ACCOUNT}/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {settings.RAGIC_API_KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        print(f"  HTTP {e.code}：{e.read()[:300].decode('utf-8', errors='replace')}")
        return None
    except Exception as e:
        print(f"  連線失敗：{e}")
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        print(f"  非 JSON 回應：{body[:300]}")
        return None


def flatten_text(obj) -> str:
    if isinstance(obj, dict):
        return " ".join(flatten_text(v) for v in obj.values())
    if isinstance(obj, list):
        return " ".join(flatten_text(v) for v in obj)
    return str(obj)


def check_ragic(path: str, rid: str) -> dict:
    line(f"[1] Ragic 直接查詢：{path}/{rid}")
    data = ragic_get(f"{path}/{rid}", {"api": "", "v": "3"})
    result = {"exists": False, "has_approver": False}
    if isinstance(data, dict) and rid in data and isinstance(data[rid], dict):
        rec = data[rid]
        result["exists"] = True
        result["has_approver"] = APPROVER in flatten_text(rec)
        print("  ✔ 記錄存在")
        for k in ("申請人", "申請日期", "簽核狀態", "_approval_steps", "表單名稱"):
            if k in rec:
                print(f"    {k}：{str(rec[k])[:150]}")
        print(f"    欄位數：{len(rec)}；內含「{APPROVER}」：{'是' if result['has_approver'] else '否'}")
    else:
        print("  ✘ 單筆 GET 沒有取得此記錄（可能已刪除、為草稿，或編號不存在）")
        print(f"    回應摘要：{str(data)[:300]}")

    line(f"[2] Ragic 清單查詢：是否出現在清單中（分頁掃描）")
    found_at = None
    total = 0
    offset = 0
    limit = 200
    while True:
        page = ragic_get(path, {"api": "", "v": "3", "limit": limit, "offset": offset})
        if not isinstance(page, dict) or not page:
            break
        total += len(page)
        if rid in page or int(rid) in page:
            found_at = offset
            break
        if len(page) < limit:
            break
        offset += limit
        if offset > 20000:
            break
    if found_at is not None:
        print(f"  ✔ 清單中有此記錄（分頁 offset {found_at} 之後），清單共掃到 {total} 筆以上")
    else:
        print(f"  ✘ 清單中找不到此記錄（已掃 {total} 筆）")
    result["in_list"] = found_at is not None
    return result


def check_db(path: str, rid: str) -> None:
    source_key = f"{COMPANY}|{FORM_TYPE}|{path}"
    db = SessionLocal()
    try:
        line("[3] 退件統計來源登錄（return_stats_source）")
        src = db.execute(text(
            "SELECT source_key, is_active, sort_order, ragic_path, origin "
            "FROM return_stats_source WHERE ragic_path = :p"), {"p": path}).mappings().all()
        if not src:
            print(f"  ✘ 找不到 ragic_path = {path} 的來源（資料庫還沒植入，代表同步或啟動 seed 沒跑過）")
        for r in src:
            print(f"  {dict(r)}")
        print(f"  預期 source_key：{source_key}")

        line("[4] 退件統計記錄（return_stats_record）")
        rec = db.execute(text(
            "SELECT id, source_key, ragic_record_id, applicant, ragic_status, outcome, "
            "is_deleted, synced_at FROM return_stats_record "
            "WHERE source_key = :k AND ragic_record_id = :r"), {"k": source_key, "r": rid}).mappings().all()
        if rec:
            for r in rec:
                print(f"  ✔ 已入庫：{dict(r)}")
        else:
            print(f"  ✘ 此來源下沒有記錄 {rid}")
        agg = db.execute(text(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN is_deleted THEN 1 ELSE 0 END) AS deleted, "
            "MAX(synced_at) AS last_synced FROM return_stats_record WHERE source_key = :k"),
            {"k": source_key}).mappings().one()
        print(f"  該來源統計：{dict(agg)}")

        line("[5] 簽核掃描（ragic_scan_*）")
        sheet = db.execute(text(
            "SELECT sheet_path, sheet_name, record_count, changed_count, scanned_at "
            "FROM ragic_scan_sheet WHERE sheet_path = :p"), {"p": path}).mappings().all()
        print(f"  表單紀錄：{[dict(s) for s in sheet] or '無'}")
        fp = db.execute(text(
            "SELECT COUNT(*) FROM ragic_scan_fingerprint WHERE sheet_path = :p AND record_id = :r"),
            {"p": path, "r": rid}).scalar()
        print(f"  指紋中是否有此記錄：{'是' if fp else '否'}")
        hit = db.execute(text(
            "SELECT record_id, status_values, scanned_at FROM ragic_scan_hit "
            "WHERE sheet_path = :p AND record_id = :r"), {"p": path, "r": rid}).mappings().all()
        print(f"  命中（含楊國鼎）：{[dict(h) for h in hit] or '無（不含楊國鼎時屬正常）'}")
        db.rollback()
    finally:
        db.close()


def main():
    path = DEFAULT_PATH
    rid = DEFAULT_RID
    if len(sys.argv) == 3:
        path, rid = sys.argv[1].strip("/"), sys.argv[2]
    elif len(sys.argv) == 2:
        rid = sys.argv[1]
    if not path.startswith("new-tab/") and "/" not in path:
        path = f"new-tab/{path}"

    print(f"Portal：{BACKEND_DIR}")
    print(f"資料庫：{settings.DATABASE_URL.split('@')[-1]}")
    print(f"目標：{path}/{rid}")
    if not settings.RAGIC_API_KEY:
        print("RAGIC_API_KEY 為空，請確認 backend/.env")
        return

    r = check_ragic(path, rid)
    check_db(path, rid)

    line("[結論提示]")
    if not r["exists"] and not r["in_list"]:
        print("Ragic 端已查不到此記錄：通常是已刪除或草稿，資料庫不會有它。")
    elif r["exists"] and not r["in_list"]:
        print("單筆查得到、清單查不到：同步用的清單 API 取不到它（檢查是否為草稿或權限問題）。")
    elif r["in_list"]:
        print("Ragic 端存在且在清單中：若 [4] 沒有入庫，請看 [3] 來源是否啟用、"
              "以及 [4] 來源最後同步時間是否晚於 12/03。")


if __name__ == "__main__":
    main()
