"""行動計劃初版匯入：把 app/services/action_plan_seed.json 寫入指定年度，並發布為 v1。

用法（在 backend 目錄）：
    python scripts/import_action_plan_seed.py --year 2027 [--user 系統匯入]

冪等：該年度已有已發布版本時拒絕執行，避免覆寫使用者編輯。
資料來源：20261216_116年考核kpo 及行動計劃-更新各部門需求.xls，工作表「2027年資訊專案行動計劃」。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.database import SessionLocal  # noqa: E402
from app.core.time import twnow  # noqa: E402
from app.models.action_plan import ActionPlanVersion, ActionPlanItem, ActionPlanItemMonth, ActionPlanItemOwner  # noqa: E402
import re  # noqa: E402

_SPLIT = re.compile(r"[&、，,/\s]+")
from app.services import action_plan_service as svc  # noqa: E402

SEED = os.path.join(os.path.dirname(__file__), "..", "app", "services", "action_plan_seed.json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2027)
    ap.add_argument("--user", default="系統匯入")
    args = ap.parse_args()

    with open(SEED, encoding="utf-8") as f:
        items = json.load(f)

    db = SessionLocal()
    try:
        if svc.latest_published(db, args.year) is not None:
            print("該年度已有發布版本，停止匯入以免覆寫。")
            return
        draft = svc.get_draft(db, args.year)
        if draft is None:
            draft = ActionPlanVersion(plan_year=args.year, status="draft", created_by=args.user, created_at=twnow())
            db.add(draft)
            db.flush()
        for it in items:
            row = ActionPlanItem(
                version_id=draft.id, item_key=it["item_key"], section=it["section"],
                item_no=it["item_no"], name=it["name"], company=it.get("company"), weight=it["weight"],
                need_dept=it["need_dept"], vendor=it["vendor"], approval_date=it["approval_date"],
                owner=it["owner"], members=it["members"], owner_dept=it["owner_dept"],
                remark=it["remark"], sort_order=it["sort_order"],
            )
            db.add(row)
            db.flush()
            people = [p for p in (x.strip() for x in _SPLIT.split((it["owner"] or "").replace("\n", " "))) if p]
            for idx, person in enumerate(people):
                db.add(ActionPlanItemOwner(item_id=row.id, person=person[:64], task=None, sort_order=idx))
            for ym, state in it["months"].items():
                db.add(ActionPlanItemMonth(item_id=row.id, ym=ym, state=state))
        db.commit()
        svc.publish(db, args.year, args.user, "初版匯入（1216 Excel）")
        print(f"已匯入 {len(items)} 列並發布 v1。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
