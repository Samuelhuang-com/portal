"""
週期採購 — 彙整單 Service 層（第三期：彙整＋轉採購單）

2026-07-11（與 Samuel 確認之設計，見 models/cycle_purchase_summary.py 開頭說明）：
  - 「產生彙整」只彙總 status == approved 的請購單明細（草稿／已送出／已退回
    一律不算）。同一 cycle_id+period_label+company+item_id 冪等：已經存在的
    彙整列不會被覆寫，只會新增這次才第一次出現的組合。
  - 彙整列的供應商一律來自料號對照表（cycle_purchase_item_mappings）的
    vendor_id，不是料號主檔的 default_vendor_id（見 models/cycle_purchase_item.py
    開頭說明，兩公司合併料號的 default_vendor_id 只會記到單一公司）。
  - 「轉採購單」＝一個公司＋一個供應商（同一週期＋期別內）合成一張採購單。
    只有 status=="draft" 的彙整列才能被轉單；調整量 > 0 的列變成採購明細，
    調整量 == 0 的列（代表「本期決定不訂這個料號」）一併鎖定為 converted、
    回填 po_id，但不會出現在採購明細裡。若這個公司＋供應商在本期完全沒有
    調整量 > 0 的列，不建立採購單（避免產生空的採購單）。
    轉單前會先驗證好所有條件（是否已經轉過、是否有可訂購的列）才動手，
    不會先建立採購單再中途失敗留下半殘資料。

2026-07-16（與 Samuel 確認，「匯總請購單」改版，見 models/cycle_purchase_summary.py
開頭說明）：
  - 彙整粒度從「公司＋料號」改成「公司＋料號＋部門」，group by 的 key 多一個
    department_id（來自請購單本身的 department_id，不是另外讓使用者填）。
  - 新增 list_department_breakdown()：把同一料號底下的多筆部門彙整列，還原成
    「部門別＋部門小計」的畫面（比照 0715 會議「匯總請購單」設計方向）。
  - 新增 push_summary_to_ragic()：把某週期＋期別＋公司範圍內的彙整列，組成一份
    「匯總請購單」文件，呼叫 cycle_purchase_ragic_push（目前是 stub，Ragic 端
    新表單尚未建立）推送出去，成功後在該範圍所有彙整列打上同一個
    ragic_push_batch_no／ragic_pushed／ragic_record_id／ragic_pushed_at。
  - convert_to_po() 本身不需要改動：彙整粒度變細後，同一料號可能對應多筆
    （不同部門）彙整列，會各自變成一筆 PO 明細（不會合併），這是刻意的
    設計——讓部門別的歸屬一路帶到採購單，不需要另外設計「費用分攤」反推。

2026-07-16（第二次調整，與 Samuel 確認，「彙整單產生方式」改版——起因是
「週期＋期別」完全字串比對，期別是自由文字欄位，一旦打字不一致就會查到
0 筆，誤判成「沒有已核准的請購單」）：
  - 拿掉舊版 generate_summary(cycle_id, period_label)：不再靠使用者輸入的
    期別字串去抓已核准請購明細，整條「輸入週期＋期別」的產生路徑已移除，
    不保留備用選項。
  - 新增 list_eligible_requests(cycle_id, company, year_month)：依「週期＋
    公司＋核准月份（approved_at 的年月）」列出所有已核准、尚未被彙整過
    （is_summarized=False）的請購單，供前端畫成勾選清單。
  - 新增 generate_summary_from_requests(request_ids)：只彙總「使用者勾選的
    這些請購單」的明細（不再整批自動撈），period_label 由系統從這些請購單
    本身的 approved_at 推導出「YYYY-MM」（不是「產生當下」的日期，避免
    「7 月的核准單、8 月才有空來彙整」時蓋成 8 月反而失真；使用者不能
    手動輸入）。彙整列若已存在（同一
    cycle_id+period_label+company+item_id+department_id 且狀態仍是
    draft），會把這次的 demand_qty／adjusted_qty 累加上去（支援「這個月
    分好幾批核准、分好幾次彙整」的情境）；若已存在的列狀態不是 draft
    （已經轉單鎖定），則另外新增一筆同 key 的新列承接這次的量，不動
    已鎖定的列（見 models/cycle_purchase_summary.py 關於 UniqueConstraint
    在 SQLite 沒有物理重建、只靠 service 層把關冪等性的說明，這裡是
    刻意利用這個彈性）。
  - 每一張被納入的請購單會標記 is_summarized=True／summary_batch_no／
    summarized_at，之後就不會再出現在可彙整清單裡，避免同一張單被
    重複勾選彙整。

2026-07-17（第三次調整，配合請購單流程大改版——拿掉送出／核准，改成
「關閉」，見 models/cycle_purchase_request.py 與
services/cycle_purchase_request_service.py 開頭說明）：
  - list_eligible_requests()／generate_summary_from_requests() 的判斷條件從
    「status == approved」改成「is_closed == True」：新流程沒有核准這個動作
    了，「關閉」才是「這張單的內容已經定案，可以拿去彙整」的訊號。
  - 月份篩選從「approved_at 的年月」改成直接比對請購單自己的 period_label
    ——因為 period_label 現在是建立當下就系統蓋章的建立月份，不會再有
    「approved_at 落在下個月」這種需要另外用 strftime 換算的情況，直接
    字串相等比對即可，也更貼近使用者「選某個月份」的直覺。
  - period_label 的推導（_period_label_from_requests）也跟著從
    「approved_at.strftime」改成直接讀 requests 自己的 period_label 欄位
    （理論上勾選清單本來就是用同一個 year_month 篩出來的，這裡維持一致性
    檢查是防呆，避免呼叫端繞過清單直接傳入跨月份的 request_ids）。
  - 顯示欄位的 approved_by_name／approved_at 改成 closed_by_name／
    closed_at（沿用 submitted_by_name 顯示原始填單人）。

2026-08-09（第四次調整，與 Samuel 確認，「彙整單退回請購單」）：
起因是實務上會發生「已經彙整好了，但這一期要取消／這張單不該納入」，需要
把已彙整的請購單退回到未彙整狀態。新增兩支：

  - list_summarized_requests(cycle_id, company, year_month)：列出某週期＋
    公司＋期別下**已經被彙整過**（is_summarized=True）的請購單，是
    list_eligible_requests() 的鏡像清單，供退回畫面勾選。
  - unsummarize_request(request_id, reason, user)：把單一一張請購單退回。

**為什麼是「重算」不是「反向扣減」**：彙整列沒有記錄「這列的量是哪幾張
請購單貢獻的」（沒有 lineage 表），而且 generate_summary_from_requests()
是用累加的方式寫進去的，所以無法從彙整列反推要扣多少。退回的作法是：
把該請購單 is_summarized 改回 False 之後，用「同一個週期＋期別＋公司＋
部門，且仍為 is_summarized=True 的請購單」重新加總，覆寫受影響的
draft 彙整列 demand_qty。受影響範圍只限這張請購單自己有出現過的料號
（item_ids）＋這張請購單自己的部門，不會動到其他部門或其他料號的列。

**三個擋下條件**（與 Samuel 確認，任一成立就整筆退回動作失敗，不做部分退回）：
  1. 受影響的彙整列裡有 status != "draft" 或已回填 po_id 的 → 已轉採購單，
     退回會讓採購單對不上帳。
  2. 受影響的彙整列裡有 ragic_pushed=True 的 → 已拋轉 Ragic，退回會造成
     Portal 與 Ragic 不一致（Ragic 端目前是 stub，但欄位已在用）。
  3. 該請購單 is_closed=False（已重新開啟）→ 理論上不會發生（要先關閉才能
     彙整），純防呆。

**人工調整量的處理**（與 Samuel 確認）：重算只覆寫 demand_qty。若某列的
adjusted_qty 曾被人工改過（≠ 重算前的 demand_qty），保留該值與 adjust_reason
不動，只在回傳的 warnings 裡提醒買家複查；沒被改過的才跟著新的 demand_qty
一起走。重算後 demand_qty 歸零的列，**沒有人工調整過才刪除**；有人工調整過
的保留（demand_qty=0）並發警告，避免靜默丟掉買家已經做的決定。
"""
import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Optional

from app.services.cycle_purchase_company_scope import require_company_code
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.core.config import settings
from app.core.time import twnow
from app.models.cycle_purchase_summary import CyclePurchaseSummary
from app.models.cycle_purchase_po import CyclePurchasePO, CyclePurchasePOItem
from app.models.cycle_purchase_cycle import CyclePurchaseCycle
from app.models.cycle_purchase_vendor import CyclePurchaseVendor
from app.models.cycle_purchase_item import CyclePurchaseItem, CyclePurchaseItemMapping
from app.models.cycle_purchase_request import CyclePurchaseRequest, CyclePurchaseRequestItem
from app.models.cycle_purchase_reference import CyclePurchaseAccountCode, CyclePurchaseDepartment
from app.services import cycle_purchase_ragic_push
from app.services import cycle_purchase_seq as seq
from app.models.cycle_purchase_audit import CyclePurchaseAuditLog
from app.services.cycle_purchase_audit_service import record_audit

logger = logging.getLogger(__name__)


class SummaryServiceError(Exception):
    """給 router 轉成適當 HTTP 錯誤用的一般性例外。"""
    pass


# ═══════════════════════════════════════════════════════════════════════════
# 顯示欄位
# ═══════════════════════════════════════════════════════════════════════════

def _attach_summary_display_fields(db: Session, row: CyclePurchaseSummary) -> CyclePurchaseSummary:
    cycle = db.query(CyclePurchaseCycle).filter(CyclePurchaseCycle.id == row.cycle_id).first()
    row.cycle_name = cycle.cycle_name if cycle else None

    row.department_name = None
    # dept_owner_user_id → Ragic 主表「請購人」（必填；帶該部門承辦人的姓名）。
    # 這裡只讀 cycle-purchase.db，承辦人 id → 姓名的跨庫查詢由呼叫端傳
    # resolve_user_names 進來做（本檔維持不碰 portal.db，比照 router 的 _attach_owner_names）。
    #
    # ⚠️ 2026-09-20 移除 `ragic_dept`：Ragic 子表的「部門」欄已改成**自由文字**，
    #    可以直接送部門名稱（「工務部」），不再需要七選一的對照。
    row.dept_owner_user_id = None
    if row.department_id:
        dept = db.query(CyclePurchaseDepartment).filter(CyclePurchaseDepartment.id == row.department_id).first()
        if dept:
            row.department_name = dept.dept_name
            row.dept_owner_user_id = dept.owner_user_id

    # 2026-09-20 新增：Ragic 子表的「會計課目」逐列帶。彙整列本身沒有會科欄位，
    # 會科掛在**料號對照表**上（公司＋部門＋料號 → account_code_id，2026-08-18
    # 起唯一鍵就含 department_id，正是會議要的三維判定）。彙整當下已經把那一列
    # 對照存進 item_mapping_id，所以這裡直接跟著走，不用再查一次公司＋部門＋料號。
    row.account_name = None
    if row.item_mapping_id:
        mapping = (
            db.query(CyclePurchaseItemMapping)
            .filter(CyclePurchaseItemMapping.id == row.item_mapping_id)
            .first()
        )
        if mapping and mapping.account_code_id:
            acct = (
                db.query(CyclePurchaseAccountCode)
                .filter(CyclePurchaseAccountCode.id == mapping.account_code_id)
                .first()
            )
            if acct:
                # 格式由 config 決定（預設「6238 清潔費」這種 代碼＋名稱）。
                # 會計科目主檔的 code 目前有些還是暫定值（CPAC-001…），真的換成
                # 正式代碼之後不用改程式；只想送名稱就把設定改成 "{name}"。
                try:
                    row.account_name = settings.RAGIC_CP_SUMMARY_ACCOUNT_FORMAT.format(
                        code=acct.code or "", name=acct.name or "",
                    ).strip()
                except Exception:  # noqa: BLE001 — 設定寫錯不該擋掉整批拋轉
                    row.account_name = acct.name

    row.vendor_name = None
    if row.vendor_id:
        vendor = db.query(CyclePurchaseVendor).filter(CyclePurchaseVendor.id == row.vendor_id).first()
        if vendor:
            row.vendor_name = vendor.vendor_name

    row.po_no = None
    if row.po_id:
        po = db.query(CyclePurchasePO).filter(CyclePurchasePO.id == row.po_id).first()
        if po:
            row.po_no = po.po_no
    row.is_overdue = _rows_overdue(db, [row])
    return row


# ═══════════════════════════════════════════════════════════════════════════
# 產生彙整（2026-07-16 第二版：勾選請購單產生，見本檔開頭說明）
# ═══════════════════════════════════════════════════════════════════════════

def _period_label_from_requests(requests: list[CyclePurchaseRequest]) -> str:
    """彙整單的期別一律由系統從勾選的請購單本身的 period_label 讀出來
    （格式 YYYY-MM，該欄位是請購單建立當下就系統蓋章的建立月份），不是自由
    文字、也不需要另外換算。勾選的請購單如果 period_label 不一致（理論上
    不會發生，因為前端的可彙整清單本來就是用同一個 year_month 篩出來的，
    這裡是防呆，避免呼叫端繞過清單直接傳入跨月份的 request_ids），直接擋掉。"""
    labels = {r.period_label for r in requests if r.period_label}
    if not labels:
        raise SummaryServiceError("勾選的請購單缺少期別標籤，無法判斷期別")
    if len(labels) > 1:
        raise SummaryServiceError(f"勾選的請購單期別不一致（{sorted(labels)}），請分開彙整")
    return labels.pop()


def _next_summary_generate_batch_no(db: Session, cycle_id: int, company: str, year_month: str) -> str:
    """產生這次「勾選請購單→產生彙整」動作的批次號，蓋章到被納入的請購單上
    （summary_batch_no），跟彙整列本身的 ragic_push_batch_no 是不同用途的批次號。"""
    prefix = f"CPGEN-{year_month.replace('-', '')}-{company}-"
    # 2026-09-20：從 COUNT(DISTINCT)+1 改成最大號+1。這個欄位沒有 UNIQUE，
    # 撞號不會報錯，只會讓兩批不同的彙整共用同一個批次號；而「退回請購單」
    # 會把 summary_batch_no 清成 NULL、計數跟著退回，撞號是遲早的事。
    return seq.next_no(db, CyclePurchaseRequest.summary_batch_no, prefix, 3)


# 2026-09-25（0924 會議第 8 項，Samuel 裁示「標成『逾期，不可拋』」）：
# 週採每期只拋一次，**過了當月的期別不能再彙整、也不能再拋轉 Ragic**。
# 不把單藏起來——仍列在待彙整 TAB，但標「逾期，不可拋」、不給產生彙整按鈕。
OVERDUE_LABEL = "逾期，不可拋"


def is_overdue_period(period_label: Optional[str]) -> bool:
    """期別早於本月。只用在找不到來源請購單的歷史彙整列；
    其他情況一律看請購單的**開單月份**（2026-12-31 預算期別）。"""
    from app.services.cycle_purchase_request_service import _current_period_label
    return bool(period_label) and period_label < _current_period_label()


def _summarized_requests(db: Session, cycle_id: int, period_label: str, company_code: str, dept_ids) -> list:
    ids = [d for d in dept_ids if d]
    if not ids:
        return []
    return (
        db.query(CyclePurchaseRequest)
        .filter(
            CyclePurchaseRequest.cycle_id == cycle_id,
            CyclePurchaseRequest.period_label == period_label,
            CyclePurchaseRequest.company_code == company_code,
            CyclePurchaseRequest.department_id.in_(ids),
            CyclePurchaseRequest.is_summarized == True,  # noqa: E712
        )
        .order_by(CyclePurchaseRequest.request_no)
        .all()
    )


def _rows_overdue(db: Session, rows: list) -> bool:
    """尚未拋轉的彙整列是否逾期：來源請購單有任何一張開單月份已過。"""
    from app.services.cycle_purchase_request_service import is_expired

    unpushed = [r for r in rows if not r.ragic_pushed]
    if not unpushed:
        return False
    first = unpushed[0]
    reqs = _summarized_requests(
        db, first.cycle_id, first.period_label, first.company_code, {r.department_id for r in unpushed}
    )
    if reqs:
        return any(is_expired(r) for r in reqs)
    return is_overdue_period(first.period_label)


def list_pending_requests(db: Session, *, company_code: str) -> list[dict]:
    """「待彙整請購單」TAB（2026-09-25 Samuel 裁示）：全公司「已關閉、尚未彙整」的
    請購單，不分週期／公司／期別，一次列出。數字與左側選單「彙整單」紅點
    （request_service.get_dashboard_todos 的 summary_pending_count）同一個條件，
    兩邊一定對得上。

    這裡只負責「看得到有哪些」；真正要彙整還是走既有的「產生彙整」視窗
    （eligible-requests → generate-from-requests），規則完全不變。
    排序：期別新到舊 → 週期 → 公司 → 請購單號，前端依 週期＋公司＋期別 分組。
    """
    from app.services.cycle_purchase_request_service import close_kind_of, is_expired, open_month_of

    rows = (
        db.query(CyclePurchaseRequest).filter(CyclePurchaseRequest.company_code == company_code)
        .filter(
            CyclePurchaseRequest.is_closed == True,  # noqa: E712
            CyclePurchaseRequest.is_summarized == False,  # noqa: E712
        )
        .all()
    )
    cycle_names = {c.id: c.cycle_name for c in db.query(CyclePurchaseCycle).all()}
    dept_names = {d.id: d.dept_name for d in db.query(CyclePurchaseDepartment).all()}
    result = []
    for r in rows:
        filled = (
            db.query(func.count(CyclePurchaseRequestItem.id))
            .filter(
                CyclePurchaseRequestItem.request_id == r.id,
                CyclePurchaseRequestItem.request_qty > 0,
            )
            .scalar()
        ) or 0
        result.append({
            "id": r.id,
            "request_no": r.request_no,
            "cycle_id": r.cycle_id,
            "cycle_name": cycle_names.get(r.cycle_id),
            "company": r.company,
            "period_label": r.period_label,
            "department_id": r.department_id,
            "department_name": dept_names.get(r.department_id),
            "closed_by_name": r.closed_by_name,
            "closed_at": r.closed_at,
            "close_kind": close_kind_of(r),
            "filled_item_count": int(filled),
            "total_amount": r.total_amount,
            "unsummarized_at": r.unsummarized_at,
            "open_month": open_month_of(r),
            "is_overdue": is_expired(r),
        })
    # 兩段穩定排序：先排次要鍵，再依期別新到舊
    result.sort(key=lambda x: (x["cycle_name"] or "", x["company"] or "", x["request_no"] or ""))
    result.sort(key=lambda x: x["period_label"] or "", reverse=True)
    return result


def list_excluded_requests(db: Session, cycle_id: int, company: str, year_month: str) -> list[dict]:
    """「產生彙整」視窗用（2026-09-25，0924 會議第 7 項）：這個範圍內**已經彙整**、
    所以不會出現在可勾選清單的請購單，含是否已拋轉 Ragic。

    會議上第一次用的人「選不到請購單」卻不知道為什麼——那些單其實早就彙整／拋轉了。
    這支只負責「讓人看得到它們在哪、為什麼不在清單裡」，不改任何規則。
    """
    from app.services.cycle_purchase_request_service import _pushed_keys, flow_status_of

    rows = (
        db.query(CyclePurchaseRequest)
        .filter(
            CyclePurchaseRequest.cycle_id == cycle_id,
            CyclePurchaseRequest.company_code == company,
            CyclePurchaseRequest.period_label == (year_month or "").strip(),
            CyclePurchaseRequest.is_summarized == True,  # noqa: E712
        )
        .order_by(CyclePurchaseRequest.request_no)
        .all()
    )
    pushed_keys = _pushed_keys(db)
    dept_names = {d.id: d.dept_name for d in db.query(CyclePurchaseDepartment).all()}
    return [
        {
            "id": r.id,
            "request_no": r.request_no,
            "department_name": dept_names.get(r.department_id),
            "summary_batch_no": r.summary_batch_no,
            "flow_status": flow_status_of(r, pushed_keys),
        }
        for r in rows
    ]


def list_eligible_requests(db: Session, cycle_id: int, company: str, year_month: str):
    """「彙整單」畫面用：列出某週期＋公司下，期別（period_label）等於 year_month
    （YYYY-MM）、還沒被彙整過（is_summarized=False）的請購單，供使用者勾選要納入
    這次彙整的範圍。
    2026-07-17：判斷條件從「status == approved」改成「is_closed == True」，
    月份篩選也從「approved_at 換算年月」改成直接比對 period_label（見本檔
    開頭第三次調整說明）。

    2026-08-09（Samuel 回報「退回後重新開啟請購單，產生彙整就看不到那張單了」）：
    **不再直接把未關閉的單濾掉**，改成一併列出並標記 `can_summarize=False` ＋
    `block_reason`。原本的空清單訊息（「這個範圍內沒有已關閉、尚未被彙整過的
    請購單」）完全沒告訴使用者「那張單就在那裡，只差一個關閉動作」，症狀與
    退回清單先前的問題一模一樣——**單子憑空消失，使用者以為系統壞了**。

    ⚠️ 規則本身沒有放寬：`generate_summary_from_requests()` 仍然只接受
    `is_closed=True` 的單。「關閉＝數量定案」是彙整的前提，若允許彙整開放中的
    單，之後有人再去改請購數量，彙整單的數字就默默錯了而且無從察覺。
    這裡改的只是**看不看得見**，不是能不能彙整。
    """
    year_month = (year_month or "").strip()
    if not year_month:
        raise SummaryServiceError("月份不能是空白")

    from app.services.cycle_purchase_request_service import is_expired, open_month_of

    rows = (
        db.query(CyclePurchaseRequest)
        .filter(
            CyclePurchaseRequest.cycle_id == cycle_id,
            CyclePurchaseRequest.company_code == company,
            CyclePurchaseRequest.is_summarized == False,  # noqa: E712
            CyclePurchaseRequest.period_label == year_month,
        )
        # 可彙整的（已關閉）排前面，未關閉的排後面；同組內依關閉時間
        .order_by(CyclePurchaseRequest.is_closed.desc(), CyclePurchaseRequest.closed_at.nullslast())
        .all()
    )

    result = []
    for r in rows:
        dept = db.query(CyclePurchaseDepartment).filter(CyclePurchaseDepartment.id == r.department_id).first()
        result.append({
            "id": r.id,
            "request_no": r.request_no,
            "department_id": r.department_id,
            "department_name": dept.dept_name if dept else None,
            "submitted_by_name": r.submitted_by_name,
            "closed_by_name": r.closed_by_name,
            "closed_at": r.closed_at,
            "total_amount": r.total_amount,
            "is_closed": bool(r.is_closed),
            # 2026-09-25：逾期期別也列出來但不能勾（逾期，不可拋）
            "can_summarize": bool(r.is_closed) and not is_expired(r),
            "block_reason": (
                f"{OVERDUE_LABEL}（{open_month_of(r)} 開單，開單當月有效）"
                if is_expired(r)
                else (None if r.is_closed else "尚未關閉（關閉後數量才算定案，才能彙整）")
            ),
            # 曾被退回過的軌跡：讓買家知道「這張是退回來的，內容可能被改過」
            "unsummarized_at": r.unsummarized_at,
            "unsummarize_reason": r.unsummarize_reason,
        })
    return result


def generate_summary_from_requests(db: Session, request_ids: list[int]) -> list[CyclePurchaseSummary]:
    """把使用者勾選的這些請購單（必須都已關閉 is_closed=True 且尚未被彙整過）
    彙整成彙整列。period_label 由系統從這些請購單本身的 period_label 讀出來
    （YYYY-MM），不是「產生當下」的日期。"""
    request_ids = list(dict.fromkeys(request_ids or []))  # 去重，保留順序
    if not request_ids:
        raise SummaryServiceError("請至少勾選一張請購單")

    requests = (
        db.query(CyclePurchaseRequest)
        .filter(CyclePurchaseRequest.id.in_(request_ids))
        .all()
    )
    found_ids = {r.id for r in requests}
    missing = set(request_ids) - found_ids
    if missing:
        raise SummaryServiceError(f"找不到請購單：{sorted(missing)}")

    not_closed = [r.request_no for r in requests if not r.is_closed]
    if not_closed:
        raise SummaryServiceError(f"這些請購單還沒關閉，不能彙整：{', '.join(not_closed)}")

    already_summarized = [r.request_no for r in requests if r.is_summarized]
    if already_summarized:
        raise SummaryServiceError(
            f"這些請購單已經被彙整過，不能重複勾選（避免重複計入數量）：{', '.join(already_summarized)}"
        )

    cycle_ids = {r.cycle_id for r in requests}
    companies = {r.company for r in requests}
    if len(cycle_ids) > 1 or len(companies) > 1:
        raise SummaryServiceError("勾選的請購單必須屬於同一個週期＋同一家公司，不能混選")
    cycle_id = cycle_ids.pop()
    company = companies.pop()

    cycle = db.query(CyclePurchaseCycle).filter(CyclePurchaseCycle.id == cycle_id).first()
    if not cycle:
        raise SummaryServiceError("週期設定不存在")

    period_label = _period_label_from_requests(requests)

    from app.services.cycle_purchase_request_service import is_expired, pushed_department_ids

    expired = sorted(r.request_no for r in requests if is_expired(r))
    if expired:
        raise SummaryServiceError(
            f"{OVERDUE_LABEL}：{'、'.join(expired)} 的開單月份已過。請購單開單當月有效。"
        )
    dept_ids = {r.department_id for r in requests}
    if dept_ids & pushed_department_ids(db, cycle_id, period_label):
        raise SummaryServiceError(
            f"預算期別 {period_label} 勾選的部門已經拋轉過 Ragic，同一預算期別只拋一次；"
            "要重拋請先「取消拋轉」。"
        )
    # 上個月彙整了但沒拋轉的量還留在草稿彙整列裡，直接累加會一起被拋出去
    stale = sorted(
        r.request_no
        for r in _summarized_requests(
            db, cycle_id, period_label, require_company_code(db, company), dept_ids
        )
        if is_expired(r)
    )
    if stale:
        raise SummaryServiceError(
            f"預算期別 {period_label} 還有過期未拋轉的彙整（{'、'.join(stale)}），"
            "請先到彙整單按「退回請購單」退回這幾張，再重新彙整。"
        )

    items = (
        db.query(CyclePurchaseRequestItem)
        .filter(CyclePurchaseRequestItem.request_id.in_(request_ids))
        .all()
    )
    request_by_id = {r.id: r for r in requests}

    # 分組 key：公司＋料號＋部門（部門來自請購單本身）。
    demand_by_key: dict[tuple[str, int, Optional[int]], int] = {}
    for item in items:
        req = request_by_id[item.request_id]
        key = (req.company, item.item_id, req.department_id)
        demand_by_key[key] = demand_by_key.get(key, 0) + (item.request_qty or 0)

    result = []
    for (company_, item_id, department_id), demand_qty in demand_by_key.items():
        if demand_qty <= 0:
            continue

        # 只找狀態還是 draft 的既有列來累加；已經轉單鎖定（converted）的列
        # 不能再動，這種情況另外新增一筆同 key 的新列承接這次新增的量
        # （見本檔開頭 2026-07-16 第二次調整說明）。
        existing = (
            db.query(CyclePurchaseSummary)
            .filter(
                CyclePurchaseSummary.cycle_id == cycle_id,
                CyclePurchaseSummary.period_label == period_label,
                CyclePurchaseSummary.company_code == require_company_code(db, company_),
                CyclePurchaseSummary.item_id == item_id,
                CyclePurchaseSummary.department_id == department_id,
                CyclePurchaseSummary.status == "draft",
            )
            .first()
        )
        if existing:
            _item_for_vendor = db.query(CyclePurchaseItem).filter(CyclePurchaseItem.id == item_id).first()
            if _item_for_vendor and _item_for_vendor.default_vendor_id:
                existing.vendor_id = _item_for_vendor.default_vendor_id
            existing.demand_qty = (existing.demand_qty or 0) + demand_qty
            # 調整量若還沒被人工改過（等於舊的需求量），跟著累加；
            # 若已經被人工調整過（不等於舊需求量），保留人工調整的結果，
            # 不覆蓋掉買家已經做的決定。
            if existing.adjusted_qty == (existing.demand_qty - demand_qty):
                existing.adjusted_qty = existing.demand_qty
            db.flush()
            result.append(existing)
            continue

        item_obj = db.query(CyclePurchaseItem).filter(CyclePurchaseItem.id == item_id).first()
        if not item_obj:
            continue

        # 2026-08-18：補上 department_id 條件。料號對照表的唯一鍵已放寬成
        # (item_id, company, department_id)（見 models/cycle_purchase_item.py），
        # 同一家公司底下同一個料號可以有多筆 mapping（春大直文具用品各部門
        # 各一筆）。只用 (item_id, company) 取 .first() 會隨機拿到其中一個
        # 部門的單價與供應商，彙整單金額會無聲地錯掉。
        # 這裡的 department_id 就是彙整 key 的第三段，本來就在手上。
        mapping = (
            db.query(CyclePurchaseItemMapping)
            .filter(
                CyclePurchaseItemMapping.item_id == item_id,
                CyclePurchaseItemMapping.company_code == require_company_code(db, company_),
                CyclePurchaseItemMapping.department_id == department_id,
            )
            .first()
        )
        if mapping is None:
            # 部門對不到就退回「同公司任一筆」，維持舊行為當保底——彙整單
            # 產不出來比單價抓錯更難處理，但這是次佳解，不是預期路徑。
            # 一定要 order_by：沒有排序時 SQLite 的回傳順序不保證，同一張單
            # 重跑兩次可能拿到不同部門的單價，事後對不出來源。
            mapping = (
                db.query(CyclePurchaseItemMapping)
                .filter(
                    CyclePurchaseItemMapping.item_id == item_id,
                    CyclePurchaseItemMapping.company_code == require_company_code(db, company_),
                )
                .order_by(CyclePurchaseItemMapping.id)
                .first()
            )

        summary = CyclePurchaseSummary(
            cycle_id=cycle_id,
            period_label=period_label,
            company=company_,
            company_code=require_company_code(db, company_),
            item_id=item_id,
            department_id=department_id,
            item_mapping_id=mapping.id if mapping else None,
            # 2026-12-07：供應商先用料號主檔的預設供應商（default_vendor_id），沒有設定時才退回對照表的叫貨供應商。
            # 彙整列若已存在且仍是草稿，之後再累加時也會同步更新供應商。
            vendor_id=(item_obj.default_vendor_id or (mapping.vendor_id if mapping else None)),
            item_code=item_obj.item_code,
            item_name=item_obj.item_name,
            unit=item_obj.unit,
            unit_price=mapping.original_unit_price if mapping else item_obj.unit_price,
            demand_qty=demand_qty,
            adjusted_qty=demand_qty,
            adjust_reason=None,
            status="draft",
        )
        db.add(summary)
        db.flush()
        result.append(summary)

    batch_no = _next_summary_generate_batch_no(db, cycle_id, company, period_label)
    now = datetime.now()
    for req in requests:
        req.is_summarized = True
        req.summary_batch_no = batch_no
        req.summarized_at = now
    db.flush()

    for r in result:
        _attach_summary_display_fields(db, r)
    return result


# ═══════════════════════════════════════════════════════════════════════════
# 退回請購單（2026-08-09 第四次調整，見本檔開頭說明）
# ═══════════════════════════════════════════════════════════════════════════

def list_summarized_requests(db: Session, cycle_id: int, company: str, year_month: str):
    """「退回請購單」畫面用：列出某週期＋公司下，期別（period_label）等於
    year_month 的**已彙整**（is_summarized=True）請購單。是
    list_eligible_requests() 的鏡像清單（那邊列 is_summarized=False）。

    這裡刻意**不**先幫使用者過濾掉「已轉採購單／已拋轉 Ragic 所以退不了」的
    單，而是每一列都回一個 `can_unsummarize` + `block_reason`，讓使用者在畫面
    上看得到「這張為什麼退不了」，而不是單子憑空消失、以為是系統漏抓。"""
    year_month = (year_month or "").strip()
    if not year_month:
        raise SummaryServiceError("月份不能是空白")

    rows = (
        db.query(CyclePurchaseRequest)
        .filter(
            CyclePurchaseRequest.cycle_id == cycle_id,
            CyclePurchaseRequest.company_code == company,
            CyclePurchaseRequest.is_summarized == True,  # noqa: E712
            CyclePurchaseRequest.period_label == year_month,
        )
        .order_by(CyclePurchaseRequest.summarized_at.nullslast())
        .all()
    )

    result = []
    for r in rows:
        dept = db.query(CyclePurchaseDepartment).filter(CyclePurchaseDepartment.id == r.department_id).first()
        block_reason = _unsummarize_block_reason(db, r)
        result.append({
            "id": r.id,
            "request_no": r.request_no,
            "department_id": r.department_id,
            "department_name": dept.dept_name if dept else None,
            "submitted_by_name": r.submitted_by_name,
            "closed_by_name": r.closed_by_name,
            "closed_at": r.closed_at,
            "total_amount": r.total_amount,
            "summary_batch_no": r.summary_batch_no,
            "summarized_at": r.summarized_at,
            "can_unsummarize": block_reason is None,
            "block_reason": block_reason,
        })
    return result


def _request_item_ids(db: Session, request_id: int) -> set[int]:
    return {
        i.item_id
        for i in db.query(CyclePurchaseRequestItem)
                   .filter(CyclePurchaseRequestItem.request_id == request_id).all()
        if i.item_id
    }


def _affected_summary_rows(db: Session, req: CyclePurchaseRequest) -> list[CyclePurchaseSummary]:
    """這張請購單的量可能落在哪些彙整列上：同一週期＋期別＋公司＋**這張單的
    部門**，且料號出現在這張單明細裡的所有彙整列（含已鎖定的，擋下條件要看）。"""
    item_ids = _request_item_ids(db, req.id)
    if not item_ids:
        return []
    return (
        db.query(CyclePurchaseSummary)
        .filter(
            CyclePurchaseSummary.cycle_id == req.cycle_id,
            CyclePurchaseSummary.period_label == req.period_label,
            CyclePurchaseSummary.company_code == req.company_code,
            CyclePurchaseSummary.department_id == req.department_id,
            CyclePurchaseSummary.item_id.in_(item_ids),
        )
        .all()
    )


def _unsummarize_block_reason(db: Session, req: CyclePurchaseRequest) -> Optional[str]:
    """回傳這張請購單「不能退回」的原因（可以退就回 None）。三個擋下條件見
    本檔開頭第四次調整說明。清單顯示與實際執行共用同一支，避免兩邊判斷不一致。"""
    if not req.is_summarized:
        return "目前不是已彙整狀態"
    if not req.is_closed:
        return "請購單已重新開啟（未關閉），請先重新關閉再退回"

    affected = _affected_summary_rows(db, req)

    locked = [r for r in affected if r.status != "draft" or r.po_id]
    if locked:
        po_ids = {r.po_id for r in locked if r.po_id}
        po_nos = sorted({
            po.po_no
            for po in db.query(CyclePurchasePO).filter(CyclePurchasePO.id.in_(po_ids or [-1])).all()
        })
        codes = sorted({r.item_code for r in locked})
        return (
            f"已轉採購單（{'、'.join(po_nos) if po_nos else '單號未知'}），"
            f"涉及料號：{'、'.join(codes)}"
        )

    pushed = [r for r in affected if r.ragic_pushed]
    if pushed:
        batches = sorted({r.ragic_push_batch_no for r in pushed if r.ragic_push_batch_no})
        return f"彙整列已拋轉 Ragic（批次 {'、'.join(batches) or '—'}）"

    # 同一個 key（料號＋部門）理論上最多只會有一列 draft（見
    # generate_summary_from_requests 的累加邏輯），多於一列代表資料異常，
    # 這時重算會不知道該把量寫到哪一列，直接擋下請人工處理。
    draft_count: dict[int, int] = {}
    for r in affected:
        if r.status == "draft":
            draft_count[r.item_id] = draft_count.get(r.item_id, 0) + 1
    dup = [str(k) for k, v in draft_count.items() if v > 1]
    if dup:
        return f"資料異常：料號 id {'、'.join(dup)} 在本期同一部門有多筆草稿彙整列，請先人工處理"

    return None


def unsummarize_request(db: Session, request_id: int, reason: str, user) -> dict:
    """把單一一張已彙整的請購單退回到未彙整狀態，並重算受影響的 draft 彙整列。
    重算邏輯與擋下條件見本檔開頭第四次調整說明。整筆動作是 all-or-nothing：
    只要有一個擋下條件成立就直接拋錯，不會做「退一半」。"""
    reason = (reason or "").strip()
    if not reason:
        raise SummaryServiceError("請填寫退回原因")

    req = db.query(CyclePurchaseRequest).filter(CyclePurchaseRequest.id == request_id).first()
    if not req:
        raise SummaryServiceError("請購單不存在")

    block = _unsummarize_block_reason(db, req)
    if block:
        raise SummaryServiceError(f"請購單 {req.request_no} 不能退回：{block}")

    affected = _affected_summary_rows(db, req)
    item_ids = _request_item_ids(db, req.id)
    old_batch_no = req.summary_batch_no

    # 先把這張單標記為未彙整，重算才會自動把它排除在外
    now = datetime.now()
    req.is_summarized = False
    req.summary_batch_no = None
    req.summarized_at = None
    req.unsummarized_by_user_id = getattr(user, "id", None)
    req.unsummarized_by_name = getattr(user, "full_name", None)
    req.unsummarized_at = now
    req.unsummarize_reason = reason
    db.flush()

    # 重算：同一週期＋期別＋公司＋部門，仍為 is_summarized=True 的請購單，
    # 依料號加總（這張單已經被改成 False，所以自然被排除）
    remaining_rows = (
        db.query(CyclePurchaseRequestItem.item_id, func.sum(CyclePurchaseRequestItem.request_qty))
        .join(CyclePurchaseRequest, CyclePurchaseRequest.id == CyclePurchaseRequestItem.request_id)
        .filter(
            CyclePurchaseRequest.cycle_id == req.cycle_id,
            CyclePurchaseRequest.period_label == req.period_label,
            CyclePurchaseRequest.company_code == req.company_code,
            CyclePurchaseRequest.department_id == req.department_id,
            CyclePurchaseRequest.is_summarized == True,  # noqa: E712
            CyclePurchaseRequestItem.item_id.in_(item_ids or [-1]),
        )
        .group_by(CyclePurchaseRequestItem.item_id)
        .all()
    )
    remaining_by_item = {item_id: int(qty or 0) for item_id, qty in remaining_rows}

    updated: list[CyclePurchaseSummary] = []
    deleted_ids: list[int] = []
    warnings: list[str] = []
    changes: list[str] = []

    for row in affected:
        if row.status != "draft":   # 已被擋下條件排除，這裡純防禦
            continue
        old_demand = row.demand_qty or 0
        new_demand = remaining_by_item.get(row.item_id, 0)
        if new_demand == old_demand:
            continue

        # 「人工調整過」＝調整量不等於重算前的需求量（與 generate_summary_from_requests
        # 判斷是否要跟著累加用的是同一個定義，兩邊保持一致）
        manually_adjusted = (row.adjusted_qty or 0) != old_demand

        if new_demand <= 0 and not manually_adjusted:
            deleted_ids.append(row.id)
            changes.append(f"{row.item_code} 需求量 {old_demand}→0（刪除彙整列）")
            db.delete(row)
            continue

        row.demand_qty = new_demand
        if manually_adjusted:
            warnings.append(
                f"{row.item_code} {row.item_name}：需求量已由 {old_demand} 重算為 {new_demand}，"
                f"但調整量 {row.adjusted_qty} 是人工設定過的，已保留未變動，請確認是否仍適用"
            )
        else:
            row.adjusted_qty = new_demand
        changes.append(f"{row.item_code} 需求量 {old_demand}→{new_demand}")
        updated.append(row)

    db.flush()

    record_audit(
        db,
        document_type="request",
        company_code=req.company_code,
        document_id=req.id,
        document_no=req.request_no,
        event_type="unsummarize",
        description=(
            f"從彙整單退回請購單（{req.period_label}／{req.company}）：{reason}"
            + (f"；受影響彙整列 {len(updated)} 筆更新、{len(deleted_ids)} 筆刪除" if (updated or deleted_ids)
               else "；沒有彙整列需要調整")
        ),
        operator_user_id=getattr(user, "id", None),
        operator_name=getattr(user, "full_name", None),
        old_value=f"is_summarized=True，彙整批次 {old_batch_no or '—'}",
        new_value="is_summarized=False；" + ("、".join(changes) if changes else "彙整列無異動"),
    )
    db.flush()

    for r in updated:
        _attach_summary_display_fields(db, r)

    return {
        "request_id": req.id,
        "request_no": req.request_no,
        "period_label": req.period_label,
        "company": req.company,
        "previous_summary_batch_no": old_batch_no,
        "updated_summaries": updated,
        "deleted_summary_ids": deleted_ids,
        "warnings": warnings,
        "message": (
            f"已將請購單 {req.request_no} 退回未彙整狀態"
            f"（彙整列更新 {len(updated)} 筆、刪除 {len(deleted_ids)} 筆）"
        ),
        # 2026-08-09：Samuel 退回後把請購單重新開啟去改內容，改完卻發現「產生彙整」
        # 看不到那張單——因為開放中的單不能彙整，要先關閉。流程本身沒錯，但沒有
        # 任何地方講過這件事，所以在退回成功的當下就把下一步講清楚。
        "next_step": (
            "這張單現在是「已關閉、未彙整」，可以直接在「產生彙整」重新勾選。\n"
            "若要先修改內容，請到請購單頁面「重新開啟」——"
            "改完記得再關閉一次，開放中的請購單不能彙整"
            "（未關閉的單仍會出現在「產生彙整」清單裡，可以直接按該列的「關閉並納入」）。"
        ),
    }


# ═══════════════════════════════════════════════════════════════════════════
# 彙整單查詢 / 調整
# ═══════════════════════════════════════════════════════════════════════════

def list_summary(
    db: Session,
    cycle_id: Optional[int] = None,
    period_label: Optional[str] = None,
    company: Optional[str] = None,
    vendor_id: Optional[int] = None,
    status: Optional[str] = None,
    department_id: Optional[int] = None,
):
    query = db.query(CyclePurchaseSummary)
    if cycle_id is not None:
        query = query.filter(CyclePurchaseSummary.cycle_id == cycle_id)
    if period_label:
        query = query.filter(CyclePurchaseSummary.period_label == period_label)
    if company:
        query = query.filter(CyclePurchaseSummary.company_code == company)
    if vendor_id is not None:
        query = query.filter(CyclePurchaseSummary.vendor_id == vendor_id)
    if status:
        query = query.filter(CyclePurchaseSummary.status == status)
    if department_id is not None:
        query = query.filter(CyclePurchaseSummary.department_id == department_id)
    rows = query.order_by(CyclePurchaseSummary.company, CyclePurchaseSummary.item_code).all()
    for r in rows:
        _attach_summary_display_fields(db, r)
    return rows


def get_summary(db: Session, summary_id: int) -> Optional[CyclePurchaseSummary]:
    row = db.query(CyclePurchaseSummary).filter(CyclePurchaseSummary.id == summary_id).first()
    if row:
        _attach_summary_display_fields(db, row)
    return row


def update_summary_item(db: Session, summary_id: int, payload) -> Optional[CyclePurchaseSummary]:
    row = db.query(CyclePurchaseSummary).filter(CyclePurchaseSummary.id == summary_id).first()
    if not row:
        return None
    if row.status != "draft":
        raise SummaryServiceError("只有草稿狀態的彙整列可以調整（已轉採購單的列不能再改）")

    data = payload.model_dump(exclude_unset=True)
    new_adjusted = data.get("adjusted_qty", row.adjusted_qty)
    new_reason = data.get("adjust_reason", row.adjust_reason)
    if (new_adjusted or 0) != row.demand_qty and not (new_reason and new_reason.strip()):
        raise SummaryServiceError("調整量與需求總量不同時，必須填寫調整原因")

    if "adjusted_qty" in data:
        row.adjusted_qty = data["adjusted_qty"] or 0
    if "adjust_reason" in data:
        row.adjust_reason = data["adjust_reason"]
    db.flush()
    return _attach_summary_display_fields(db, row)


def list_ragic_pushed_documents(
    db: Session,
    start: Optional[date] = None,
    end: Optional[date] = None,
    cycle_id: Optional[int] = None,
    company: Optional[str] = None,
):
    """「已彙整 Ragic 請購單」TAB 用：把已拋轉的彙整列還原成**一張張 Ragic 單據**。

    2026-09-16 新增。與畫面上其他清單的差別：其他清單一列＝一個彙整列（料號×部門），
    這裡**一列＝一張 Ragic 單據**，因為使用者要問的是「我推了哪些單到 Ragic」。

    分組鍵＝`(ragic_push_batch_no, vendor_id, ragic_record_id)`。三段都需要：

      · `ragic_record_id` 單獨用不行——2026-09-15 之前 stub 時期的資料它是共用的
        假值（`STUB-<batch_no>`），會把不同廠商併成一列。
      · 只用「批次號＋廠商」也不行——2026-09-18 起拆單加了部門（Ragic 請購單
        主表的「部門」是必填單選），**同一批次同一家廠商會有多張 Ragic 單**，
        併成一列的話只會顯示其中一張的單號與連結，另外幾張就消失了。
      · 加上 `ragic_record_id` 剛好兩邊都對：舊資料（一廠商一張）它本來就唯一，
        分組結果與改版前完全相同；新資料每個部門一張、id 不同，自然拆得開。
        刻意**不用 department_id** 當鍵，那會把舊的跨部門單據錯誤地拆成好幾列。

    日期篩選打在 `ragic_pushed_at`（拋轉時間），不是期別——使用者問的是
    「這段時間我推了什麼」，跟彙整期別是兩回事（8 月的期別可能 9 月才推）。
    start／end 都是日期（含當天），None 代表不限。
    """
    query = db.query(CyclePurchaseSummary).filter(
        CyclePurchaseSummary.ragic_pushed == True,  # noqa: E712
    )
    if start:
        query = query.filter(CyclePurchaseSummary.ragic_pushed_at >= datetime.combine(start, time.min))
    if end:
        # 含當天：用 < 隔天 00:00，不要用 <= end 23:59:59（會漏掉最後一秒，
        # 而且 PG 的 timestamp 精度到微秒）
        query = query.filter(
            CyclePurchaseSummary.ragic_pushed_at < datetime.combine(end, time.min) + timedelta(days=1)
        )
    if cycle_id:
        query = query.filter(CyclePurchaseSummary.cycle_id == cycle_id)
    if company:
        query = query.filter(CyclePurchaseSummary.company_code == company)

    rows = query.all()
    for r in rows:
        _attach_summary_display_fields(db, r)

    docs: dict[tuple, dict] = {}
    for r in rows:
        # 2026-09-28 起一張 Ragic 單含多家廠商 → 分組鍵拿掉 vendor_id，
        # 否則同一張單會依廠商拆成好幾列、單號重複出現。
        # 例外：stub 時期的假單號（STUB-<batch>）是整批共用，仍要靠廠商分開。
        is_stub_row = bool(r.ragic_record_id and str(r.ragic_record_id).startswith("STUB-"))
        key = (r.ragic_push_batch_no, r.ragic_record_id, r.vendor_id if is_stub_row else None)
        d = docs.setdefault(key, {
            "ragic_push_batch_no": r.ragic_push_batch_no,
            "ragic_record_id": r.ragic_record_id,
            "ragic_record_url": r.ragic_record_url,
            "cycle_id": r.cycle_id,
            "cycle_name": r.cycle_name,
            "period_label": r.period_label,
            "company": r.company,
            "vendor_id": r.vendor_id,
            "vendor_name": r.vendor_name,
            "item_count": 0,
            "total_qty": 0,
            "total_amount": Decimal("0"),
            "pushed_at": r.ragic_pushed_at,
            "department_names": [],
            "_dept_ids": set(),
            "converted_count": 0,
            "is_stub": is_stub_row,
            "_vendor_ids": [],
            "_vendor_names": [],
        })
        if r.vendor_id and r.vendor_id not in d["_vendor_ids"]:
            d["_vendor_ids"].append(r.vendor_id)
        if r.vendor_name and r.vendor_name not in d["_vendor_names"]:
            d["_vendor_names"].append(r.vendor_name)
        d["item_count"] += 1
        d["total_qty"] += (r.adjusted_qty or 0)
        d["total_amount"] += (r.unit_price or Decimal("0")) * (r.adjusted_qty or 0)
        if r.status == "converted":
            d["converted_count"] += 1
        if r.department_name and r.department_name not in d["department_names"]:
            d["department_names"].append(r.department_name)
        if r.department_id:
            d["_dept_ids"].add(r.department_id)

    result = list(docs.values())
    # 2026-09-25（0924 會議第 4 項）：每張 Ragic 單包含哪幾張請購單。
    # 彙整列不記錄來源請購單，用「同週期＋期別＋公司＋部門、目前已彙整」的請購單還原
    # ——彙整粒度就是 公司＋料號＋部門，這個對應是精確的。
    for d in result:
        v_ids = d.pop("_vendor_ids")
        v_names = sorted(d.pop("_vendor_names"))
        d["vendor_id"] = v_ids[0] if len(v_ids) == 1 else None
        d["vendor_name"] = "、".join(v_names) or None
        dept_ids = d.pop("_dept_ids")
        d["request_nos"] = []
        if dept_ids:
            d["request_nos"] = [
                r.request_no for r in db.query(CyclePurchaseRequest.request_no)
                .filter(
                    CyclePurchaseRequest.cycle_id == d["cycle_id"],
                    CyclePurchaseRequest.period_label == d["period_label"],
                    CyclePurchaseRequest.company_code == require_company_code(db, d["company"]),
                    CyclePurchaseRequest.department_id.in_(dept_ids),
                    CyclePurchaseRequest.is_summarized == True,  # noqa: E712
                )
                .order_by(CyclePurchaseRequest.request_no)
                .all()
            ]
    for d in result:
        d["department_names"].sort()
        # 這張單的彙整列是不是都已經轉成採購單了——讓使用者一眼看出流程走到哪
        d["all_converted"] = d["converted_count"] == d["item_count"] and d["item_count"] > 0
    # 最近推的排最前面，這一頁的用途是「我最近推了什麼」
    result.sort(key=lambda d: (d["pushed_at"] or datetime.min), reverse=True)
    return result


def ragic_pushed_date_range(db: Session, *, company_code: str) -> dict:
    """回傳已拋轉資料的最早／最晚拋轉日，給前端 StandardRangePicker 當 anchor 用。

    ⚠️ CLAUDE.md §8.2：快捷要以**資料最後一天**為基準，不是今天。拋轉是人工動作、
    不是每天都有，用今天當基準的話「本月」很容易框到一段完全沒有資料的區間，
    使用者會以為資料不見了。
    """
    first, last = (
        db.query(
            func.min(CyclePurchaseSummary.ragic_pushed_at),
            func.max(CyclePurchaseSummary.ragic_pushed_at),
        )
        .filter(CyclePurchaseSummary.company_code == company_code)
        .filter(CyclePurchaseSummary.ragic_pushed == True)  # noqa: E712
        .one()
    )
    return {
        "start": first.date().isoformat() if first else None,
        "end": last.date().isoformat() if last else None,
    }


def list_vendor_groups(db: Session, cycle_id: int, period_label: str, company: Optional[str] = None):
    """給「轉採購單」畫面用：某週期＋期別下還沒轉單（draft）的彙整列，依公司＋供應商分組統計。

    ⚠️ 分組仍然是「公司＋供應商」（轉採購單的粒度沒變），但 Ragic 拋轉自
    2026-09-18 起改成依「廠商＋部門」拆單，一組可能對到**多張** Ragic 單，
    所以新增 `ragic_docs` 清單；`ragic_record_id`／`ragic_record_url` 留著只是
    相容欄位（＝其中第一張），畫面要顯示的是 `ragic_docs`。
    """
    query = db.query(CyclePurchaseSummary).filter(
        CyclePurchaseSummary.cycle_id == cycle_id,
        CyclePurchaseSummary.period_label == period_label,
        CyclePurchaseSummary.status == "draft",
    )
    if company:
        query = query.filter(CyclePurchaseSummary.company_code == company)
    rows = query.all()
    # 需要 department_name 來標示「這張 Ragic 單是哪個部門的」（2026-09-18 拆單含部門）
    for r in rows:
        _attach_summary_display_fields(db, r)

    groups: dict[tuple[str, Optional[int]], dict] = {}
    for r in rows:
        key = (r.company, r.vendor_id)
        g = groups.setdefault(
            key,
            {
                "company": r.company,
                "vendor_id": r.vendor_id,
                "vendor_name": None,
                "item_count": 0,
                "total_amount": Decimal("0"),
                "has_missing_vendor": r.vendor_id is None,
                # 2026-09-15 新增：這一組對應到 Ragic 的哪一張單。
                # ⚠️ 2026-09-18 起拆單粒度是「廠商＋部門」，「公司＋廠商」與 Ragic
                #    單據**不再是一對一**（該廠商跨幾個部門就有幾張）。原本「拿該組
                #    第一筆已拋轉的列」的做法會只顯示其中一張、其他張靜默消失，
                #    所以改成收集全部放進 ragic_docs，單一欄位留著給舊畫面相容。
                "ragic_record_id": None,
                "ragic_record_url": None,
                "ragic_push_batch_no": None,
                "ragic_pushed": False,
                "ragic_docs": [],
            },
        )
        g["item_count"] += 1
        g["total_amount"] += (r.unit_price or Decimal("0")) * (r.adjusted_qty or 0)
        if r.ragic_pushed:
            # 用 ragic_record_id 去重：同一張 Ragic 單會對到好幾個彙整列
            if r.ragic_record_id and not any(
                d["ragic_record_id"] == r.ragic_record_id for d in g["ragic_docs"]
            ):
                g["ragic_docs"].append({
                    "ragic_record_id": r.ragic_record_id,
                    "ragic_record_url": r.ragic_record_url,
                    "ragic_push_batch_no": r.ragic_push_batch_no,
                    "department_name": getattr(r, "department_name", None),
                })
            if not g["ragic_record_id"]:
                g["ragic_record_id"] = r.ragic_record_id
                g["ragic_record_url"] = r.ragic_record_url
                g["ragic_push_batch_no"] = r.ragic_push_batch_no
                g["ragic_pushed"] = True

    result = []
    for (company_, vendor_id_), g in groups.items():
        if vendor_id_:
            vendor = db.query(CyclePurchaseVendor).filter(CyclePurchaseVendor.id == vendor_id_).first()
            g["vendor_name"] = vendor.vendor_name if vendor else None
        result.append(g)
    result.sort(key=lambda g: (g["company"], g["vendor_name"] or ""))
    return result


# ═══════════════════════════════════════════════════════════════════════════
# 轉採購單
# ═══════════════════════════════════════════════════════════════════════════

def _next_po_no(db: Session, on_date: date) -> str:
    """2026-09-20：從 COUNT(*)+1 改成最大號+1。

    po_no 是 UNIQUE —— 這個月只要刪過一張採購單，COUNT(*)+1 就會倒退去撞
    還活著的號碼，之後每一次開採購單都必定 500（請購單已經實際踩過，
    見 CHANGELOG [2.10.39]）。
    """
    prefix = f"PO-{on_date.strftime('%Y%m')}-"
    return seq.next_no(db, CyclePurchasePO.po_no, prefix, 4)


def convert_to_po(
    db: Session, cycle_id: int, period_label: str, company: str, vendor_id: int, user
) -> CyclePurchasePO:
    cycle = db.query(CyclePurchaseCycle).filter(CyclePurchaseCycle.id == cycle_id).first()
    if not cycle:
        raise SummaryServiceError("週期設定不存在")
    vendor = db.query(CyclePurchaseVendor).filter(CyclePurchaseVendor.id == vendor_id).first()
    if not vendor:
        raise SummaryServiceError("供應商不存在")

    # 2026-08-09：重複檢查**排除 cancelled**。搭配「採購單退回彙整單」——退回後
    # 舊採購單保留為 cancelled 當軌跡，同一組要能再轉出一張新單。DB 那層的唯一鍵
    # 也一併改成 partial unique index（`WHERE status != 'cancelled'`），只改這裡是
    # 不夠的（實測會撞 `UNIQUE constraint failed: cycle_purchase_pos.cycle_id,
    # period_label, company, vendor_id`），見 models/cycle_purchase_po.py 開頭說明
    # 與 apply_cycle_purchase_po_unique_migration.py。
    existing_po = (
        db.query(CyclePurchasePO)
        .filter(
            CyclePurchasePO.cycle_id == cycle_id,
            CyclePurchasePO.period_label == period_label,
            CyclePurchasePO.company_code == require_company_code(db, company),
            CyclePurchasePO.vendor_id == vendor_id,
            CyclePurchasePO.status != "cancelled",
        )
        .first()
    )
    if existing_po:
        raise SummaryServiceError(
            f"「{cycle.cycle_name}／{period_label}／{company}／{vendor.vendor_name}」"
            f"已經有一張採購單（{existing_po.po_no}），不能重複轉單"
        )

    matched = (
        db.query(CyclePurchaseSummary)
        .filter(
            CyclePurchaseSummary.cycle_id == cycle_id,
            CyclePurchaseSummary.period_label == period_label,
            CyclePurchaseSummary.company_code == require_company_code(db, company),
            CyclePurchaseSummary.vendor_id == vendor_id,
            CyclePurchaseSummary.status == "draft",
        )
        .all()
    )
    if not matched:
        raise SummaryServiceError(
            "沒有符合條件、狀態為草稿的彙整列可以轉單，"
            "請確認週期／期別／公司／供應商是否正確，或是否已經轉過單"
        )

    orderable = [r for r in matched if (r.adjusted_qty or 0) > 0]
    zero_rows = [r for r in matched if not (r.adjusted_qty or 0) > 0]
    if not orderable:
        raise SummaryServiceError("此供應商本期沒有調整量大於 0 的彙整列，不需要轉採購單")

    # 2026-08-18：同料號跨部門的彙整列，轉單時**合併成一行**（與 Samuel 確認）。
    #
    # 背景：彙整列的粒度是 (cycle, period, company, item_id, department_id)，
    # 而 cycle_purchase_po_items 有 UNIQUE(po_id, item_id)。料號對照表唯一鍵在
    # 同日放寬成含 department_id 之後，一支文具可以同時被四個部門請購、產生四列
    # 同料號的彙整列，逐列插入就會撞唯一鍵 → IntegrityError → 500，症狀是
    # 「文具的採購單永遠轉不出來」。在此之前一料號一公司只有一筆對照，
    # 只有一個部門請購得到，所以這個唯一鍵從來沒被觸發過。
    #
    # 選擇合併而非分行的理由：採購單是要給廠商的，同一支文具出現四行一模一樣的
    # 料號沒有意義（po_items 也沒有部門欄位可以區分）。部門別的拆分在彙整單的
    # 「部門別分析」看得到；請款分攤本來就是回頭查請購單算的
    # （見 payment_service._compute_suggested_allocation），不依賴採購明細的部門。
    #
    # 單價不一致時**直接擋下**，不自行挑一個：四筆對照的單價都來自同一列 Excel，
    # 正常情況必然相同；會不同只有人工改過其中一個部門的對照單價，那時候
    # 「系統默默挑一個」會產生一張金額對不起來的採購單，比報錯難處理得多。
    merged: dict[int, list] = {}
    for r in orderable:
        merged.setdefault(r.item_id, []).append(r)
    for item_id_, rows_ in merged.items():
        prices = {r.unit_price for r in rows_}
        if len(prices) > 1:
            raise SummaryServiceError(
                f"料號 {rows_[0].item_code}（{rows_[0].item_name}）有 {len(rows_)} 個部門的"
                f"彙整列要合併成同一行採購明細，但單價不一致（{'、'.join(str(p) for p in prices)}）。"
                f"請先到料號對照表把這幾個部門的單價改成一致，再轉採購單。"
            )

    total_amount = sum((r.unit_price or Decimal("0")) * r.adjusted_qty for r in orderable)

    po = CyclePurchasePO(
        po_no=_next_po_no(db, date.today()),
        cycle_id=cycle_id,
        period_label=period_label,
        company=company,
        company_code=require_company_code(db, company),
        vendor_id=vendor_id,
        buyer_user_id=user.id,
        buyer_name=user.full_name,
        total_amount=total_amount,
        status="draft",
    )
    db.add(po)
    db.flush()

    for item_id_, rows_ in merged.items():
        head = rows_[0]
        qty = sum(r.adjusted_qty or 0 for r in rows_)
        po_item = CyclePurchasePOItem(
            po_id=po.id,
            # summary_id 是 NOT NULL 單一外鍵，合併後只能記其中一筆當代表列。
            # 目前所有讀 summary_id 的地方（請款分攤）只拿它回查
            # cycle/period/company/item_id，不看部門，代表列足夠。
            # 反向追溯完整清單靠 summary.po_id（退回採購單就是走這條）。
            summary_id=head.id,
            item_id=item_id_,
            item_code=head.item_code,
            item_name=head.item_name,
            unit=head.unit,
            unit_price=head.unit_price,
            ordered_qty=qty,
            subtotal=(head.unit_price or Decimal("0")) * qty,
        )
        db.add(po_item)
        for r in rows_:
            r.status = "converted"
            r.po_id = po.id

    for r in zero_rows:
        r.status = "converted"
        r.po_id = po.id

    db.flush()
    return po


# ═══════════════════════════════════════════════════════════════════════════
# 2026-07-16 新增：部門別＋小計 拆解畫面
# ═══════════════════════════════════════════════════════════════════════════

def list_department_breakdown(
    db: Session, cycle_id: int, period_label: str, company: Optional[str] = None,
):
    """匯總請購單畫面用：依「公司＋料號」分組，展開底下各部門別＋小計。
    比照 0715 會議「匯總請購單」設計方向——一張單橫跨多部門，用子表列部門別＋
    部門小計，而不是像舊版一樣把所有部門合併成一行看不出來源。"""
    query = db.query(CyclePurchaseSummary).filter(
        CyclePurchaseSummary.cycle_id == cycle_id,
        CyclePurchaseSummary.period_label == period_label,
    )
    if company:
        query = query.filter(CyclePurchaseSummary.company_code == company)
    rows = query.order_by(CyclePurchaseSummary.company, CyclePurchaseSummary.item_code).all()
    for r in rows:
        _attach_summary_display_fields(db, r)

    groups: dict[tuple[str, int], dict] = {}
    for r in rows:
        key = (r.company, r.item_id)
        g = groups.setdefault(
            key,
            {
                "company": r.company,
                "item_id": r.item_id,
                "item_code": r.item_code,
                "item_name": r.item_name,
                "unit": r.unit,
                "vendor_id": r.vendor_id,
                "vendor_name": r.vendor_name,
                "unit_price": r.unit_price,
                "departments": [],
                "total_adjusted_qty": 0,
                "total_amount": Decimal("0"),
                "has_missing_vendor": r.vendor_id is None,
            },
        )
        subtotal = (r.unit_price or Decimal("0")) * (r.adjusted_qty or 0)
        g["departments"].append({
            "summary_id": r.id,
            "department_id": r.department_id,
            "department_name": r.department_name or "（歷史資料，未拆分部門）",
            "demand_qty": r.demand_qty,
            "adjusted_qty": r.adjusted_qty,
            "subtotal": subtotal,
            "status": r.status,
        })
        g["total_adjusted_qty"] += (r.adjusted_qty or 0)
        g["total_amount"] += subtotal

    result = list(groups.values())
    result.sort(key=lambda g: (g["company"], g["item_code"]))
    return result


# ═══════════════════════════════════════════════════════════════════════════
# 2026-07-16 新增：拋轉 Ragic「匯總請購單」
# ═══════════════════════════════════════════════════════════════════════════

def _next_ragic_push_batch_no(db: Session, company: str, period_label: str) -> str:
    """產生拋轉批次號。

    ⚠️ 流水號**從稽核紀錄取，不是從彙整表取**（2026-08-09 修正）。
    原本是數 `cycle_purchase_summary.ragic_push_batch_no` 的相異值，但新增
    「取消拋轉」之後那個欄位會被清成 NULL，計數就退回 0，重推會拿到**跟上一次
    一模一樣的批次號**——稽核上兩次拋轉的 document_no 相同，完全分不出來
    （實測重現：CPSUM-202608-日曜天地-0001 → 取消 → 重推仍是 0001）。

    稽核紀錄是 append-only、永遠不會被清掉（見 models/cycle_purchase_audit.py），
    所以拿它當號碼來源才不會倒退。
    """
    prefix = f"CPSUM-{period_label.replace('-', '')}-{company}-"
    # 2026-09-20：連「計數」本身也拿掉，改成看既有號碼的最大流水號。
    # 2026-08-09 換成數稽核紀錄只解決了「來源會被清空」，沒有解決「用數量當號碼」
    # —— 稽核紀錄若有任何一筆對不上（補寫、搬移），計數一樣會倒退撞號。
    used = seq.max_suffix(
        db, CyclePurchaseAuditLog.document_no, prefix,
        CyclePurchaseAuditLog.event_type == "ragic_push",
    )
    # 防呆：萬一稽核被清過（理論上不會），仍不可與目前彙整表上還在用的號碼相撞
    in_use = seq.max_suffix(db, CyclePurchaseSummary.ragic_push_batch_no, prefix)
    return f"{prefix}{max(used, in_use) + 1:04d}"


def push_summary_to_ragic(
    db: Session, cycle_id: int, period_label: str, company: str, user=None,
    resolve_user_names=None,
):
    """把某週期＋期別＋公司範圍內的彙整列，**依廠商＋部門拆成多張**請購單寫進 Ragic。

    2026-09-18 改版（Samuel 裁示）：拋轉目標從 sheet 57「週採採購單」改成
    **sheet 58「★週採請購單」**——彙整單的下一步是請購單、由 Ragic 內建簽核流程
    簽核，先前指到採購單是下錯任務。sheet 57 自此停用。

    | 項目 | 2026-09-15 版 | 現在（2026-09-18） |
    |------|---------------|-------------------|
    | Ragic 端 | sheet 57「週採採購單」 | **sheet 58「★週採請購單」**（樂群比價式請購單的複製） |
    | 拆單 | 公司＋期別＋廠商 | **再加一層部門**（主表「部門」是必填單選，一張單只放得下一個） |
    | 部門 | 主表改名成「期別」自由文字 | **子表逐列**送部門名稱（2026-09-20 起；主表退化成表頭固定值） |
    | 會科 | 沒有 | **子表逐列**送會計課目（來源：料號對照表 公司＋部門＋料號） |
    | 會科 | 沒這個欄位 | 必填單選，固定送 `RAGIC_CP_SUMMARY_ACCOUNT_CODE`（雜項購置） |
    | 廠商 | 子表「擬定廠商」（2026-11-13 起不送，採購在 Ragic 手動選）｜子表「勾選=Yes」照送 |
    | 請購人 | 沒這個欄位 | 必填，送該部門的承辦人姓名（查不到退回申請人） |

    不變的部分：同一次動作的所有單共用一個 `batch_no`、各自拿到不同的 Ragic 編號
    （樂管購20260900001…）並寫回各自那幾列的 `ragic_record_id`；已推的逐列略過；
    推不了的列列進 `not_pushed` 而不是默默消失；金額一律由 Ragic 公式算。

    Returns:
        {
          "batch_no", "pushed_count",
          "documents": [{vendor_id, vendor_name, department_id, department_name,
                         ragic_no, ragic_record_id, ragic_record_url, line_count}],
          "not_pushed": [{summary_id, item_code, item_name, department_name, reason}],
          "failed": [{vendor_name, department_name, error}],
          "already_pushed_count", "is_stub", "message",
        }

    Args:
        resolve_user_names: callable(set[str]) -> dict[str, str]，把部門承辦人的
            portal.db user id 換成姓名。本檔維持只碰 cycle-purchase.db，跨庫查詢
            由 router 傳進來（見 routers/cycle_purchase_summary.push_to_ragic）。
            不傳的話「請購人」一律退回 RAGIC_CP_SUMMARY_APPLICANT。

    Raises:
        SummaryServiceError: 範圍內沒有彙整列／全部都已拋轉／沒有任何一列推得出去／
            所有廠商都推失敗。部分成功不會 raise，失敗的放在 `failed` 裡回傳。
    """
    cycle = db.query(CyclePurchaseCycle).filter(CyclePurchaseCycle.id == cycle_id).first()
    if not cycle:
        raise SummaryServiceError("週期設定不存在")

    rows = (
        db.query(CyclePurchaseSummary)
        .filter(
            CyclePurchaseSummary.cycle_id == cycle_id,
            CyclePurchaseSummary.period_label == period_label,
            CyclePurchaseSummary.company_code == require_company_code(db, company),
        )
        .all()
    )
    if not rows:
        raise SummaryServiceError("這個週期＋期別＋公司範圍內沒有彙整列，沒有東西可以拋轉")
    # 2026-09-25（0924 會議第 8 項）：逾期期別不能拋。已拋過的另有更明確的訊息，
    # 所以只在「還有沒拋的列」時才用這個理由擋。
    if _rows_overdue(db, rows):
        raise SummaryServiceError(
            f"預算期別「{period_label}」的彙整{OVERDUE_LABEL}：請購單開單當月有效，開單月份已過。"
            f"這些彙整列會留在畫面上供查閱，但不會再送進 Ragic。"
        )

    for r in rows:
        _attach_summary_display_fields(db, r)

    # ── ① 已拋轉過的列：本次直接略過，不擋整批 ────────────────────────────
    # 2026-09-15 改版：舊版只要範圍內有任何一列 ragic_pushed 就整批拒絕，要求先
    # 「取消拋轉」。改成依廠商拆單之後這個行為會出事——A 廠商推成功、B 廠商失敗，
    # 使用者為了重推 B 必須先取消 A，而 A 在 Ragic 已經是一張真單據，取消只是清掉
    # Portal 的標記，Ragic 那張會變孤兒。所以改成「逐列判斷」：已推的略過並列出來，
    # 沒推的照推。要真的重推某一張，仍然是先 cancel_ragic_push 再來。
    already_rows = [r for r in rows if r.ragic_pushed]
    candidates = [r for r in rows if not r.ragic_pushed]
    if not candidates:
        batches = sorted({r.ragic_push_batch_no for r in already_rows if r.ragic_push_batch_no})
        ragic_nos = sorted({r.ragic_record_id for r in already_rows if r.ragic_record_id})
        # 2026-09-25（0924 會議第 6 項）：講清楚「已經拋過、拋到哪幾張、要重拋怎麼做」。
        # 會議上使用者以為沒拋過，重複關閉又按拋轉，看到的訊息只說「請先取消拋轉」，
        # 沒說是哪張 Ragic 單、也沒說 Ragic 那邊要先退回。
        raise SummaryServiceError(
            f"「{period_label}／{company}」這一期已經拋轉過 Ragic 了"
            f"（Ragic 單號：{'、'.join(ragic_nos) or '—'}；批次 {'、'.join(batches) or '—'}），"
            f"週採每一期只拋轉一次，不能重複拋。"
            f"可以到「已彙整 Ragic 請購單」TAB 點單號查看。"
            f"若真的要重拋：① 先在 Ragic 把這幾張單整筆退回（作廢）"
            f"② 回到這裡按「取消拋轉」③ 修改後再重新拋轉。"
        )

    # ── ② 挑出推不了的列，但不讓它們憑空消失 ──────────────────────────────
    # 2026-09-15 Samuel 裁示：有廠商的照常拋轉，推不了的**不擋整批**，改成明確列出。
    # 2026-09-25 Samuel 裁示：**沒單價（空白或 0）不再擋**。拋過去的請購單金額是
    # 採購在 Ragic 上填寫的，Portal 沒單價就送空白單價與空白金額，由 Ragic 補。
    # ⚠️ 前提：Ragic sheet 58 子表「單價(一)」必須是非必填——若仍是必填，Ragic API
    # 會整張退回，會出現在 failed（整張單失敗），不會靜默成功。
    pushable: list = []
    not_pushed: list[dict] = []
    for r in candidates:
        # 2026-11-13：不再以「沒有供應商」擋列，廠商由採購在 Ragic 58 逐列手動選
        if not (r.adjusted_qty or 0):
            reason = "調整量為 0"
        elif not r.department_id:
            # 2026-07-16 之前產生的歷史彙整列 department_id 是 NULL。部門現在是
            # 子表逐列欄位，空白不會被 Ragic 退，但單據上會看不出這幾列是誰要的，
            # 對帳時反而更麻煩，所以仍然擋下來請人處理。
            reason = "這是 2026-07-16 之前的歷史彙整列，沒有部門別（Ragic 子表「部門」會是空白）"
        else:
            pushable.append(r)
            continue
        not_pushed.append({
            "summary_id": r.id,
            "item_code": r.item_code,
            "item_name": r.item_name,
            "department_name": r.department_name,
            "reason": reason,
        })

    if not pushable:
        raise SummaryServiceError(
            f"「{period_label}／{company}」沒有任何一筆彙整列可以拋轉"
            f"（{len(not_pushed)} 筆都是調整量為 0，或是沒有部門別的歷史列）。"
            f"請先確認調整量與部門別再試。"
        )
    # 2026-09-25：沒單價的列照送，但要讓使用者知道有幾筆要去 Ragic 補單價與金額
    price_blank_count = sum(
        1 for r in pushable if not r.unit_price or Decimal(str(r.unit_price)) <= 0
    )

    # ── ③ 依「廠商＋部門」拆單，一組一張 Ragic 請購單 ─────────────────────
    # 2026-09-18 改版：拆單粒度從「公司＋期別＋廠商」再細到 **＋部門**。
    # 原因是 sheet 58 主表的「部門」是必填單選，一張單只放得下一個部門；
    # sheet 57 當初是把該欄改名成「期別」自由文字才躲過這件事，改指 58 之後
    # 那條路不存在了（Samuel 2026-09-18 裁示：拆單再加一層）。
    # ⚠️ 單量會變成「廠商數 × 部門數」，而且每一張都要各自在 Ragic 跑簽核。
    batch_no = _next_ragic_push_batch_no(db, company, period_label)
    now = twnow()
    pushed_at_text = now.strftime("%Y/%m/%d %H:%M:%S")
    apply_date_text = now.strftime("%Y/%m/%d")

    # 請購人＝部門承辦人（2026-09-18 Samuel 裁示）。承辦人 id 存在
    # cycle-purchase.db，姓名在 portal.db，跨庫查詢由 router 傳進來的
    # resolve_user_names 負責（本檔不碰 portal.db）。
    owner_ids = {r.dept_owner_user_id for r in pushable if getattr(r, "dept_owner_user_id", None)}
    owner_names: dict = {}
    if owner_ids and callable(resolve_user_names):
        try:
            owner_names = resolve_user_names(owner_ids) or {}
        except Exception as e:  # noqa: BLE001 — 查不到姓名不該擋掉整批拋轉
            logger.warning("[push_summary_to_ragic] 解析部門承辦人姓名失敗，改用預設申請人：%s", e)

    # ── ③-b 廠商防呆已於 2026-11-13 移除 ─────────────────────────────────
    # 「擬定廠商」不再由 Portal 送出，改由採購人員在 Ragic 58 逐列手動選（Samuel 裁示）。
    # 因此不再向 Ragic 核對廠商名稱；沒有廠商的列照樣拋轉（2026-11-13 裁示）。
    deliverable_rows: list = list(pushable)
    price_blank_count = sum(
        1 for r in deliverable_rows if not r.unit_price or Decimal(str(r.unit_price)) <= 0
    )

    # ── ③-b 廠商檢查（2026-11-17 恢復，但**只提醒不擋**）─────────────────
    # Samuel 裁示：廠商無論對錯都拋，只要告訴他哪些有問題。
    vendor_warnings: list[dict] = []
    try:
        _accepted = cycle_purchase_ragic_push.fetch_accepted_vendor_names(
            company_code=require_company_code(db, company)
        )
        _by_vendor: dict[str, int] = {}
        for r in deliverable_rows:
            _n = (r.vendor_name or "").strip()
            if _n:
                _by_vendor[_n] = _by_vendor.get(_n, 0) + 1
        for _n, _cnt in sorted(_by_vendor.items()):
            _reason = cycle_purchase_ragic_push.vendor_rejection_reason(_n, _accepted)
            if _reason:
                vendor_warnings.append({"vendor_name": _n, "line_count": _cnt, "reason": _reason})
    except Exception as e:  # noqa: BLE001 — 檢查失敗不該擋拋轉
        logger.warning("[push_summary_to_ragic] 廠商檢查失敗，略過：%s", e)
    no_vendor_count = sum(1 for r in deliverable_rows if not (r.vendor_name or "").strip())
    applicant_name = (getattr(user, "full_name", None) or "").strip() or None

    documents = _build_vendor_documents(
        deliverable_rows,
        batch_no=batch_no,
        cycle_name=cycle.cycle_name,
        period_label=period_label,
        company=company,
        pushed_at_text=pushed_at_text,
        apply_date_text=apply_date_text,
        owner_names=owner_names,
        applicant=applicant_name,
    )

    # ── ④ 逐張推送 ────────────────────────────────────────────────────────
    # 每張單帶上公司代碼，push 端據此選拋轉表單（見 config RAGIC_CP_SUMMARY_PATH_BY_CODE）
    _company_code = require_company_code(db, company)
    for doc in documents:
        doc["company_code"] = _company_code

    results: list[dict] = []
    failed: list[dict] = []
    for doc in documents:
        try:
            push_result = cycle_purchase_ragic_push.push_summary_document(doc)
        except Exception as e:  # noqa: BLE001 — 一家失敗不影響其他家
            for r in doc["_rows"]:
                r.ragic_push_error = str(e)
            failed.append({
                "vendor_name": doc.get("vendor_name"),
                # 2026-09-20 起一張單可能跨多個部門，帶清單而不是單一值
                "department_name": "、".join(doc.get("department_names") or []) or None,
                "error": str(e),
            })
            continue

        for r in doc["_rows"]:
            r.ragic_push_batch_no = batch_no
            r.ragic_pushed = True
            # ragic_record_id 存**給人看的採購編號**（樂管週採00003），清單上顯示的是它；
            # 單筆網址另外存 ragic_record_url，因為編號與 Ragic 內部 id 無法互推。
            r.ragic_record_id = push_result.get("ragic_no") or push_result.get("ragic_record_id")
            r.ragic_record_url = push_result.get("ragic_record_url") or None
            r.ragic_pushed_at = now
            r.ragic_push_error = None
        results.append({
            "vendor_id": doc.get("vendor_id"),
            "vendor_name": doc.get("vendor_name"),
            # 2026-09-18：一個廠商會有多張（依部門拆），沒有部門就分不出是哪一張
            "department_id": None,   # 2026-09-20 起拆單不含部門，一張單可能跨多個
            "department_name": "、".join(doc.get("department_names") or []) or None,
            "ragic_record_id": push_result.get("ragic_record_id"),
            "ragic_no": push_result.get("ragic_no"),
            "ragic_record_url": push_result.get("ragic_record_url"),
            # ⚠️ 2026-09-20：lines 現在含「部門小計列」，計數要把它們排除。
            #    這個數字會變成回傳的 line_count 與 pushed_count（訊息寫「N 筆彙整列」），
            #    算進小計列的話，畫面上的筆數會比實際彙整列多、跟 TAB 的 item_count 對不起來。
            "line_count": sum(1 for ln in doc["lines"] if not ln.get("is_subtotal")),
            "is_stub": push_result.get("is_stub", False),
        })
    db.flush()

    if not results:
        # 全部都失敗：錯誤已寫進 ragic_push_error，這裡要讓前端看到紅字而不是綠燈
        db.flush()
        detail = "；".join(
            f"{f['vendor_name']}／{f.get('department_name') or '—'}：{f['error']}" for f in failed
        )
        raise SummaryServiceError(f"拋轉 Ragic 失敗（{len(failed)} 張單全部失敗）：{detail}")

    # ⚠️ 2026-09-18：拆單加了部門之後，一個 vendor_id 會對到多張單，
    #    舊寫法「results 裡有這個 vendor_id 就把該 doc 整份算進去」會重複計數
    #    （同一廠商只要有一張成功，它其他部門那幾張即使失敗也會被算成已推）。
    #    改成直接用成功那幾張自己的列數加總。
    pushed_count = sum(r["line_count"] for r in results)
    is_stub = any(r.get("is_stub") for r in results)

    # ── ⑤ 稽核 ────────────────────────────────────────────────────────────
    record_audit(
        db,
        document_type="summary",
        company_code=require_company_code(db, company),
        document_id=cycle_id,   # 彙整單沒有單一主鍵，真正的識別是 document_no（批次號）
        document_no=batch_no,
        event_type="ragic_push",
        description=(
            f"拋轉 Ragic 週採匯總請購單（{cycle.cycle_name}／{period_label}／{company}）："
            f"{len(results)} 張單、{pushed_count} 筆彙整列"
            + (f"；{len(not_pushed)} 筆未拋轉（缺供應商等）" if not_pushed else "")
            + (f"；{price_blank_count} 筆無單價（單價與金額待 Ragic 填寫）" if price_blank_count else "")
            + (f"；{len(failed)} 張單失敗" if failed else "")
            + (f"；{len(already_rows)} 筆先前已拋轉略過" if already_rows else "")
            + ("　⚠️ RAGIC_CP_SUMMARY_ENABLED=false，未真正寫入 Ragic" if is_stub else "")
        ),
        operator_user_id=getattr(user, "id", None),
        operator_name=getattr(user, "full_name", None),
        old_value="未拋轉",
        new_value="；".join(
            f"{r['vendor_name']}／{r.get('department_name') or '—'}"
            f"→{r['ragic_no'] or r['ragic_record_id'] or '—'}"
            for r in results
        ),
    )
    db.flush()

    parts = [f"已拋轉 {len(results)} 張單（{pushed_count} 筆彙整列）"]
    if not_pushed:
        parts.append(f"{len(not_pushed)} 筆未拋轉")
    if price_blank_count:
        parts.append(f"{price_blank_count} 筆沒有單價，已送空白單價與金額，請到 Ragic 補填（部門小計只合計有單價的列）")
    if failed:
        parts.append(f"{len(failed)} 張單失敗")
    if vendor_warnings:
        parts.append(
            f"⚠️ {len(vendor_warnings)} 家廠商 Ragic 認不得（已照送，單上該列廠商可能是空的）："
            + "、".join(w["vendor_name"] for w in vendor_warnings)
        )
    if no_vendor_count:
        parts.append(f"{no_vendor_count} 筆沒有廠商")
    if already_rows:
        prev_nos = sorted({r.ragic_record_id for r in already_rows if r.ragic_record_id})
        parts.append(
            f"{len(already_rows)} 筆先前已拋轉、本次略過"
            + (f"（已在 Ragic 單 {'、'.join(prev_nos)}）" if prev_nos else "")
        )

    return {
        "batch_no": batch_no,
        "pushed_count": pushed_count,
        "documents": results,
        "not_pushed": not_pushed,
        "failed": failed,
        "vendor_warnings": vendor_warnings,
        "already_pushed_count": len(already_rows),
        "is_stub": is_stub,
        "message": "，".join(parts),
    }


# 小計列的部門欄後綴。Ragic 端要靠「這一列的料號是空的」來把小計列排除在
# 小計／全案小計的加總之外，這個字串只是給人看的。
_SUBTOTAL_SUFFIX = " 小計"


def _with_department_subtotals(lines: list[dict]) -> list[dict]:
    """把明細**依部門排序**，並在每個部門的最後一筆後面插一列「部門小計」。

    2026-09-20（Samuel 指定的版型）：
        1  CH-G0201001  A3影印紙   2 包  160   320   管理部
        2  CH-G0201002  A4影印紙   5 包   78   390   管理部
        3  CH-G0202001  阿波羅紙   3 包   60   180   管理部
        4                                      890   管理部 小計   ← 這一列
    小計列**只填部門與金額**，料號／品名／數量／單位／單價／會計課目／彙整列 ID
    一律留空 —— 一眼看得出來不是品項，Ragic 端也靠「料號為空」把它排除在加總外。

    ⚠️ 排序是這件事的前提。改版前 lines 是照彙整列查出來的順序 append，同一個
    部門的品項不保證連在一起，小計列就會插在莫名其妙的位置。排序鍵用
    (部門, 料號) —— 部門用名稱排，同部門內按料號，兩者都穩定可重現。

    ⚠️ 沒有部門的列（歷史資料 department_name 是空的）全部歸到最後，
    而且**不產生小計列** —— 幫一群「未分部門」的列算小計沒有意義，
    反而會讓人以為那是某個部門的數字。
    """
    if not lines:
        return []

    ordered = sorted(
        lines,
        key=lambda ln: (
            ln.get("department_name") or "\uffff",   # 無部門的排最後
            ln.get("item_code") or "",
        ),
    )

    out: list[dict] = []
    current_dept = None
    running = Decimal("0")
    # 2026-11-30 Samuel 裁示（取代 2026-09-25「有一列沒單價就整個小計留空」）：
    # 部門小計＝該部門「有單價」的列加總；沒單價的列不計入。
    # 整個部門都沒有單價時留空白（None），而不是 0。
    priced_count = 0

    def flush():
        # 只有「有部門名稱」時才插小計列；金額不完整時小計金額留空
        if current_dept and out:
            out.append({
                "is_subtotal": True,
                "department_name": f"{current_dept}{_SUBTOTAL_SUFFIX}",
                "amount": running if priced_count else None,
            })

    for ln in ordered:
        dept = ln.get("department_name") or ""
        if current_dept is not None and dept != current_dept:
            flush()
            running = Decimal("0")
            priced_count = 0
        current_dept = dept
        out.append(ln)
        amount = ln.get("amount")
        if amount is not None:
            running += Decimal(str(amount))
            priced_count += 1
    flush()
    return out


def _build_vendor_documents(
    rows: list,
    *,
    batch_no: str,
    cycle_name: str,
    period_label: str,
    company: str,
    pushed_at_text: str,
    apply_date_text: str,
    owner_names: dict | None = None,
    applicant: str | None = None,
) -> list[dict]:
    """把可拋轉的彙整列組成 Ragic 單據文件。

    ⭐ **2026-09-28 起（Samuel 裁示）：一次拋轉＝一張 Ragic 單**
       一張 Ragic「★週期請購單」(sheet 58) = 一公司 ＋ 一期別 ＋ **一個週期**（如「客廁備品週採」），
       **同一張單可以有不同廠商**，廠商逐列帶在子表「擬定廠商」。
       呼叫端 push_summary_to_ragic() 的範圍本來就是「週期＋期別＋公司」，
       所以這裡把所有列放進同一份文件，不再依廠商分組。
       （Ragic 主表的「廠商」欄已在 2026-09-28 刪除，不再有「一張單只能一家廠商」的限制。）

    ── 以下是歷史說明 ──
    2026-09-20～09-27 曾經是「一公司 ＋ 一期別 ＋ 一廠商」一張：

    ⚠️ 2026-09-20 改回只依廠商（Samuel 裁示）。2026-09-18～19 曾經是
    「廠商＋部門」，那是被 Ragic 主表「部門」必填單選逼出來的——一張單只放得下
    一個部門。0919 會議後 Ragic 端把**部門與會計課目下放到子表、逐列一個**，
    主表那兩欄退化成表頭，所以拆單不必再切部門了：

        單量：廠商數 × 部門數  →  廠商數        （簽核次數同步變少）

    表頭的「部門」「會科」在 Ragic 仍是必填，送 config 的固定值把必填餵飽
    （`RAGIC_CP_SUMMARY_HEADER_DEPT` / `RAGIC_CP_SUMMARY_ACCOUNT_CODE`）；
    真正的歸屬一律看子表。那兩個設定改成空字串就不送，不用改程式。

    子表一列 = 一個料號 × 一個部門（彙整粒度就是公司＋料號＋部門），各自帶
    自己的「部門」與「會計課目」。

    `_rows` 是給呼叫端回寫狀態用的 ORM 物件參考，**不會送進 Ragic**
    （build_payload 只讀 lines）。
    """
    owner_names = owner_names or {}
    groups: dict = {}
    for r in rows:
        # 2026-09-28：固定一個鍵＝整批一張單（見 docstring）
        g = groups.setdefault("__one_document__", {
            "batch_no": batch_no,
            "cycle_name": cycle_name,
            "period_label": period_label,
            "company": company,
            "vendor_id": r.vendor_id,
            "vendor_name": r.vendor_name,
            # 表頭固定值（Ragic 端必填），實際歸屬看子表
            "header_dept": settings.RAGIC_CP_SUMMARY_HEADER_DEPT,
            "account_code": settings.RAGIC_CP_SUMMARY_ACCOUNT_CODE,
            "purpose": f"{period_label} {cycle_name} 匯總請購（{company}）",
            # 2026-11-17：申請人＝實際操作拋轉的登入者姓名，空才退回設定預設
            "applicant": applicant or settings.RAGIC_CP_SUMMARY_APPLICANT,
            "apply_date": apply_date_text,
            "pushed_at": pushed_at_text,
            "portal_note": "由 Portal 週期採購模組自動產生，明細請勿手動修改",
            "lines": [],
            "_rows": [],
            "_dept_owner_ids": set(),
            "_dept_names": set(),
            "_vendor_ids": set(),
            "_vendor_names": set(),
        })
        qty = r.adjusted_qty or 0
        # 2026-09-25：單價空白或 0 一律視為「沒有單價」，送空白（不送 0），
        # 金額也空白，由採購在 Ragic 填。送 0 會讓人以為是免費品項。
        price = r.unit_price if (r.unit_price is not None and Decimal(str(r.unit_price)) > 0) else None
        g["lines"].append({
            "item_code": r.item_code,
            "item_name": r.item_name,
            "department_name": r.department_name or "",
            "account_name": getattr(r, "account_name", None) or "",
            "qty": qty,
            "unit": r.unit,
            "note": r.adjust_reason or "",
            "unit_price": price,
            # 2026-09-20：金額改由 Portal 算。Ragic 端原本是公式欄（數量×單價），
            # 為了讓「部門小計列」放得進金額欄，那個公式已拿掉（Samuel 裁示）。
            # ⚠️ 代價：採購在 Ragic 改數量，金額不會自己跟著變。
            "amount": (Decimal(str(price)) * qty) if price is not None else None,
            "summary_id": r.id,
            # 2026-09-28：一張單多家廠商，廠商逐列帶（子表「擬定廠商」）
            "vendor_name": r.vendor_name or "",
        })
        g["_rows"].append(r)
        if r.vendor_id:
            g["_vendor_ids"].add(r.vendor_id)
        if r.vendor_name:
            g["_vendor_names"].add(r.vendor_name)
        if getattr(r, "dept_owner_user_id", None):
            g["_dept_owner_ids"].add(r.dept_owner_user_id)
        if r.department_name:
            g["_dept_names"].add(r.department_name)

    result = []
    for g in groups.values():
        # 「請購人」在 Ragic 是必填。一張單只跨一個部門時帶該部門承辦人；
        # 跨多個部門就沒有單一承辦人可言，退回申請人——硬挑一個反而會讓
        # 另外那些部門的人以為單子是別人幫他開的。
        owner_ids = g.pop("_dept_owner_ids")
        dept_names = g.pop("_dept_names")
        vendor_ids = g.pop("_vendor_ids")
        vendor_names = sorted(g.pop("_vendor_names"))
        # 顯示用：多家廠商以「、」串起來；vendor_id 只有單一廠商時才有意義
        g["vendor_names"] = vendor_names
        g["vendor_name"] = "、".join(vendor_names) or None
        g["vendor_id"] = next(iter(vendor_ids)) if len(vendor_ids) == 1 else None
        # 主表廠商（若 Ragic 又加回來）只能放一家：單一廠商才送，多家留空
        g["header_vendor"] = vendor_names[0] if len(vendor_names) == 1 else ""
        requester = None
        if len(owner_ids) == 1:
            requester = owner_names.get(next(iter(owner_ids)))
        g["requester"] = requester or settings.RAGIC_CP_SUMMARY_APPLICANT
        g["department_names"] = sorted(dept_names)
        g["lines"] = _with_department_subtotals(g["lines"])
        result.append(g)

    result.sort(key=lambda g: (g["vendor_name"] or ""))
    return result


def cancel_ragic_push(
    db: Session, cycle_id: int, period_label: str, company: str, reason: str, user,
):
    """取消某週期＋期別＋公司範圍的 Ragic 拋轉標記，讓它可以重新拋轉。

    2026-08-09 與 Samuel 確認新增。動機有兩個：
      1. 搭配「擋重複拋轉」——擋下之後必須有路可以重來，否則等於一次定生死。
      2. **解掉「已拋轉就永遠退不回請購單」的死結**：`ragic_pushed=True` 是
         `unsummarize_request()` 的擋下條件之一，改版前一旦按了拋轉，那一期的
         請購單就再也退不回去了（而拋轉目前還只是 stub，等於被一個假動作鎖死）。

    做的事：把 5 個 `ragic_*` 欄位清空（`ragic_pushed=False`、批次號／記錄 ID／
    時間／錯誤訊息都清掉），並寫一筆稽核。**不動彙整列本身的 status／po_id**——
    取消的是「拋轉」這個標記，不是彙整結果。

    ⚠️ TODO（等 Ragic 端表單建好、真的會寫入之後必須回來處理）：
       現在是 stub，Ragic 端沒有東西，所以清掉標記就結束。真正串接之後，
       這裡要決定「Ragic 那筆記錄怎麼辦」——刪掉、標記作廢、還是留著讓 Ragic 端
       自己判斷。**在做出決定之前不要上線真實 API**，否則會出現 Portal 說沒拋轉、
       Ragic 卻有一張單的不一致。
    """
    reason = (reason or "").strip()
    if not reason:
        raise SummaryServiceError("請填寫取消拋轉的原因")

    cycle = db.query(CyclePurchaseCycle).filter(CyclePurchaseCycle.id == cycle_id).first()
    if not cycle:
        raise SummaryServiceError("週期設定不存在")

    rows = (
        db.query(CyclePurchaseSummary)
        .filter(
            CyclePurchaseSummary.cycle_id == cycle_id,
            CyclePurchaseSummary.period_label == period_label,
            CyclePurchaseSummary.company_code == require_company_code(db, company),
            CyclePurchaseSummary.ragic_pushed == True,  # noqa: E712
        )
        .all()
    )
    if not rows:
        raise SummaryServiceError(
            f"「{period_label}／{company}」目前沒有已拋轉的彙整列，沒有東西可以取消"
        )

    batches = sorted({r.ragic_push_batch_no for r in rows if r.ragic_push_batch_no})
    record_ids = sorted({r.ragic_record_id for r in rows if r.ragic_record_id})
    was_stub = all((rid or "").startswith("STUB-") for rid in record_ids) if record_ids else True

    for r in rows:
        r.ragic_pushed = False
        r.ragic_push_batch_no = None
        r.ragic_record_id = None
        r.ragic_record_url = None   # 2026-09-15 新增欄位，取消拋轉要一起清掉，
                                    # 否則畫面上會留下一個指向舊單的死連結
        r.ragic_pushed_at = None
        r.ragic_push_error = None
    db.flush()

    record_audit(
        db,
        document_type="summary",
        company_code=require_company_code(db, company),
        document_id=cycle_id,
        document_no=(batches[0] if batches else f"{period_label}/{company}"),
        event_type="ragic_push_cancel",
        description=(
            f"取消 Ragic 拋轉（{cycle.cycle_name}／{period_label}／{company}）：{reason}"
            f"；清除 {len(rows)} 筆彙整列的拋轉標記"
        ),
        operator_user_id=getattr(user, "id", None),
        operator_name=getattr(user, "full_name", None),
        old_value=f"已拋轉，批次 {'、'.join(batches) or '—'}，Ragic 記錄 {'、'.join(record_ids) or '—'}",
        new_value="未拋轉（標記已清除，可重新拋轉，也可以退回請購單）",
    )
    db.flush()

    return {
        "cleared_count": len(rows),
        "previous_batch_no": batches[0] if batches else None,
        "message": (
            f"已取消「{period_label}／{company}」的拋轉標記（{len(rows)} 筆彙整列）"
        ),
        "next_step": (
            "這個範圍現在可以重新拋轉，被擋住的「退回請購單」也解開了。"
            + ("" if was_stub else
               "\n⚠️ 先前那次拋轉已真正寫入 Ragic，Portal 這邊的標記清掉了但 "
               "Ragic 那筆記錄還在，請自行到 Ragic 確認要不要作廢，避免兩邊對不起來。")
        ),
    }
