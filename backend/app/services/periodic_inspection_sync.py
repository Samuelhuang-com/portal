"""
商場／全棟週期巡檢 同步服務（2026-12-25）

  site   主管排定（主表）         同仁執行（一個子項一筆）
  mall   periodic-inspection/4   periodic-inspection/6
  full   periodic-inspection/8   periodic-inspection/9

規則：
  - 月份只看「排程月份」，不從「編號」推（編號 202612 的排程月份可能是 2027/01）。
  - 「…排程範本」與沒有排程月份的主表不同步。
  - 「巡檢記錄」子表格（時間、人員、照片）只有單筆 API 有，需逐筆 fetch_one。
    近 3 個月與未來的項目每次重抓；更早的只在 Portal 還沒有時抓，避免呼叫數隨月份累積。
  - 單筆抓取失敗時保留 Portal 既有的巡檢記錄，不清空。
  - Ragic 已刪除的排程／項目，在兩張表都抓取成功時才從 Portal 鏡像移除。
"""
import json
import logging
import re
from typing import Any

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.time import twnow
from app.models.periodic_inspection import PeriodicInspBatch, PeriodicInspItem, PeriodicInspWorklog
from app.services.floor_map.common import normalize_date
from app.services.ragic_adapter import RagicAdapter
from app.services.ragic_data_service import parse_images
from app.services.sync_dispatcher import register

logger = logging.getLogger(__name__)

SERVER_URL = getattr(settings, "RAGIC_PERIODIC_INSP_SERVER_URL", "ap12.ragic.com")
ACCOUNT    = getattr(settings, "RAGIC_PERIODIC_INSP_ACCOUNT", "soutlet001")

SITES: dict[str, dict[str, str]] = {
    "mall": {"label": "商場週期巡檢", "master_path": "periodic-inspection/4", "item_path": "periodic-inspection/6"},
    "full": {"label": "全棟週期巡檢", "master_path": "periodic-inspection/8", "item_path": "periodic-inspection/9"},
}

REFRESH_MONTHS = 2   # 本月往前幾個月仍每次重抓巡檢記錄

_MONTH_RE = re.compile(r"(\d{4})\s*[/-]\s*(\d{1,2})")


# ── 轉換 ──────────────────────────────────────────────────────────────────────

def stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(s for s in (stringify(x) for x in value) if s)
    if isinstance(value, dict):
        return stringify(value.get("value") or value.get("label") or "")
    return str(value).strip()


def join_people(value: Any) -> str:
    """人員欄可複選；姓名本身可能含空白，因此以「、」分隔。"""
    if isinstance(value, list):
        return "、".join(s for s in (stringify(x) for x in value) if s)
    return stringify(value)


def to_int(value: Any) -> int:
    try:
        return int(float(stringify(value) or 0))
    except ValueError:
        return 0


def to_float(value: Any) -> float | None:
    try:
        return float(stringify(value).replace(",", ""))
    except ValueError:
        return None


def parse_month(raw: str) -> str:
    m = _MONTH_RE.search(raw or "")
    if not m or not 1 <= int(m.group(2)) <= 12:
        return ""
    return f"{m.group(1)}/{int(m.group(2)):02d}"


def parse_exec_months(value: Any) -> list[int]:
    raw = stringify(value)
    if raw in ("每月", "每月份"):
        return list(range(1, 13))
    return sorted({int(n) for n in re.findall(r"\d+", raw) if 1 <= int(n) <= 12})


def find_worklog_rows(record: dict[str, Any]) -> dict[str, dict]:
    """「巡檢記錄」子表格；Ragic 內部 key 為 _subtable_<數字>，不寫死數字。"""
    for key, val in record.items():
        if str(key).startswith("_subtable_") and isinstance(val, dict):
            rows = {str(k): v for k, v in val.items() if isinstance(v, dict)}
            if rows:
                return rows
    return {}


def summarize_worklogs(rows: list[dict[str, Any]]) -> dict[str, Any]:
    starts = [r["start_time"] for r in rows if r["start_time"]]
    ends   = [r["end_time"] for r in rows if r["end_time"]]
    people: list[str] = []
    for r in rows:
        for name in r["staff_name"].split("、"):
            if name and name not in people:
                people.append(name)
    return {
        "start_time":     min(starts) if starts else "",
        "end_time":       max(ends) if ends else "",
        "inspector_name": "、".join(people),
        "is_completed":   bool(rows) and all(r["start_time"] and r["end_time"] for r in rows),
    }


def parse_worklogs(record: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for key, row in find_worklog_rows(record).items():
        parsed = {
            "key":         key,
            "seq_no":      to_int(row.get("項次")),
            "record_note": stringify(row.get("巡檢記錄")),
            "start_time":  stringify(row.get("時間開始")),
            "end_time":    stringify(row.get("時間結束")),
            "staff_name":  join_people(row.get("巡檢人員")),
            "images":      parse_images(row.get("照片上傳"), server=SERVER_URL, account=ACCOUNT),
        }
        # 表單預設的空白列不是巡檢記錄
        if parsed["record_note"] or parsed["start_time"] or parsed["end_time"] or parsed["staff_name"] or parsed["images"]:
            out.append(parsed)
    return out


def _refresh_from() -> str:
    now = twnow()
    n = now.year * 12 + now.month - 1 - REFRESH_MONTHS
    return f"{n // 12}/{n % 12 + 1:02d}"


# ── 同步 ──────────────────────────────────────────────────────────────────────

async def sync_site(site: str) -> dict[str, Any]:
    cfg = SITES[site]
    tag = f"[PeriodicInsp][{site}]"
    result: dict[str, Any] = {"fetched": 0, "upserted": 0, "worklogs": 0, "removed": 0, "errors": []}
    errors: list[str] = result["errors"]

    master = RagicAdapter(sheet_path=cfg["master_path"], server_url=SERVER_URL, account=ACCOUNT)
    detail = RagicAdapter(sheet_path=cfg["item_path"], server_url=SERVER_URL, account=ACCOUNT)
    try:
        raw_batches = await master.fetch_all()
        raw_items   = await detail.fetch_all()
    except Exception as exc:
        logger.error(f"{tag} 拉取失敗：{exc}")
        errors.append(f"{cfg['label']} 拉取失敗：{exc}")
        return result

    batches: dict[str, dict[str, str]] = {}          # 編號 → {id, month}
    for row_id, raw in raw_batches.items():
        journal_no = stringify(raw.get("編號"))
        month = parse_month(stringify(raw.get("排程月份")))
        if "範本" in journal_no:
            continue
        if not journal_no or not month:
            errors.append(f"主表記錄 {row_id}（{journal_no or '無編號'}）沒有編號或排程月份，未同步")
            continue
        if journal_no in batches:
            errors.append(f"編號 {journal_no} 重複，項目無法分辨屬於哪一張排程，只採用第一張")
            continue
        batches[journal_no] = {"id": f"{site}_{row_id}", "month": month}

    wanted: dict[str, tuple[dict[str, Any], dict[str, str]]] = {}
    for row_id, raw in raw_items.items():
        journal_no = stringify(raw.get("編號"))
        if "範本" in journal_no:
            continue
        batch = batches.get(journal_no)
        if not batch:
            errors.append(f"項目 {row_id} 的編號「{journal_no or '空白'}」找不到對應排程，未同步")
            continue
        wanted[str(row_id)] = (raw, batch)
    result["fetched"] = len(wanted)

    # 先抓單筆明細，再開 DB 交易，避免交易卡在網路等待
    with SessionLocal() as db:
        known = {r[0] for r in db.query(PeriodicInspItem.ragic_id).filter(PeriodicInspItem.site == site)}
    refresh_from = _refresh_from()
    worklogs: dict[str, list[dict[str, Any]]] = {}
    for row_id, (_raw, batch) in wanted.items():
        if batch["month"] < refresh_from and f"{site}_{row_id}" in known:
            continue
        try:
            full = await detail.fetch_one(row_id)
            worklogs[row_id] = parse_worklogs(full.get(row_id, full))
        except Exception as exc:
            errors.append(f"項目 {row_id} 巡檢記錄讀取失敗：{exc}")
            logger.warning(f"{tag} fetch_one({row_id}) 失敗：{exc}")

    now = twnow()
    db = SessionLocal()
    try:
        for journal_no, b in batches.items():
            row = db.get(PeriodicInspBatch, b["id"])
            if row is None:
                row = PeriodicInspBatch(ragic_id=b["id"])
                db.add(row)
            row.site, row.journal_no, row.period_month, row.synced_at = site, journal_no, b["month"], now

        for row_id, (raw, batch) in wanted.items():
            item_id = f"{site}_{row_id}"
            item = db.get(PeriodicInspItem, item_id)
            if item is None:
                item = PeriodicInspItem(ragic_id=item_id)
                db.add(item)
            values: dict[str, Any] = {
                "site":              site,
                "batch_ragic_id":    batch["id"],
                "period_month":      batch["month"],
                "seq_no":            to_int(raw.get("項次")),
                "floor":             stringify(raw.get("樓層")),
                "parent_item":       stringify(raw.get("項目(主)")),
                "child_item":        stringify(raw.get("項目(子)")),
                "frequency":         stringify(raw.get("頻率")),
                "exec_months_raw":   stringify(raw.get("執行月份")),
                "exec_months_json":  json.dumps(parse_exec_months(raw.get("執行月份"))),
                "estimated_minutes": to_int(raw.get("預估耗時")),
                "scheduled_date":    normalize_date(stringify(raw.get("排定日期"))),
                "schedule_end_date": normalize_date(stringify(raw.get("結束日期"))),
                "scheduler_name":    join_people(raw.get("排定人員")),
                "result_raw":        stringify(raw.get("運轉狀況(結果)")),
                "temperature":       stringify(raw.get("度數")),
                "humidity":          stringify(raw.get("濕數")),
                "note":              stringify(raw.get("備註")),
                "work_hours":        to_float(raw.get("維修工時")),
                "synced_at":         now,
            }
            rows = worklogs.get(row_id)
            if rows is not None:
                values.update(summarize_worklogs(rows))
                db.query(PeriodicInspWorklog).filter(
                    PeriodicInspWorklog.item_ragic_id == item_id
                ).delete(synchronize_session=False)
                for w in rows:
                    db.add(PeriodicInspWorklog(
                        ragic_id=f"{item_id}_{w['key']}", item_ragic_id=item_id, seq_no=w["seq_no"],
                        record_note=w["record_note"], start_time=w["start_time"], end_time=w["end_time"],
                        staff_name=w["staff_name"], images_json=json.dumps(w["images"], ensure_ascii=False),
                        synced_at=now,
                    ))
                result["worklogs"] += len(rows)
            for k, v in values.items():
                setattr(item, k, v)
            result["upserted"] += 1

        # Ragic 回空資料時不當成「全部刪除」
        if raw_batches and raw_items:
            keep_items = {f"{site}_{i}" for i in raw_items}
            keep_batches = {f"{site}_{i}" for i in raw_batches}
            gone = sorted(known - keep_items)
            for i in range(0, len(gone), 500):
                part = gone[i:i + 500]
                db.query(PeriodicInspWorklog).filter(
                    PeriodicInspWorklog.item_ragic_id.in_(part)).delete(synchronize_session=False)
                db.query(PeriodicInspItem).filter(
                    PeriodicInspItem.ragic_id.in_(part)).delete(synchronize_session=False)
            for b in db.query(PeriodicInspBatch).filter(PeriodicInspBatch.site == site).all():
                if b.ragic_id not in keep_batches:
                    db.delete(b)
            result["removed"] = len(gone)
        db.commit()
        logger.info(f"{tag} 完成：items={result['upserted']} worklogs={result['worklogs']} "
                    f"removed={result['removed']} errors={len(errors)}")
    except Exception as exc:
        db.rollback()
        result["upserted"] = result["worklogs"] = result["removed"] = 0
        errors.append(f"{cfg['label']} DB 寫入失敗：{exc}")
        logger.error(f"{tag} DB 寫入失敗：{exc}")
    finally:
        db.close()
    return result


@register("mall_periodic_inspection")
async def sync_mall() -> dict[str, Any]:
    return await sync_site("mall")


@register("full_building_periodic_inspection")
async def sync_full() -> dict[str, Any]:
    return await sync_site("full")
