"""
週期採購料號主檔 → Ragic「春大直零件耗材表」同步（2026-12-28）

表單：https://ap12.ragic.com/soutlet001/luqun-public-works-repair-reporting-system/10

比對鍵：Portal `item_code`  ↔  Ragic「集團料號」。

寫入規則（不覆蓋 Ragic 既有資料）：
  - Ragic 沒有這個料號          → 新增
  - Ragic 已有、某些欄位是空白  → 只補那些空白欄位
  - Ragic 已有值且與 Portal 不同 → 只列出，不覆蓋
  - Portal 欄位是空的            → 不送（不會清掉 Ragic 的值）
  - 永遠不刪除 Ragic 資料；停用料號不新增
  - 疑似同一料號（少了 CH- 前綴、品名相同但料號不同、料號重複）→ 不寫入，列出讓人判斷

只送六個欄位：品名、集團料號、規格、分類、製造商、參考單價。
單位、類別代碼、庫存數量、圖片等一律不動。

寫入開關：`settings.RAGIC_CP_ITEMS_PUSH_ENABLED`，預設 False＝只預覽（dry-run）。
頁面按鈕與 sync_tool.py 走同一支 `run()`，開關對兩邊都有效。

模組頂層只 import 標準函式庫，讓 build_plan() 可以不裝套件直接測試。
"""
import logging
from collections import Counter
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

COMPANY_CODE = "CH"   # 「春大直零件耗材表」只收春大直料號

# Ragic 欄位代號（2026-12-28 唯讀核對）
F_NAME   = "1022154"  # 品名
F_CODE   = "1022153"  # 集團料號
F_SPEC   = "1022356"  # 規格
F_CAT    = "1022156"  # 分類
F_MAKER  = "1022157"  # 製造商（Portal 帶預設供應商名稱）
F_PRICE  = "1022175"  # 參考單價

FIELDS = [
    (F_NAME, "item_name", "品名"),
    (F_CODE, "item_code", "集團料號"),
    (F_SPEC, "spec", "規格"),
    (F_CAT, "category", "分類"),
    (F_MAKER, "maker", "製造商"),
    (F_PRICE, "price", "參考單價"),
]

MAX_CONSECUTIVE_ERRORS = 5


class RagicPushError(Exception):
    """可直接顯示給使用者的錯誤訊息。"""


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _price(value) -> str:
    """單價正規化：空白、非數字、0 以下一律視為沒有值。"""
    raw = _text(value).replace("$", "").replace(",", "")
    if not raw:
        return ""
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return ""
    if not number.is_finite() or number <= 0:
        return ""
    out = format(number.quantize(Decimal("0.0001")), "f")
    return out.rstrip("0").rstrip(".") if "." in out else out


def _values(item: dict) -> dict:
    out = {key: _text(item.get(key)) for _, key, _ in FIELDS}
    out["price"] = _price(item.get("price"))
    return out


def _same(key: str, portal: str, ragic: str) -> bool:
    if key == "price":
        return portal == _price(ragic)
    return portal == _text(ragic)


def build_plan(items: list[dict], ragic_rows: dict) -> dict:
    """
    items：已依公司／類別／啟用篩選過的 Portal 料號
           [{item_code, item_name, spec, category, maker, price}]
    ragic_rows：{ragic_id: {欄位代號: 值}}
    """
    by_code: dict[str, list] = {}
    by_name: dict[str, list] = {}
    for rid, row in ragic_rows.items():
        code, name = _text(row.get(F_CODE)).upper(), _text(row.get(F_NAME))
        if code:
            by_code.setdefault(code, []).append((rid, row))
        if name:
            by_name.setdefault(name, []).append((rid, row))

    name_count = Counter(_text(i.get("item_name")) for i in items)
    plan = {"create": [], "fill": [], "diff": [], "suspect": [], "same_count": 0}
    matched: set = set()

    for item in items:
        v = _values(item)
        code, name = v["item_code"], v["item_name"]
        base = {"item_code": code, "item_name": name}
        if not code or not name:
            plan["suspect"].append({**base, "reason": "Portal 缺料號或品名"})
            continue

        hits = by_code.get(code.upper(), [])
        if len(hits) > 1:
            matched.update(rid for rid, _ in hits)
            plan["suspect"].append({**base, "reason": f"Ragic 有 {len(hits)} 筆相同集團料號"})
            continue

        if not hits:
            short = code.upper().removeprefix(f"{COMPANY_CODE}-")
            legacy = by_code.get(short, []) if short != code.upper() else []
            if legacy:
                matched.update(rid for rid, _ in legacy)
                plan["suspect"].append({**base, "reason": f"Ragic 已有無前綴料號 {short}，未新增"})
            elif name in by_name:
                others = "、".join(_text(r.get(F_CODE)) or "（無料號）" for _, r in by_name[name])
                plan["suspect"].append({**base, "reason": f"Ragic 已有同品名（料號 {others}），未新增"})
            elif name_count[name] > 1:
                plan["suspect"].append({**base, "reason": "Portal 有多個料號用同一品名，未新增"})
            else:
                data = {fid: v[key] for fid, key, _ in FIELDS if v[key]}
                plan["create"].append({**base, "data": data, "values": v})
            continue

        rid, row = hits[0]
        matched.add(rid)
        fill, filled, diffs = {}, [], []
        for fid, key, label in FIELDS:
            if key == "item_code" or not v[key]:
                continue
            current = _text(row.get(fid))
            if not current:
                fill[fid] = v[key]
                filled.append({"field": label, "value": v[key]})
            elif not _same(key, v[key], current):
                diffs.append({"field": label, "portal": v[key], "ragic": current})
        if fill:
            plan["fill"].append({**base, "ragic_id": str(rid), "data": fill, "fields": filled})
        if diffs:
            plan["diff"].append({**base, "ragic_id": str(rid), "fields": diffs})
        if not fill and not diffs:
            plan["same_count"] += 1

    plan["ragic_only"] = [
        {"item_code": _text(r.get(F_CODE)), "item_name": _text(r.get(F_NAME))}
        for rid, r in ragic_rows.items() if rid not in matched
    ]
    return plan


def _category_path(cat) -> str:
    """類別三層字串，格式同 cycle_purchase_service._category_path。

    這裡刻意不 import 那支 service：它會連帶載入 fastapi，sync_tool 不需要，
    正式區 2026-12-28 就因 email-validator 套件資訊損壞而在 import 時失敗。
    """
    sub = f"{cat.sub_code} {cat.sub_name}" if cat.sub_name else cat.sub_code
    return f"{cat.major_code} {cat.major_name} / {cat.mid_code} {cat.mid_name} / {sub}"


# ── 讀 Portal ────────────────────────────────────────────────────────────────

def load_portal_items(db, major_codes: list[str]) -> tuple[list[dict], int]:
    """春大直啟用料號（限指定大分類；清單空＝全部）。回傳 (料號, 因類別排除的筆數)。"""
    import importlib
    import pkgutil

    import app.models

    # ⚠ 週採模型之間用字串寫 relationship()，只載入用到的三個會在第一次查詢時
    #   InvalidRequestError（找不到 CyclePurchaseDepartment）。sync_tool 是獨立行程，
    #   沒有別人幫忙載入，所以要把週採模型全部載入。
    for mod in pkgutil.iter_modules(app.models.__path__):
        if mod.name.startswith("cycle_purchase_"):
            importlib.import_module(f"app.models.{mod.name}")
    from app.models.cycle_purchase_category import CyclePurchaseCategory
    from app.models.cycle_purchase_item import CyclePurchaseItem
    from app.models.cycle_purchase_vendor import CyclePurchaseVendor

    cats = {c.id: c for c in db.query(CyclePurchaseCategory).all()}
    vendors = dict(db.query(CyclePurchaseVendor.id, CyclePurchaseVendor.vendor_name).all())
    rows = (
        db.query(CyclePurchaseItem)
        .filter(CyclePurchaseItem.company_code == COMPANY_CODE,
                CyclePurchaseItem.is_active.is_(True))
        .order_by(CyclePurchaseItem.item_code)
        .all()
    )
    items, excluded = [], 0
    for r in rows:
        cat = cats.get(r.category_id)
        # 沒對應類別主檔的料號，用料號第一碼判斷大分類（CH-E0101001 → E）
        major = cat.major_code if cat else r.item_code.removeprefix(f"{COMPANY_CODE}-")[:1]
        if major_codes and major.upper() not in major_codes:
            excluded += 1
            continue
        items.append({
            "item_code": r.item_code,
            "item_name": r.item_name,
            "spec": r.spec,
            "category": _category_path(cat) if cat else None,
            "maker": vendors.get(r.default_vendor_id),
            "price": r.unit_price,
        })
    return items, excluded


# ── Ragic ────────────────────────────────────────────────────────────────────

def _sheet_url() -> str:
    from app.core.config import settings
    return (f"https://{settings.RAGIC_CP_ITEMS_SERVER_URL}/"
            f"{settings.RAGIC_CP_ITEMS_ACCOUNT}/{settings.RAGIC_CP_ITEMS_PATH}")


def _client():
    import httpx
    from app.core.config import settings
    if not settings.RAGIC_API_KEY:
        raise RagicPushError("RAGIC_API_KEY 未設定（backend/.env）")
    return httpx.Client(
        timeout=30.0, verify=settings.RAGIC_VERIFY_SSL,
        headers={"Authorization": f"Basic {settings.RAGIC_API_KEY}"},
    )


def _params(**extra) -> dict:
    from app.core.config import settings
    return {"api": "", "version": settings.RAGIC_API_VERSION, **extra}


def _json(resp) -> dict:
    if resp.status_code != 200:
        raise RagicPushError(f"Ragic HTTP {resp.status_code}")
    try:
        body = resp.json()
    except ValueError:
        raise RagicPushError("Ragic 回應不是 JSON（可能是登入頁：API 金鑰無權限或表單已搬移）")
    if not isinstance(body, dict):
        raise RagicPushError("Ragic 回應格式不符")
    return body


def fetch_ragic_rows(client) -> dict:
    """唯讀。任何異常都丟例外——讀不完整就往下做會造成重複新增。"""
    rows: dict = {}
    offset, limit = 0, 500
    while True:
        body = _json(client.get(_sheet_url(), params=_params(naming="EID", limit=limit, offset=offset)))
        if "status" in body:
            raise RagicPushError(f"Ragic 讀取失敗：{body.get('msg') or body.get('status')}")
        batch = {k: v for k, v in body.items() if k.lstrip("-").isdigit()}
        rows.update(batch)
        if len(batch) < limit:
            break
        offset += limit
    if rows and not any(F_CODE in r for r in rows.values()):
        raise RagicPushError("Ragic 回傳的資料沒有「集團料號」欄位（API 金鑰權限或欄位代號有變），已停止")
    return rows


def _write(client, url: str, data: dict) -> None:
    body = _json(client.post(url, params=_params(), json=data))
    if body.get("status") != "SUCCESS":
        raise RagicPushError(str(body.get("msg") or body.get("status") or "Ragic 未回報成功"))


def run(write: bool = False) -> dict:
    """
    產生比對結果；write=True 且寫入開關已開才會寫進 Ragic。
    每次寫入前都重新讀一次 Ragic，重複執行不會重複新增。
    """
    from app.core.config import settings
    from app.core.cycle_purchase_database import CyclePurchaseSessionLocal
    from app.core.sync_stop import is_stop_requested

    enabled = bool(settings.RAGIC_CP_ITEMS_PUSH_ENABLED)
    if write and not enabled:
        raise RagicPushError("寫入開關未開啟（backend/.env 的 RAGIC_CP_ITEMS_PUSH_ENABLED），目前只能預覽")
    major_codes = [c.strip().upper() for c in settings.RAGIC_CP_ITEMS_MAJOR_CODES.split(",") if c.strip()]

    db = CyclePurchaseSessionLocal()
    try:
        items, excluded = load_portal_items(db, major_codes)
    finally:
        db.close()

    created = filled = 0
    errors: list[str] = []
    stopped = False
    with _client() as client:
        ragic_rows = fetch_ragic_rows(client)
        plan = build_plan(items, ragic_rows)
        if write:
            if not ragic_rows:
                raise RagicPushError("Ragic 讀到 0 筆，為避免重複新增，拒絕寫入")
            jobs = [("新增", _sheet_url(), j) for j in plan["create"]]
            jobs += [("補空白", f"{_sheet_url()}/{j['ragic_id']}", j) for j in plan["fill"]]
            streak = 0
            for kind, url, job in jobs:
                if is_stop_requested():
                    stopped = True
                    break
                try:
                    _write(client, url, job["data"])
                except Exception as exc:  # noqa: BLE001 — 逐筆記錄，不中斷其他筆
                    errors.append(f"{kind} {job['item_code']}：{exc}")
                    streak += 1
                    if streak >= MAX_CONSECUTIVE_ERRORS:
                        errors.append(f"連續 {streak} 筆失敗，已停止")
                        break
                    continue
                streak = 0
                if kind == "新增":
                    created += 1
                else:
                    filled += 1

    return {
        "enabled": enabled,
        "written": write,
        "sheet_url": _sheet_url(),
        "major_codes": major_codes,
        "portal_count": len(items),
        "excluded_count": excluded,
        "ragic_count": len(ragic_rows),
        "created": created,
        "filled": filled,
        "stopped": stopped,
        "errors": errors,
        **plan,
    }


def push_to_ragic() -> dict:
    """sync_tool.py 用。寫入開關未開時只做比對、寫 log，不動 Ragic。"""
    from app.core.config import settings

    write = bool(settings.RAGIC_CP_ITEMS_PUSH_ENABLED)
    r = run(write=write)
    mode = "已寫入" if write else "預覽模式，未寫入 Ragic"
    logger.info(
        "[料號同步Ragic]（%s）Portal %d 筆、Ragic %d 筆｜待新增 %d、待補空白 %d、"
        "值不同不覆蓋 %d、疑似重複 %d｜實際新增 %d、補 %d",
        mode, r["portal_count"], r["ragic_count"], len(r["create"]), len(r["fill"]),
        len(r["diff"]), len(r["suspect"]), r["created"], r["filled"],
    )
    return {
        "fetched": r["portal_count"],
        "upserted": r["created"] + r["filled"],
        "errors": r["errors"],
        "stopped": r["stopped"],
    }
