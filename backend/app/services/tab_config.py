"""
頁簽設定（共用）— 名稱、顯示／隱藏、順序。2026-12-22 新增 order 欄位。

★ 共用聲明：戰情 KPI（routers/war_room.py，key war_room.tab_config）與
  集團決策 Dashboard（routers/exec_work_table.py，key exec_work_dashboard.tab_config）共用本檔。
  存在 system_settings（JSON），以「設定 key」區分各模組；不需 migration。
  各模組的權限（讀取／儲存）由各自的 router 決定，本檔只負責讀寫與驗證。
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Optional

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models.system_setting import SystemSetting

LABEL_MAX = 30


class TabConfigBody(BaseModel):
    labels: dict[str, Optional[str]] = {}
    hidden: list[str] = []
    order: list[str] = []
    # 功能開關（key → 是否開啟）；None＝呼叫端沒送，保留已存的值
    options: Optional[dict[str, bool]] = None


def _dedupe(keys: Iterable[str]) -> list[str]:
    seen: list[str] = []
    for k in keys:
        if k not in seen:
            seen.append(k)
    return seen


def load_tab_config(db: Session, setting_key: str, tab_keys: tuple[str, ...],
                    default_hidden: tuple[str, ...],
                    option_keys: tuple[str, ...] = ()) -> dict[str, Any]:
    """option_keys＝該模組的功能開關；沒有紀錄一律視為關閉。"""
    row = db.get(SystemSetting, setting_key)
    if row is None or not row.value:
        return {"labels": {}, "hidden": list(default_hidden), "order": [],
                "options": {k: False for k in option_keys}, "updated_at": None, "updated_by": None}
    try:
        data = json.loads(row.value)
    except Exception:
        data = {}
    labels = data.get("labels") or {}
    updated_at = getattr(row, "updated_at", None)
    options = data.get("options") or {}
    return {
        "options": {k: options.get(k) is True for k in option_keys},
        "labels": {k: v for k, v in labels.items() if k in tab_keys and isinstance(v, str)},
        "hidden": [k for k in (data.get("hidden") or []) if k in tab_keys],
        "order": _dedupe(k for k in (data.get("order") or []) if k in tab_keys),
        "updated_at": updated_at.isoformat() if updated_at else None,
        "updated_by": row.updated_by,
    }


def save_tab_config(db: Session, setting_key: str, body: TabConfigBody, tab_keys: tuple[str, ...],
                    who: str, option_keys: tuple[str, ...] = ()) -> dict[str, Any]:
    labels: dict[str, str] = {}
    for k, v in body.labels.items():
        if k not in tab_keys:
            continue
        val = (v or "").strip()[:LABEL_MAX]
        if val:
            labels[k] = val
    hidden = sorted({k for k in body.hidden if k in tab_keys})
    if set(tab_keys) <= set(hidden):
        raise HTTPException(status_code=422, detail="至少需要保留一個頁簽")
    order = _dedupe(k for k in body.order if k in tab_keys)
    payload: dict[str, Any] = {"labels": labels, "hidden": hidden, "order": order}
    if option_keys:
        src = body.options
        if src is None:
            src = load_tab_config(db, setting_key, tab_keys, (), option_keys)["options"]
        payload["options"] = {k: src.get(k) is True for k in option_keys}
    txt = json.dumps(payload, ensure_ascii=False)
    row = db.get(SystemSetting, setting_key)
    if row:
        row.value, row.updated_by = txt, who
    else:
        db.add(SystemSetting(key=setting_key, value=txt, updated_by=who))
    db.commit()
    return load_tab_config(db, setting_key, tab_keys, (), option_keys)
