# -*- coding: utf-8 -*-
"""
修正「維春樂群簽呈 new-tab/13」退件統計來源的 source_key 與啟用狀態。

預設：只檢查、列出將執行的動作，不寫入任何資料。
加 --apply：才會真正寫入（先備份 JSON，再於同一交易內更新）。

做的事（依 11/13 裁示「維春樂群 = 樂群」）：
  1. return_stats_record：source_key「維春樂群|memo|new-tab/13」→「樂群|memo|new-tab/13」，company 改為「樂群」
  2. return_stats_source：「樂群|memo|new-tab/13」設為啟用；「維春樂群|memo|new-tab/13」設為停用
  3. 若兩個 key 底下有相同 ragic_record_id，直接中止（避免重複計算）

執行前請先停止 sync_tool 與後端，避免同步同時寫入。

用法（在 Windows 本機、backend 目錄下）：
    python fix_return_record_source.py            # 只檢查
    python fix_return_record_source.py --apply    # 寫入
"""
import argparse
import json
import os
import sys
from datetime import datetime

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

PATH = "new-tab/13"
OLD_KEY = "維春樂群|memo|new-tab/13"
NEW_KEY = "樂群|memo|new-tab/13"
NEW_COMPANY = "樂群"


def line(title=""):
    print("\n" + "=" * 70)
    if title:
        print(title)
        print("=" * 70)


def show_state(db) -> dict:
    line("[1] 目前狀態")
    sources = db.execute(text(
        "SELECT source_key, company, is_active, sort_order FROM return_stats_source "
        "WHERE ragic_path = :p ORDER BY sort_order"), {"p": PATH}).mappings().all()
    for s in sources:
        print(f"  來源：{dict(s)}")
    counts = db.execute(text(
        "SELECT source_key, company, COUNT(*) AS n FROM return_stats_record "
        "WHERE source_key IN (:o, :n) GROUP BY source_key, company"),
        {"o": OLD_KEY, "n": NEW_KEY}).mappings().all()
    for c in counts:
        print(f"  記錄：{dict(c)}")
    conflicts = db.execute(text(
        "SELECT COUNT(*) FROM return_stats_record a JOIN return_stats_record b "
        "ON a.ragic_record_id = b.ragic_record_id "
        "WHERE a.source_key = :o AND b.source_key = :n"),
        {"o": OLD_KEY, "n": NEW_KEY}).scalar()
    print(f"  兩 key 間重複的 ragic_record_id：{conflicts} 筆")
    return {"sources": [dict(s) for s in sources], "conflicts": conflicts,
            "old_count": sum(c["n"] for c in counts if c["source_key"] == OLD_KEY),
            "new_count": sum(c["n"] for c in counts if c["source_key"] == NEW_KEY)}


def backup_old_rows(db) -> str:
    rows = db.execute(text(
        "SELECT * FROM return_stats_record WHERE source_key = :o"), {"o": OLD_KEY}).mappings().all()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(BACKEND_DIR, f"backup_return_stats_{ts}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump([dict(r) for r in rows], f, ensure_ascii=False, indent=2, default=str)
    return path


def main():
    parser = argparse.ArgumentParser(description="修正 new-tab/13 退件統計來源 key 與啟用狀態")
    parser.add_argument("--apply", action="store_true", help="真的寫入（預設只檢查）")
    args = parser.parse_args()

    print(f"Portal：{BACKEND_DIR}")
    print(f"資料庫：{settings.DATABASE_URL.split('@')[-1]}")
    print(f"模式：{'寫入（--apply）' if args.apply else '只檢查（未加 --apply，不會寫入）'}")

    db = SessionLocal()
    try:
        state = show_state(db)
        db.rollback()

        src_keys = {s["source_key"] for s in state["sources"]}
        problems = []
        if OLD_KEY not in src_keys:
            problems.append(f"找不到來源 {OLD_KEY}")
        if NEW_KEY not in src_keys:
            problems.append(f"找不到來源 {NEW_KEY}")
        if state["conflicts"]:
            problems.append(f"兩個 key 有 {state['conflicts']} 筆重複的 ragic_record_id，中止")
        if state["new_count"]:
            problems.append(f"{NEW_KEY} 底下已有 {state['new_count']} 筆記錄，中止（請先人工確認）")

        line("[2] 將執行的動作")
        print(f"  a. return_stats_record：{state['old_count']} 筆 source_key 改為 {NEW_KEY}，company 改為 {NEW_COMPANY}")
        print(f"  b. return_stats_source：{NEW_KEY} → 啟用；{OLD_KEY} → 停用")

        if problems:
            line("[中止] 條件不符，不會寫入")
            for p in problems:
                print(f"  ✘ {p}")
            return

        if not args.apply:
            line("未寫入。確認上面的動作無誤後，加 --apply 再執行。")
            return

        line("[3] 寫入")
        backup = backup_old_rows(db)
        print(f"  已備份 {state['old_count']} 筆到：{backup}")
        try:
            r1 = db.execute(text(
                "UPDATE return_stats_record SET source_key = :n, company = :c "
                "WHERE source_key = :o"), {"n": NEW_KEY, "c": NEW_COMPANY, "o": OLD_KEY}).rowcount
            db.execute(text(
                "UPDATE return_stats_source SET is_active = TRUE WHERE source_key = :n"), {"n": NEW_KEY})
            db.execute(text(
                "UPDATE return_stats_source SET is_active = FALSE WHERE source_key = :o"), {"o": OLD_KEY})
            db.commit()
            print(f"  ✔ 已更新 {r1} 筆記錄，並調整來源啟用狀態")
        except Exception as exc:
            db.rollback()
            print(f"  ✘ 寫入失敗，已回復，未變更資料：{exc}")
            return

        line("[4] 驗證")
        after = show_state(db)
        db.rollback()
        ok = after["new_count"] == state["old_count"] and after["old_count"] == 0
        print("  ✔ 驗證通過" if ok else "  ✘ 驗證不符，請檢查")
        print("  下一步：執行一次退件統計同步（sync_tool 或 /api/v1 的手動同步），再確認 record 97 的 source_key。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
