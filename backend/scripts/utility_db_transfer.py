#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
水電管理（utility_*）資料匯出／匯入腳本

用途：把正式區的水電管理資料匯出成 JSON 資料夾，再匯入測試區資料庫。
資料庫引擎：PostgreSQL（backend\\.env 的 DATABASE_URL）。SQLite 也可用（SQLAlchemy 通用寫法）。

────────────────────────────────────────────────────────────────────────
一、匯出（在正式區執行；只讀，不會寫入任何東西）
────────────────────────────────────────────────────────────────────────
  cd D:\\portal\\backend
  python scripts\\utility_db_transfer.py export --out D:\\utility_export\\20261216

  - 預設讀 backend\\.env 的 DATABASE_URL（正式區的庫）。要指定其他來源用 --source "URL"。
  - 輸出：每張表一個 <表名>.json，外加 manifest.json（來源庫資訊、alembic 版本、筆數、SHA-256）。
  - 資料夾已存在且有檔案時會拒絕；確定要覆寫再加 --overwrite。

────────────────────────────────────────────────────────────────────────
二、匯入（在測試區執行）
────────────────────────────────────────────────────────────────────────
Step 1：先看報告（dry-run，不寫入任何東西）
  cd C:\\OneDrive\\_Ragic\\portal\\backend
  python scripts\\utility_db_transfer.py import --in D:\\utility_export\\20261216 ^
      --target "postgresql+psycopg://postgres:密碼@localhost:5432/測試庫名" --dry-run

Step 2：確認無誤後實際匯入
  保留測試區既有的水電資料，依主鍵「略過已存在的列」（預設）：
    python scripts\\utility_db_transfer.py import --in D:\\utility_export\\20261216 ^
        --target "URL" --confirm 測試庫名
  先清空測試區所有 utility_* 表，再整批匯入（測試區的水電資料會被刪除）：
    python scripts\\utility_db_transfer.py import --in D:\\utility_export\\20261216 ^
        --target "URL" --wipe --confirm 測試庫名
  同主鍵已存在時改用正式區的值覆寫（而非略過）：加 --on-conflict update

  --target 也可以用環境變數 TRANSFER_TARGET_URL 代替，避免密碼出現在指令列。
  --confirm 必須與目標庫的資料庫名稱（SQLite 則為檔名）完全相同，否則拒絕執行。

安全檢查（任一成立即拒絕執行，結束碼 2）：
  - 目標庫與匯出來源是同一個資料庫（主機＋埠＋庫名相同，或 SQLite 檔案相同）。
  - 目標庫與 --protect "URL" 或環境變數 PORTAL_PROD_DATABASE_URL 指定的正式庫相同。
    建議在測試區設定：set PORTAL_PROD_DATABASE_URL=正式區的 DATABASE_URL
  - 目標是 D:\\portal 底下的 SQLite 檔。
  - 來源與目標的 alembic 版本不同（請先在測試區跑 alembic upgrade head，或加 --ignore-alembic）。
  - 目標庫缺表、或來源欄位在目標庫不存在。
  - 唯一鍵（例如錶號 code、參數 key＋生效月）與目標庫既有資料衝突（需用 --wipe）。

────────────────────────────────────────────────────────────────────────
三、匯出／匯入的表與順序（父表在前、子表在後）
────────────────────────────────────────────────────────────────────────
  1  utility_meters                錶主檔（無外鍵；parent_code 是字串，不是外鍵）
  2  utility_sessions              抄表場次（無外鍵）
  3  utility_readings              讀數（外鍵 → utility_sessions CASCADE、utility_meters RESTRICT）
  4  utility_params
  5  utility_bills
  6  utility_monthly_inputs
  7  utility_input_items
  8  utility_ev_daily
  9  utility_closes
 10  utility_close_versions
 11  utility_excel_checkpoints
 12  utility_audit_logs
 13  utility_tenant_prices
 14  utility_tenant_water_prices
 15  utility_tenant_names
 16  utility_kpi_monthly
  --wipe 時依反向順序刪除（先刪 utility_readings）。
  注意：utility_* 表之間沒有其他外鍵指向，但若其他模組的表有外鍵指向這些表，--wipe 會被拒絕。

主鍵 id 為 autoincrement。匯入時 id 會原樣保留；PostgreSQL 匯入後會自動把序列
（sequence）重設為 MAX(id)+1，避免之後新增資料時撞主鍵。
alembic_version 表不會匯入（它不是水電資料），只記在 manifest 裡供比對版本。

Exit codes：0 成功；1 錯誤；2 安全檢查拒絕執行。
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.engine import URL, make_url

FORMAT = "utility-transfer-v1"
BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV = BACKEND_DIR / ".env"
PROD_PATH_PREFIX = os.path.normcase(r"D:\portal")  # 正式區路徑

# 來自 app/models/utility.py 的唯一鍵（與 PK 以外的 UniqueConstraint／unique=True）
KNOWN_UNIQUE = {
    "utility_meters": [["code"]],
    "utility_sessions": [["task_type", "read_date"]],
    "utility_readings": [["session_id", "meter_id"]],
    "utility_params": [["key", "effective_from"]],
    "utility_bills": [["period", "bill_type"]],
    "utility_monthly_inputs": [["period", "key"]],
    "utility_input_items": [["key"]],
    "utility_ev_daily": [["day"]],
    "utility_closes": [["period"]],
    "utility_close_versions": [["period", "version_no"]],
    "utility_excel_checkpoints": [["period", "node_key", "excel_cell"]],
    "utility_tenant_water_prices": [["tenant_code", "effective_date"]],
    "utility_tenant_names": [["tenant_code", "effective_from"]],
    "utility_kpi_monthly": [["year", "month"]],
}

# 父表在前、子表在後
UTILITY_TABLES = [
    "utility_meters",
    "utility_sessions",
    "utility_readings",
    "utility_params",
    "utility_bills",
    "utility_monthly_inputs",
    "utility_input_items",
    "utility_ev_daily",
    "utility_closes",
    "utility_close_versions",
    "utility_excel_checkpoints",
    "utility_audit_logs",
    "utility_tenant_prices",
    "utility_tenant_water_prices",
    "utility_tenant_names",
    "utility_kpi_monthly",
]


# ───────────────────────── 共用工具 ─────────────────────────

def say(msg: str = "") -> None:
    print(msg, flush=True)


def read_env_database_url(env_path: Path) -> str | None:
    if not env_path.exists():
        return None
    for raw in env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def normalize_url(url_str: str) -> URL:
    u = make_url(url_str)
    if u.get_backend_name() == "sqlite":
        db = u.database or ""
        if db and db != ":memory:" and not Path(db).is_absolute():
            u = u.set(database=str((BACKEND_DIR / db).resolve()))
        u = u.set(drivername="sqlite")  # sqlite+aiosqlite → sqlite（同步引擎）
    return u


def make_engine(url_str: str) -> sa.engine.Engine:
    return sa.create_engine(normalize_url(url_str))


def identity(u: URL) -> dict:
    """資料庫身分（不含密碼），用來比對是不是同一個庫。"""
    if u.get_backend_name() == "sqlite":
        return {"dialect": "sqlite", "path": os.path.normcase(os.path.abspath(u.database or ""))}
    return {
        "dialect": u.get_backend_name(),
        "host": (u.host or "localhost").lower(),
        "port": str(u.port or 5432),
        "database": (u.database or "").lower(),
    }


def db_label(ident: dict) -> str:
    if ident["dialect"] == "sqlite":
        return Path(ident["path"]).name
    return f'{ident["host"]}:{ident["port"]}/{ident["database"]}'


def db_name_for_confirm(ident: dict) -> str:
    if ident["dialect"] == "sqlite":
        return Path(ident["path"]).stem
    return ident["database"]


def encode(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return {"__bytes_b64__": base64.b64encode(bytes(v)).decode("ascii")}
    if isinstance(v, (dict, list)):  # JSON 欄位
        return v
    return str(v)


def decode(v, col: sa.Column):
    if v is None:
        return None
    if isinstance(v, dict) and "__bytes_b64__" in v:
        return base64.b64decode(v["__bytes_b64__"])
    t = col.type
    if isinstance(t, sa.Float):
        return float(v)
    if isinstance(t, sa.Numeric):
        return Decimal(str(v))
    if isinstance(t, sa.DateTime) and isinstance(v, str):
        return dt.datetime.fromisoformat(v)
    if isinstance(t, sa.Date) and isinstance(v, str):
        return dt.date.fromisoformat(v)
    if isinstance(t, sa.Boolean):
        return bool(v)
    return v


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ───────────────────────── 匯出 ─────────────────────────

def cmd_export(args) -> int:
    source = args.source or read_env_database_url(DEFAULT_ENV) or os.environ.get("DATABASE_URL")
    if not source:
        say("❌ 找不到來源資料庫：請用 --source 指定，或確認 backend\\.env 有 DATABASE_URL。")
        return 1
    out = Path(args.out)
    if out.exists() and any(out.iterdir()) and not args.overwrite:
        say(f"❌ 輸出資料夾已有檔案：{out}（確定要覆寫請加 --overwrite）")
        return 1
    out.mkdir(parents=True, exist_ok=True)

    src_id = identity(normalize_url(source))
    engine = make_engine(source)
    manifest = {
        "format": FORMAT,
        "exported_at": dt.datetime.now().isoformat(timespec="seconds"),
        "source": src_id,
        "alembic_version": [],
        "tables": [],
        "missing_tables": [],
    }
    with engine.connect() as conn:
        insp = sa.inspect(conn)
        existing = set(insp.get_table_names())
        if "alembic_version" in existing:
            manifest["alembic_version"] = list(
                conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalars().all()
            )
        md = sa.MetaData()
        for name in UTILITY_TABLES:
            if name not in existing:
                manifest["missing_tables"].append(name)
                say(f"⚠️  來源庫沒有 {name}，略過")
                continue
            t = sa.Table(name, md, autoload_with=conn)
            pk_cols = list(t.primary_key.columns)
            rows = conn.execute(sa.select(t).order_by(*pk_cols)).mappings().all()
            data = [{k: encode(v) for k, v in r.items()} for r in rows]
            path = out / f"{name}.json"
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            manifest["tables"].append({
                "name": name,
                "rows": len(data),
                "columns": [c.name for c in t.columns],
                "file": path.name,
                "sha256": sha256_of(path),
            })
            say(f"  {name:30s} {len(data):>8d} 筆")

    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    say("")
    say(f"✅ 匯出完成：{out}")
    say(f"   來源：{db_label(src_id)}　alembic：{manifest['alembic_version'] or '（無）'}")
    say(f"   表數：{len(manifest['tables'])}　總筆數：{sum(t['rows'] for t in manifest['tables'])}")
    return 0


# ───────────────────────── 匯入 ─────────────────────────

def load_manifest(in_dir: Path) -> dict:
    mf = in_dir / "manifest.json"
    if not mf.exists():
        raise SystemExit(f"❌ 找不到 {mf}")
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT:
        raise SystemExit(f"❌ 格式不符：{manifest.get('format')}（預期 {FORMAT}）")
    for entry in manifest["tables"]:
        f = in_dir / entry["file"]
        if not f.exists():
            raise SystemExit(f"❌ 缺檔：{f}")
        if sha256_of(f) != entry["sha256"]:
            raise SystemExit(f"❌ 檔案雜湊不符（可能被改過或傳輸損毀）：{f}")
        rows = json.loads(f.read_text(encoding="utf-8"))
        if len(rows) != entry["rows"]:
            raise SystemExit(f"❌ {entry['name']} 筆數不符：檔案 {len(rows)} ≠ manifest {entry['rows']}")
    return manifest


def guard_reasons(target: dict, source: dict, protected: list[tuple[str, dict]],
                  allow_same_string: bool = False) -> list[str]:
    reasons = []
    if target == source and not allow_same_string:
        reasons.append("目標庫與匯出來源是同一個資料庫")
    for label, pid in protected:
        if target == pid:
            reasons.append(f"目標庫就是受保護的正式庫（{label}）")
    if target["dialect"] == "sqlite" and target["path"].startswith(PROD_PATH_PREFIX):
        reasons.append("目標是正式區 D:\\portal 底下的 SQLite 檔")
    return reasons


def build_plan(conn, manifest: dict, in_dir: Path, wipe: bool, on_conflict: str,
               ignore_alembic: bool) -> dict:
    problems: list[str] = []
    warnings: list[str] = []
    insp = sa.inspect(conn)
    tgt_tables = set(insp.get_table_names())
    md = sa.MetaData()

    # alembic 版本
    tgt_av = []
    if "alembic_version" in tgt_tables:
        tgt_av = list(conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalars().all())
    src_av = manifest.get("alembic_version", [])
    if sorted(src_av) != sorted(tgt_av):
        msg = f"alembic 版本不同：來源 {src_av or '（無）'} ／ 目標 {tgt_av or '（無）'}"
        (warnings if ignore_alembic else problems).append(msg + "（請在目標庫跑 alembic upgrade head）")

    # 目標庫中 utility 表的名單（wipe 只會動這些表）
    target_utility = [n for n in UTILITY_TABLES if n in tgt_tables]

    plans = []
    for entry in manifest["tables"]:
        name = entry["name"]
        if name not in tgt_tables:
            problems.append(f"目標庫缺少資料表 {name}（請先在目標庫跑 alembic upgrade head）")
            continue
        t = sa.Table(name, md, autoload_with=conn)
        src_cols = entry["columns"]
        tgt_cols = {c.name: c for c in t.columns}
        miss = [c for c in src_cols if c not in tgt_cols]
        if miss:
            problems.append(f"{name}：來源欄位在目標庫不存在 {miss}")
        uncovered = [c.name for c in t.columns
                     if c.name not in src_cols and not c.nullable and not c.primary_key
                     and c.default is None and c.server_default is None]
        if uncovered:
            problems.append(f"{name}：目標庫有必填欄位來源沒有 {uncovered}")

        pk_cols = [c.name for c in t.primary_key.columns]
        raw = json.loads((in_dir / entry["file"]).read_text(encoding="utf-8"))
        rows = [{k: decode(v, tgt_cols[k]) for k, v in r.items() if k in tgt_cols} for r in raw]

        def pk_of(r):
            return tuple(r.get(c) for c in pk_cols)

        if wipe:
            tgt_rows = []
            tgt_pk = set()
            target_count = conn.execute(sa.select(sa.func.count()).select_from(t)).scalar()
        else:
            tgt_rows = conn.execute(sa.select(t)).mappings().all()
            tgt_pk = {tuple(r[c] for c in pk_cols) for r in tgt_rows}
            target_count = len(tgt_rows)

            # 唯一鍵衝突（同一個鍵值被另一筆既有資料佔用）
            uniq_sets = [uc["column_names"] for uc in insp.get_unique_constraints(name)]
            uniq_sets += [ix["column_names"] for ix in insp.get_indexes(name) if ix.get("unique")]
            uniq_sets += KNOWN_UNIQUE.get(name, [])  # 不依賴各資料庫的反射能力（SQLite 內嵌 UNIQUE 反射不到）
            for cols in uniq_sets:
                if not cols or any(c not in src_cols for c in cols):
                    continue
                owner: dict = {}
                for r in tgt_rows:
                    k = tuple(r[c] for c in cols)
                    if None not in k:
                        owner.setdefault(k, set()).add(tuple(r[c] for c in pk_cols))
                conflicts = []
                for r in rows:
                    k = tuple(r.get(c) for c in cols)
                    if None in k:
                        continue
                    for o in owner.get(k, set()):
                        if o != pk_of(r):
                            conflicts.append((k, pk_of(r), o))
                if conflicts:
                    problems.append(
                        f"{name}：唯一鍵 {cols} 衝突 {len(conflicts)} 筆（例：{conflicts[0][0]} "
                        f"來源 id={conflicts[0][1]} 與目標既有 id={conflicts[0][2]}）；可用 --wipe 整批取代"
                    )

        insert_rows, update_rows, skipped = [], [], 0
        for r in rows:
            key = pk_of(r)
            if wipe or key not in tgt_pk:
                insert_rows.append(r)
            elif on_conflict == "update":
                update_rows.append(r)
            else:
                skipped += 1

        plans.append({
            "name": name,
            "pk": pk_cols,
            "source_rows": len(rows),
            "target_before": target_count,
            "delete": target_count if wipe else 0,
            "insert_rows": insert_rows,
            "update_rows": update_rows,
            "skipped": skipped,
            "has_int_id": "id" in pk_cols,
        })

    # --wipe：目標庫其他表若有外鍵指向 utility 表，會被刪除擋下
    if wipe:
        for other in tgt_tables - set(UTILITY_TABLES):
            for fk in insp.get_foreign_keys(other):
                if fk.get("referred_table") in target_utility:
                    problems.append(
                        f"--wipe 會刪除 {fk['referred_table']}，但 {other} 有外鍵指向它；請人工處理"
                    )

    return {"tables": plans, "problems": problems, "warnings": warnings,
            "src_av": src_av, "tgt_av": tgt_av, "wipe": wipe, "on_conflict": on_conflict}


def print_plan(plan: dict, target_label: str) -> None:
    mode = "整批取代（--wipe）" if plan["wipe"] else f"保留既有資料，同主鍵{'覆寫' if plan['on_conflict']=='update' else '略過'}"
    say(f"目標庫：{target_label}")
    say(f"模式：{mode}")
    say("")
    say(f"  {'資料表':30s} {'來源筆數':>8s} {'目標現有':>8s} {'刪除':>6s} {'新增':>8s} {'覆寫':>6s} {'略過':>6s}")
    for p in plan["tables"]:
        say(f"  {p['name']:30s} {p['source_rows']:>8d} {p['target_before']:>8d} {p['delete']:>6d} "
            f"{len(p['insert_rows']):>8d} {len(p['update_rows']):>6d} {p['skipped']:>6d}")
    say("")
    for w in plan["warnings"]:
        say(f"⚠️  {w}")
    for pr in plan["problems"]:
        say(f"❌ {pr}")


def execute(engine: sa.engine.Engine, plan: dict) -> None:
    md = sa.MetaData()
    with engine.begin() as conn:  # 整批在一個交易內；任何錯誤就整批回滾
        tables = {p["name"]: sa.Table(p["name"], md, autoload_with=conn) for p in plan["tables"]}

        if plan["wipe"]:
            for p in reversed(plan["tables"]):
                conn.execute(tables[p["name"]].delete())
                say(f"  清空 {p['name']}")

        for p in plan["tables"]:
            t = tables[p["name"]]
            pk_cols = p["pk"]
            for r in p["update_rows"]:
                vals = {k: v for k, v in r.items() if k not in pk_cols}
                if vals:
                    conn.execute(t.update().where(*[t.c[c] == r[c] for c in pk_cols]).values(vals))
            rows = p["insert_rows"]
            for i in range(0, len(rows), 500):
                chunk = rows[i:i + 500]
                if chunk:
                    conn.execute(t.insert(), chunk)
            say(f"  寫入 {p['name']}：新增 {len(rows)}、覆寫 {len(p['update_rows'])}、略過 {p['skipped']}")

        if conn.dialect.name == "postgresql":
            for p in plan["tables"]:
                if not p["has_int_id"]:
                    continue
                seq = conn.execute(sa.text("SELECT pg_get_serial_sequence(:t, 'id')"),
                                   {"t": p["name"]}).scalar()
                if not seq:
                    say(f"  ⚠️  {p['name']}.id 沒有對應序列，未重設")
                    continue
                conn.execute(sa.text(
                    f"SELECT setval(:seq, COALESCE((SELECT MAX(id) FROM {p['name']}), 0) + 1, false)"
                ), {"seq": seq})
            say("  PostgreSQL 序列已重設為 MAX(id)+1")

        # 驗證：整批取代時，目標筆數必須等於來源筆數
        for p in plan["tables"]:
            n = conn.execute(sa.select(sa.func.count()).select_from(tables[p["name"]])).scalar()
            if plan["wipe"] and n != p["source_rows"]:
                raise RuntimeError(f"{p['name']} 匯入後筆數 {n} ≠ 來源 {p['source_rows']}，已回滾")


def cmd_import(args) -> int:
    in_dir = Path(args.input)
    manifest = load_manifest(in_dir)

    target_url = args.target or os.environ.get("TRANSFER_TARGET_URL")
    if not target_url:
        say("❌ 請用 --target 指定目標庫（或設定環境變數 TRANSFER_TARGET_URL）。")
        return 1
    tgt_u = normalize_url(target_url)
    tgt_id = identity(tgt_u)
    src_id = manifest["source"]

    protected = []
    for url in (args.protect or []) + ([os.environ["PORTAL_PROD_DATABASE_URL"]]
                                        if os.environ.get("PORTAL_PROD_DATABASE_URL") else []):
        protected.append(("受保護清單", identity(normalize_url(url))))

    reasons = guard_reasons(tgt_id, src_id, protected, allow_same_string=args.allow_same_url_string)
    if reasons:
        say("🛑 拒絕執行：")
        for r in reasons:
            say(f"   - {r}")
        say(f"   目標：{db_label(tgt_id)}")
        return 2

    engine = make_engine(target_url)
    label = db_label(tgt_id)
    with engine.connect() as conn:
        plan = build_plan(conn, manifest, in_dir, args.wipe, args.on_conflict, args.ignore_alembic)

    print_plan(plan, label)
    if plan["problems"]:
        say("")
        say("🛑 有問題未解決，未寫入任何資料。")
        return 1

    if args.dry_run:
        say("")
        say("（dry-run：未寫入任何資料）")
        return 0

    expect = db_name_for_confirm(tgt_id)
    if args.confirm != expect:
        say("")
        say(f"🛑 請加 --confirm {expect} 再執行（目前目標：{label}）。未寫入任何資料。")
        return 2

    say("")
    say("開始匯入…")
    try:
        execute(engine, plan)
    except Exception as e:  # noqa: BLE001
        say(f"❌ 匯入失敗，已整批回滾：{e}")
        return 1
    say("")
    say(f"✅ 匯入完成 → {label}")
    return 0


# ───────────────────────── CLI ─────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(description="水電管理（utility_*）資料匯出／匯入")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("export", help="匯出（只讀）")
    ex.add_argument("--source", help="來源 DATABASE_URL（預設讀 backend\\.env）")
    ex.add_argument("--out", required=True, help="輸出資料夾")
    ex.add_argument("--overwrite", action="store_true", help="資料夾已有檔案時覆寫")

    im = sub.add_parser("import", help="匯入到目標庫（預設只保留既有資料並略過衝突列）")
    im.add_argument("--in", dest="input", required=True, help="匯出資料夾（含 manifest.json）")
    im.add_argument("--target", help="目標 DATABASE_URL（或環境變數 TRANSFER_TARGET_URL）")
    im.add_argument("--wipe", action="store_true", help="先清空目標庫的 utility_* 表再匯入")
    im.add_argument("--on-conflict", choices=["skip", "update"], default="skip",
                    help="同主鍵已存在：skip 略過（預設）／update 用來源值覆寫")
    im.add_argument("--dry-run", action="store_true", help="只看報告，不寫入")
    im.add_argument("--confirm", help="目標庫的資料庫名稱（實際匯入必填，防止打錯庫）")
    im.add_argument("--protect", action="append", metavar="URL",
                    help="受保護的正式庫 URL（可重複；目標與之相同就拒絕）")
    im.add_argument("--ignore-alembic", action="store_true", help="允許 alembic 版本不同（不建議）")
    im.add_argument("--allow-same-url-string", action="store_true",
                    help="一次性覆寫：來源與目標 URL 字串相同時仍允許（僅在確認為不同機器時使用）")

    args = ap.parse_args()
    if args.cmd == "export":
        return cmd_export(args)
    return cmd_import(args)


if __name__ == "__main__":
    sys.exit(main())
