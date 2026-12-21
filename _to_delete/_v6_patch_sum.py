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

rep('''_GROUP_ORDER = {g["key"]: i for i, g in enumerate(GROUPS)}
''', '''_GROUP_ORDER = {g["key"]: i for i, g in enumerate(GROUPS)}

# 小計口徑：巡檢以「次」計（每天每張巡檢表＝一次），其餘以列（子項／案件）計
_COUNT_BY_CELL = {"mall_fi", "full_bi", "hotel_di"}
# 有「排定人員」可比對的模組（週期保養＝Ragic 排定人員、交辦／緊急＝交辦主管）；其餘預排數顯示「—」
_HAS_PLAN = {"mall_pm", "full_bldg_pm", "hotel_pm", "mall_assign", "mall_urgent", "hotel_assign", "hotel_urgent"}
_UNIT = {"mall_fi": "次", "full_bi": "次", "hotel_di": "次",
         "mall_pm": "項", "full_bldg_pm": "項", "hotel_pm": "項", "ihg": "間"}
''')

rep('''    daily_min: dict[tuple[str, int], int] = defaultdict(int)
    for d in range(1, ndays + 1):
        for pdata in wj._build_daily(db, y, m, d, person_scope="named")["persons"]:
            for r in pdata["rows"]:
                daily_min[(pdata["person"], d)] += r.get("work_min") or 0
''', '''    daily_min: dict[tuple[str, int], int] = defaultdict(int)
    group_min: dict[str, int] = defaultdict(int)   # 各模組整月工時（同一份工作日誌）
    for d in range(1, ndays + 1):
        for pdata in wj._build_daily(db, y, m, d, person_scope="named")["persons"]:
            for r in pdata["rows"]:
                mins = r.get("work_min") or 0
                daily_min[(pdata["person"], d)] += mins
                if r.get("source") in _PM_SOURCES:
                    group_min[r["source"]] += mins
                else:
                    tgt = _journal_target(r)
                    if tgt is not None:
                        group_min[tgt[0]] += mins
''')

rep('''    groups = []
    for g in GROUPS:
        g_rows = [r for r in rows if r["group"] == g["key"]]
        cells = [c for r in g_rows for c in r["cells"].values()]
        groups.append({
            **g,
            "rows": len(g_rows),
            "done": sum(1 for c in cells if c["status"] == "done"),
            "open": sum(1 for c in cells if c["status"] == "open"),
            "overdue": sum(1 for c in cells if c["status"] == "overdue"),
            "not_this_month": skipped.get(g["key"], 0),
        })
''', '''    groups = [_group_summary(g, [r for r in rows if r["group"] == g["key"]],
                             skipped.get(g["key"], 0), group_min.get(g["key"], 0))
              for g in GROUPS]
''')

rep('''# ── 組合 ─────────────────────────────────────────────────────────────────────
''', '''# ── 模組小計（整月）──────────────────────────────────────────────────────────
def _row_status(row: dict[str, Any]) -> str:
    """一列的整月狀態：取最後一天那格（案件以最新狀態為準；週期保養各格相同）。"""
    if not row["cells"]:
        return "open"
    return row["cells"][max(row["cells"])]["status"]


def _group_summary(g: dict[str, str], g_rows: list[dict[str, Any]], not_this_month: int,
                   work_min: int) -> dict[str, Any]:
    key = g["key"]
    if key in _COUNT_BY_CELL:
        statuses = [c["status"] for r in g_rows for c in r["cells"].values()]
    else:
        statuses = [_row_status(r) for r in g_rows]
    items = len(statuses)
    done = statuses.count("done")
    overdue = statuses.count("overdue")
    planned: Optional[int] = None
    mismatch: Optional[int] = None
    if key in _HAS_PLAN:
        planned = mismatch = 0
        for r in g_rows:
            plan = set(r.get("planned_only") or [])
            execs: set[str] = set()
            for c in r["cells"].values():
                plan.update(c["planned"])
                execs.update(c["executors"])
            if plan:
                planned += 1
                if execs and not (plan & execs):
                    mismatch += 1   # 排定的人一個都沒有實際執行
    return {
        **g,
        "category": GROUP_CATEGORY.get(key, ""),
        "unit": _UNIT.get(key, "件"),
        "rows": len(g_rows),
        "items": items,
        "done": done,
        "open": items - done - overdue,
        "overdue": overdue,
        "planned": planned,
        "mismatch": mismatch,
        "unscheduled": sum(1 for r in g_rows if r.get("unscheduled")),
        "rate": round(done / items * 100, 1) if items else 0.0,
        "work_min": work_min,
        "not_this_month": not_this_month,
    }


# ── 組合 ─────────────────────────────────────────────────────────────────────
''')
open(p, 'w', encoding='utf-8', newline='').write(s)
print(n0, len(s))
