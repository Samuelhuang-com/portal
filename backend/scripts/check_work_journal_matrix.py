"""
唯讀比對：工作日誌整月矩陣（請求內查詢快取版）vs 無快取的逐日查詢版。
兩者結果必須逐格相同。只做 SELECT，不寫入任何資料。

用法（在 backend 目錄下，使用正式或測試區的資料庫設定）：
    python scripts/check_work_journal_matrix.py 2026 12 [2026 11 ...]
    （在 backend 目錄或 backend\scripts 下皆可執行）
"""
import json
import os
import sys
import time

# 讓腳本在 backend/scripts 下直接執行也找得到 app 套件
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal
from app.routers import work_journal as wj


def run(year: int, month: int, use_cache: bool) -> tuple[dict, float]:
    db = SessionLocal()
    orig = wj._QueryCacheSession
    if not use_cache:
        wj._QueryCacheSession = lambda session: session  # 關閉快取 = 逐日直接查詢
    try:
        t0 = time.time()
        out = wj.get_work_journal_matrix(
            year=year, month=month, person_scope="named", venue="all", db=db,
        )
        return out, time.time() - t0
    finally:
        wj._QueryCacheSession = orig
        db.close()


def main(argv: list[str]) -> int:
    pairs = list(zip(argv[0::2], argv[1::2]))
    if not pairs:
        print(__doc__)
        return 2
    ok = True
    for y, m in pairs:
        y, m = int(y), int(m)
        cached, t_cached = run(y, m, use_cache=True)
        naive, t_naive = run(y, m, use_cache=False)
        same = json.dumps(cached, ensure_ascii=False, sort_keys=True) == \
               json.dumps(naive, ensure_ascii=False, sort_keys=True)
        total = sum(r["total"] for r in cached["by_category"]["rows"] if r["category"] != "TOTAL")
        print(f"{y}-{m:02d}  快取 {t_cached:.1f}s  逐日 {t_naive:.1f}s  "
              f"類別合計 {total} min  {'相同 ✓' if same else '不同 ✗'}")
        ok = ok and same
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
