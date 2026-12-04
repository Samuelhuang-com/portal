"""
SQLAlchemy 同步 engine + session factory
（所有原有 router 使用 db.query() 同步 API，故維持同步模式）
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Session

from app.core.config import settings


# aiosqlite URL → 換回同步 sqlite driver
_db_url = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")


def pg_connect_args(db_url: str) -> dict:
    """
    PostgreSQL 連線參數（2026-10-07）：每條連線設定 idle_in_transaction_session_timeout。

    開了交易卻停住不動的連線（例如程式卡住、行程被暫停）會一直握著列鎖；
    設了之後超過 PG_IDLE_IN_TX_TIMEOUT_SEC 秒，PG 會自動結束它並 rollback。
    非 PostgreSQL 或設定為 0 時回傳 {}（不改變任何行為）。
    """
    if not db_url.startswith("postgresql"):
        return {}
    sec = int(settings.PG_IDLE_IN_TX_TIMEOUT_SEC or 0)
    if sec <= 0:
        return {}
    return {"options": f"-c idle_in_transaction_session_timeout={sec * 1000}"}

engine = create_engine(
    _db_url,
    echo=settings.DEBUG,
    connect_args=(
        {
            "check_same_thread": False,
            # OneDrive/網路磁碟鎖定時等待最多 60 秒
            # （purchase sync 批次間有 3s 休眠，需要足夠的等待時間）
            "timeout": 60,
        }
        if "sqlite" in _db_url
        else pg_connect_args(_db_url)
    ),
    pool_pre_ping=True,
)

# 同步停止（2026-12-03）：sync_tool 按「■ 停止同步」後，「新的」SQL 在送出前被攔下；
# 正在資料庫執行中的 SQL 不受影響、會正常完成。旗標只在 sync_tool 行程內設定。
from app.core import sync_stop as _sync_stop  # noqa: E402


@event.listens_for(engine, "before_cursor_execute")
def _block_new_sql_after_sync_stop(conn, cursor, statement, parameters, context, executemany):
    _sync_stop.check_stop()


# 啟用 WAL（Write-Ahead Logging）模式：
#   - 讀寫互不阻塞（讀不擋寫、寫不擋讀）
#   - 大幅降低 "database is locked" 機率
#   - synchronous=NORMAL：WAL 下安全且速度更快
if "sqlite" in _db_url:
    @event.listens_for(engine, "connect")
    def _set_sqlite_wal(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        # 多個 scheduler job 同時寫入時，等待最多 30 秒再回報 locked
        # busy_timeout 與 connect_args timeout 對齊（都是 60 秒）
        # 避免長批次 sync（purchase 約 67s）觸發不必要的 locked 錯誤
        cursor.execute("PRAGMA busy_timeout=60000")
        # WAL checkpoint 每 2000 頁才自動觸發（預設 1000），
        # 減少 sync_tool 批次寫入中途被 checkpoint 阻塞的機率
        cursor.execute("PRAGMA wal_autocheckpoint=2000")
        cursor.close()

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI Depends — 同步 Session，每個 request 一個 session。"""
    db: Session = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
