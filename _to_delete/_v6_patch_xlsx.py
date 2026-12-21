import sys
p = sys.argv[1]
s = open(p, encoding='utf-8', newline='').read()
n0 = len(s)
def rep(old, new):
    global s
    if '\r\n' in s:
        old, new = old.replace('\n', '\r\n'), new.replace('\n', '\r\n')
    assert s.count(old) == 1, old[:60]
    s = s.replace(old, new)

rep('''    header(r, "已完成", "未完成／逾期")
    r += 1
    for row in data["rows"]:
        cells = row["cells"]
''', '''    header(r, "", "")
    r += 1
    sub_fill = PatternFill("solid", fgColor="EEF2FF")
    summary = {g["key"]: g for g in data["groups"]}
    last_group = None
    for row in data["rows"]:
        if row["group"] != last_group:
            # 模組小計列（整月）：放在每個模組的第一列之前
            last_group = row["group"]
            g = summary.get(last_group)
            if g:
                for col in range(1, tot2_col + 1):
                    ws.cell(row=r, column=col).fill = sub_fill
                    ws.cell(row=r, column=col).border = border
                ws.cell(row=r, column=1, value=g["venue"]).font = Font(bold=True)
                ws.cell(row=r, column=2, value=g["label"]).font = Font(bold=True)
                c = ws.cell(row=r, column=4, value=_summary_text(g))
                c.font = Font(bold=True, color="1B3A5C")
                r += 1
        cells = row["cells"]
''')

rep('''        done = sum(1 for c in cells.values() if c["status"] == "done")
        ws.cell(row=r, column=tot_col, value=done).border = border
        ws.cell(row=r, column=tot2_col, value=len(cells) - done).border = border
        r += 1
''', '''        r += 1
''')

rep('''    buf = io.BytesIO()
''', '''    # ── 第二張：模組小計（整月）──
    ws2 = wb.create_sheet("模組小計")
    heads2 = ["場域", "模組", "類別", "工項/案件數", "單位", "已完成", "預排數", "完成率(%)",
              "逾期", "未完成", "排≠執", "工時(分)", "工時(h)"]
    for i, h in enumerate(heads2, 1):
        c = ws2.cell(row=1, column=i, value=h)
        c.fill, c.font, c.alignment, c.border = head_fill, white_b, wrap_c, border
    r2 = 2
    for g in data["groups"]:
        vals = [g["venue"], g["label"], g.get("category", ""), g["items"], g.get("unit", ""), g["done"],
                "—" if g.get("planned") is None else g["planned"], g["rate"], g["overdue"], g["open"],
                "—" if g.get("mismatch") is None else g["mismatch"], g["work_min"],
                round(g["work_min"] / 60, 1)]
        for i, v in enumerate(vals, 1):
            c = ws2.cell(row=r2, column=i, value=v)
            c.border = border
            if i >= 4 and isinstance(v, (int, float)):
                c.number_format = "#,##0.0" if isinstance(v, float) else "#,##0"
        r2 += 1
    for i, w in enumerate([6, 22, 10, 12, 6, 8, 8, 10, 6, 8, 8, 10, 9], 1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = "C2"

    buf = io.BytesIO()
''')

rep('''def build_work_table_xlsx(data: dict[str, Any]) -> bytes:
''', '''def _summary_text(g: dict[str, Any]) -> str:
    unit = g.get("unit", "件")
    parts = [f"小計：工項 {g['items']:,} {unit}", f"已完成 {g['done']:,}",
             f"預排 {'—' if g.get('planned') is None else format(g['planned'], ',')}",
             f"完成率 {g['rate']:.0f}%"]
    if g.get("overdue"):
        parts.append(f"逾期 {g['overdue']:,}")
    if g.get("work_min"):
        parts.append(f"工時 {g['work_min']:,} 分")
    return "｜".join(parts)


def build_work_table_xlsx(data: dict[str, Any]) -> bytes:
''')
open(p, 'w', encoding='utf-8', newline='').write(s)
print(n0, len(s))
