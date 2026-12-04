"""
同步停止旗標（2026-12-03）

sync_tool.py 按「■ 停止同步」→ request_stop()：
  - 之後「新的」SQL 在送出前被 database.py 的 before_cursor_execute 攔下，拋出 SyncStopped；
  - 已經在資料庫執行中的 SQL 不會被中斷，會正常完成；
  - 模組可在迴圈邊界呼叫 is_stop_requested() 提早結束（例如不再呼叫 Ragic API）。

旗標只存在於 sync_tool 行程（同一個 Python 行程內），後端 FastAPI 行程永遠不會設定它，
所以後端的排程與 API 不受影響。每次全體同步結束時由 sync_tool 呼叫 clear() 歸零。
"""
import threading

_stop_event = threading.Event()


class SyncStopped(RuntimeError):
    """同步被使用者要求停止。"""


def request_stop() -> None:
    _stop_event.set()


def clear() -> None:
    _stop_event.clear()


def is_stop_requested() -> bool:
    return _stop_event.is_set()


def check_stop() -> None:
    if _stop_event.is_set():
        raise SyncStopped("使用者要求停止同步")
