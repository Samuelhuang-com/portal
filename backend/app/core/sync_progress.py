"""
同步進度登錄（2026-12-03）

模組在執行中把進度寫到這裡（例如每張表寫入完成就更新一次），
sync_tool 的 GUI 每 0.5 秒讀取一次，讓表格列「寫入一筆就顯示一筆」。
只在 sync_tool 行程內使用；以 threading.Lock 保護，執行緒安全。
"""
import threading
from datetime import datetime

_lock = threading.Lock()
_state: dict[str, dict] = {}


def start(module: str, total: int = 0) -> None:
    with _lock:
        _state[module] = {
            "total": total, "done": 0, "fetched": 0, "upserted": 0,
            "errors": 0, "detail": "", "started": datetime.now(),
        }


def update(module: str, **fields) -> None:
    with _lock:
        st = _state.get(module)
        if st is not None:
            st.update(fields)


def finish(module: str) -> None:
    with _lock:
        _state.pop(module, None)


def snapshot() -> dict[str, dict]:
    with _lock:
        return {k: dict(v) for k, v in _state.items()}
