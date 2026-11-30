"""
商場與飯店水電管理 — 三層驗證報告（docs/SPEC_utility_billing.md §6.5）

① 讀數驗證（V-R）：每支錶每次讀數的倒退、日均倍數、與他錶同值、位數
② 加總驗證（V-S）：子錶合計 vs 上層錶、請款度數＝帳單度數、請款金額＝帳單金額
③ Excel 對數：Portal 計算結果 vs 現行 Excel 的每個關鍵儲存格（含已知差異說明）

用法（backend 目錄）：
    python scripts/utility_verify.py --period 2026-10 --out "C:\\OneDrive\\_Ragic\\myDoc\\20261128商場與飯店水電管理"
輸出：<out>/Portal對數報告_<period>.xlsx；結束碼 0＝無「不一致且無說明」項目，1＝有。
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.services import utility_service as S  # noqa: E402

FILL = {"match": "E6F4EA", "ok": "E6F4EA", "known": "FFF4E5", "warn": "FFF4E5", "mismatch": "FDECEA", "error": "FDECEA", "missing": "EEEEEE"}
ST_TXT = {"match": "✓ 一致", "known": "△ 已知差異", "mismatch": "✗ 不一致", "missing": "— Portal 無此值", "ok": "✓ 通過", "warn": "△ 警示", "error": "✗ 錯誤"}


def _sheet(wb, title, header, rows, status_col):
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1B3A5C")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for r in rows:
        ws.append(r)
        st = r[status_col]
        key = next((k for k, v in ST_TXT.items() if v == st), None)
        if key:
            for c in ws[ws.max_row]:
                c.fill = PatternFill("solid", fgColor=FILL[key])
    ws.freeze_panes = "A2"
    for col in ws.columns:
        w = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max(10, w * 1.2), 60)
    return ws


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", default="2026-10")
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    from app.core.database import engine
    engine.echo = False
    db = SessionLocal()
    try:
        res = S.full_verify(db, a.period)
        db.commit()
    finally:
        db.close()
    ex = res["excel"]
    wb = Workbook()
    ws = wb.active
    ws.title = "摘要"
    sm = ex["summary"]
    vs_bad = [x for x in res["sum_checks"] if x["status"] != "ok"]
    lines = [
        ("期間", a.period), ("產生時間", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("③ Excel 對數：檢查點", ex["total"]), ("　✓ 一致", sm["match"]), ("　△ 已知差異（Excel 本身的誤植／手改，已附說明）", sm["known"]),
        ("　✗ 不一致且無說明", sm["mismatch"]), ("　— Portal 無此值", sm["missing"]),
        ("② 加總驗證（V-S）未通過", len(vs_bad)), ("① 讀數驗證（V-R）有警示的讀數", len(res["readings"])),
        ("結論", "通過：Portal 的計算可重現現行 Excel" if sm["mismatch"] == 0 and sm["missing"] == 0 else "未通過：請看「③ Excel 對數」紅色列"),
    ]
    for k, v in lines:
        ws.append([k, v])
    ws.column_dimensions["A"].width = 48
    ws.column_dimensions["B"].width = 50
    _sheet(wb, "③ Excel 對數", ["狀態", "節點", "項目", "Excel 檔案", "Excel 儲存格", "Excel 值", "Portal 值", "差異", "容差", "Portal 公式", "已知差異說明"],
           [[ST_TXT[r["status"]], r["node_key"], r["label"], r["excel_file"], r["excel_cell"], r["excel_value"], r["portal_value"],
             r["diff"], r["tolerance"], r["formula"], r["known_diff"]] for r in ex["rows"]], 0)
    _sheet(wb, "② 加總驗證", ["狀態", "規則", "項目", "左值", "右值", "差異", "差異%", "說明"],
           [[ST_TXT[x["status"]], x["code"], x["label"], x["left"], x["right"], x["diff"],
             None if x["pct"] is None else round(x["pct"] * 100, 3), x["detail"]] for x in res["sum_checks"]], 0)
    _sheet(wb, "① 讀數警示", ["狀態", "錶號", "名稱", "抄表日", "任務", "讀數", "規則", "說明", "來源", "備註"],
           [[ST_TXT.get(x["status"], x["status"]), x["meter"], x["name"], x["read_date"], S.TASK_LABELS.get(x["task_type"], x["task_type"]),
             x["face_value"], ",".join(x["codes"]), x["text"], x["source_ref"], x["note"]] for x in res["readings"]], 0)
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"Portal對數報告_{a.period}.xlsx")
    wb.save(path)
    print(f"[utility] Excel 對數：一致 {sm['match']}／已知差異 {sm['known']}／不一致 {sm['mismatch']}／缺值 {sm['missing']}（共 {ex['total']}）")
    print(f"[utility] 加總驗證未通過 {len(vs_bad)}：" + "、".join(f"{x['code']}({x['status']})" for x in vs_bad))
    print(f"[utility] 讀數警示 {len(res['readings'])} 筆")
    print(f"[utility] 報告：{path}")
    sys.exit(0 if sm["mismatch"] == 0 and sm["missing"] == 0 else 1)


if __name__ == "__main__":
    main()
