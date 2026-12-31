"""重新產生資料庫 ERD（/settings/erd）的資料：讀 backend/app/models，只含結構、不含資料，不連資料庫。

只替換 frontend/public/portal_erd.html 內的「const DATA = [...]」那一行，畫面程式不動。
新增或修改 model 後執行（backend 目錄）：
    python scripts/generate_portal_erd.py            # 只列出與現有檔案的差異
    python scripts/generate_portal_erd.py --write    # 寫入

新的 model 檔另需在 frontend/src/pages/DbErd/erdModuleMap.ts 加上「檔名 → 選單路由」。
"""
import importlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

HTML = ROOT.parent / "frontend" / "public" / "portal_erd.html"


def collect() -> list[dict]:
    out: dict[str, dict] = {}
    for path in sorted((ROOT / "app" / "models").glob("*.py")):
        if path.stem == "__init__" or not path.stem.isidentifier():
            continue
        mod = importlib.import_module(f"app.models.{path.stem}")
        for obj in vars(mod).values():
            if not isinstance(obj, type) or obj.__module__ != mod.__name__ or "__table__" not in vars(obj):
                continue
            t = obj.__table__
            out[t.name] = {"table": t.name, "cls": obj.__name__, "file": path.name, "cols": [{
                "name": c.name, "type": type(c.type).__name__, "pk": bool(c.primary_key), "nn": not c.nullable,
                "fk": next((fk.target_fullname for fk in c.foreign_keys), None)} for c in t.columns]}
    return sorted(out.values(), key=lambda x: (x["file"], x["table"]))


def main(write: bool) -> None:
    text = HTML.read_bytes().decode("utf-8")
    m = re.search(r"^const DATA = (\[.*\]);?\r?$", text, re.M)
    if not m:
        raise SystemExit("找不到 const DATA 那一行，檔案格式已改變")
    old = {t["table"]: t for t in json.loads(m[1])}
    data = collect()
    new = {t["table"]: t for t in data}
    print(f"原 {len(old)} 表 → 新 {len(new)} 表")
    print("新增：", "、".join(sorted(new.keys() - old.keys())) or "無")
    print("移除：", "、".join(sorted(old.keys() - new.keys())) or "無")
    for name in sorted(new.keys() & old.keys()):
        a, b = {c["name"] for c in old[name]["cols"]}, {c["name"] for c in new[name]["cols"]}
        if a != b:
            print(f"欄位異動 {name}：＋{sorted(b - a)} －{sorted(a - b)}")
    if write:
        line = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        HTML.write_bytes((text[:m.start(1)] + line + text[m.end(1):]).encode("utf-8"))
        print("已寫入", HTML)


if __name__ == "__main__":
    main("--write" in sys.argv[1:])
