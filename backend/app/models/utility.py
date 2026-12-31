"""
商場與飯店水電管理（Utility Billing）ORM Models — docs/SPEC_utility_billing.md §8

主庫（app.core.database.Base），表由 Alembic utl1 建（開發環境另由啟動時 create_all 補建）。

資料表：
  utility_meters            電錶／水錶主檔（含大西瓜位置、倍率、抄表路線與順序、對應 Excel 欄位）
  utility_params            參數（比例、單價、門檻；key＋生效月份）
  utility_sessions          抄表場次（期別＋任務＋日期）
  utility_readings          讀數（一錶一場次一筆；保存錶面值、累計值、驗證結果、來源）
  utility_bills             台電／台水帳單（明細存 JSON）
  utility_monthly_inputs    每月其他輸入（營業資料、人工覆寫值），key-value
  utility_ev_daily          充電樁每日電量（源點平台匯入）
  utility_closes            月結（狀態＋計算結果快照）
  utility_excel_checkpoints 現行 Excel 對數檢查點（匯入時寫入，Portal 計算結果逐項比對）
  utility_audit_logs        修改紀錄

所有「輸入」欄位都有 source_ref：Excel 匯入時記錄「檔案｜Sheet!儲存格」，人工輸入時為 NULL。
"""
from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint, func,
)

from app.core.database import Base

METER_KINDS = ("power", "water", "ac_box", "tenant_power", "tenant_water", "external")
SIDES = ("shared", "mall", "hotel", "external")
TASK_TYPES = (
    "building",      # 全棟定期抄表（1、15、25 日、月底）
    "tenant_power",  # 專櫃電抄表（25 日；2026-12-01 由 tenant 拆分）
    "tenant_water",  # 專櫃水抄表（25 日；2026-12-01 由 tenant 拆分）
    "tenant_mid",    # 專櫃季節切換加抄（5/15、10/15）
    "external",      # 基地台抄表（25 日）
    "water_bill",    # 台水計費讀數（飯店抄，帳單迄日）
)
SESSION_STATUSES = ("draft", "submitted", "locked")


class UtilityMeter(Base):
    __tablename__ = "utility_meters"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    code          = Column(String(40), nullable=False, unique=True, comment="錶號，如 ACB1、T-E:1-01:MGL")
    name          = Column(String(120), nullable=False)
    kind          = Column(String(20), nullable=False, comment="power/water/ac_box/tenant_power/tenant_water/external")
    side          = Column(String(20), nullable=False, default="shared", server_default="shared")
    parent_code   = Column(String(40), nullable=True, comment="大西瓜上層錶")
    group_key     = Column(String(30), nullable=True, comment="thai6/hotel_sub/public/acbox/ext/tenant…")
    multiplier    = Column(Numeric(12, 4), nullable=False, default=1, server_default="1")
    max_reading   = Column(Numeric(16, 2), nullable=True, comment="錶面最大值（判斷跨一輪）")
    decimals      = Column(Integer, nullable=False, default=0, server_default="0")
    floor         = Column(String(20), nullable=True)
    location      = Column(String(120), nullable=True)
    route         = Column(String(30), nullable=False, default="building", server_default="building",
                           comment="抄表路線＝task_type")
    route_seq     = Column(Integer, nullable=False, default=0, server_default="0")
    is_taipower   = Column(Boolean, nullable=False, default=False, server_default="false")
    tenant_code   = Column(String(40), nullable=True, comment="櫃位（專櫃錶）")
    brand_name    = Column(String(120), nullable=True)
    billing_group = Column(String(40), nullable=True, comment="收費群組（同群組一起計價）")
    price_summer    = Column(Numeric(10, 4), nullable=True, comment="夏月單價（專櫃／對外）")
    price_nonsummer = Column(Numeric(10, 4), nullable=True, comment="非夏月單價")
    active_from     = Column(String(7), nullable=True, comment="生效月份 YYYY-MM（空＝一直有效）")
    active_to       = Column(String(7), nullable=True, comment="最後有效月份 YYYY-MM（停用＝設定此欄；空＝使用中）")
    deduct_group  = Column(String(40), nullable=True,
                           comment="此錶用量同時從另一收費群組扣除（例：九華樓新增電表從驢子扣）")
    fee_round     = Column(Boolean, nullable=False, default=True, server_default="true",
                           comment="收費是否 ROUND 到元（泰市場分錶為否）")
    allow_zero    = Column(Boolean, nullable=False, default=False, server_default="false")
    is_active     = Column(Boolean, nullable=False, default=True, server_default="true")
    excel_ref     = Column(String(300), nullable=True, comment="現行 Excel 對應：檔案｜Sheet!欄")
    notes         = Column(Text, nullable=True)
    created_at    = Column(DateTime, nullable=False, server_default=func.now())
    updated_at    = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class UtilityParam(Base):
    __tablename__ = "utility_params"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    key            = Column(String(60), nullable=False)
    effective_from = Column(String(7), nullable=False, comment="YYYY-MM 起生效")
    value_num      = Column(Numeric(18, 6), nullable=True)
    value_text     = Column(String(200), nullable=True)
    label          = Column(String(120), nullable=True)
    source_ref     = Column(String(300), nullable=True)
    updated_by     = Column(String(120), nullable=True)
    updated_at     = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("key", "effective_from", name="uq_utility_param_key_from"),)


class UtilitySession(Base):
    __tablename__ = "utility_sessions"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    period         = Column(String(7), nullable=False, comment="YYYY-MM")
    task_type      = Column(String(20), nullable=False)
    read_date      = Column(Date, nullable=False)
    is_month_end   = Column(Boolean, nullable=False, default=False, server_default="false",
                            comment="本期計算用的月結讀數（全棟＝月底；專櫃／基地台＝25 日）")
    status         = Column(String(20), nullable=False, default="draft", server_default="draft")
    submitted_by   = Column(String(120), nullable=True)
    submitted_at   = Column(DateTime, nullable=True)
    notes          = Column(Text, nullable=True)
    created_at     = Column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("task_type", "read_date", name="uq_utility_session_task_date"),
        Index("ix_utility_sessions_period", "period"),
    )


class UtilityReading(Base):
    __tablename__ = "utility_readings"

    id                = Column(Integer, primary_key=True, autoincrement=True)
    session_id        = Column(Integer, ForeignKey("utility_sessions.id", ondelete="CASCADE"), nullable=False)
    meter_id          = Column(Integer, ForeignKey("utility_meters.id", ondelete="RESTRICT"), nullable=False)
    face_value        = Column(Numeric(16, 2), nullable=True, comment="錶面讀數（人員輸入）")
    cumulative_value  = Column(Numeric(18, 2), nullable=True, comment="累計值（含跨輪換算）")
    rollover          = Column(Boolean, nullable=False, default=False, server_default="false")
    unreadable_reason = Column(String(120), nullable=True)
    status            = Column(String(10), nullable=False, default="empty", server_default="empty",
                               comment="empty/ok/warn/error/unreadable")
    warn_codes        = Column(String(200), nullable=True)
    note              = Column(Text, nullable=True)
    source_ref        = Column(String(300), nullable=True)
    entered_by        = Column(String(120), nullable=True)
    entered_at        = Column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("session_id", "meter_id", name="uq_utility_reading_session_meter"),
        Index("ix_utility_readings_meter", "meter_id"),
    )


class UtilityBill(Base):
    __tablename__ = "utility_bills"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    period      = Column(String(7), nullable=False)
    bill_type   = Column(String(10), nullable=False, comment="power/water")
    data        = Column(JSON, nullable=True, comment="帳單明細（欄位見 utility_service.BILL_FIELDS）")
    source_refs = Column(JSON, nullable=True, comment="欄位 → Excel 來源")
    updated_by  = Column(String(120), nullable=True)
    updated_at  = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("period", "bill_type", name="uq_utility_bill_period_type"),)


class UtilityMonthlyInput(Base):
    __tablename__ = "utility_monthly_inputs"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    period     = Column(String(7), nullable=False)
    key        = Column(String(60), nullable=False)
    value_num  = Column(Numeric(18, 4), nullable=True)
    value_text = Column(String(300), nullable=True)
    note       = Column(Text, nullable=True)
    source_ref = Column(String(300), nullable=True)
    updated_by = Column(String(120), nullable=True)
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("period", "key", name="uq_utility_input_period_key"),)


class UtilityInputItem(Base):
    """營業與其他資料的項目清單：名稱覆寫、顯示順序、使用者新增的項目（is_custom）。"""
    __tablename__ = "utility_input_items"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    key           = Column(String(60), nullable=False, unique=True)
    label         = Column(String(120), nullable=False)
    default_label = Column(String(120), nullable=True)
    sort_order    = Column(Integer, nullable=False, default=0)
    is_custom     = Column(Boolean, nullable=False, default=False)
    updated_by    = Column(String(120), nullable=True)
    updated_at    = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class UtilityEvDaily(Base):
    __tablename__ = "utility_ev_daily"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    period      = Column(String(7), nullable=False)
    day         = Column(Date, nullable=False)
    kwh         = Column(Numeric(12, 3), nullable=False, default=0, server_default="0")
    source_ref  = Column(String(300), nullable=True)

    __table_args__ = (UniqueConstraint("day", name="uq_utility_ev_day"), Index("ix_utility_ev_period", "period"))


class UtilityClose(Base):
    __tablename__ = "utility_closes"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    period       = Column(String(7), nullable=False, unique=True)
    status       = Column(String(20), nullable=False, default="open", server_default="open", comment="open/closed")
    result       = Column(JSON, nullable=True, comment="月結當下的計算結果快照（nodes）")
    closed_by    = Column(String(120), nullable=True)
    closed_at    = Column(DateTime, nullable=True)
    reopen_reason = Column(Text, nullable=True)


class UtilityCloseVersion(Base):
    """歷次月結版本（2026-11-29 21:36）：每次月結存一版，解鎖時記錄解鎖人與原因；「月結與請款」頁可比較任兩版差異。"""
    __tablename__ = "utility_close_versions"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    period        = Column(String(7), nullable=False)
    version_no    = Column(Integer, nullable=False)
    result        = Column(JSON, nullable=True, comment="該次月結的計算結果快照（nodes）")
    closed_by     = Column(String(120), nullable=True)
    closed_at     = Column(DateTime, nullable=True)
    close_note    = Column(Text, nullable=True, comment="月結說明（選填）")
    reopened_by   = Column(String(120), nullable=True)
    reopened_at   = Column(DateTime, nullable=True)
    reopen_reason = Column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("period", "version_no", name="uq_utility_close_ver"),
                      Index("ix_utility_close_ver_period", "period"))


class UtilityExcelCheckpoint(Base):
    __tablename__ = "utility_excel_checkpoints"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    period      = Column(String(7), nullable=False)
    node_key    = Column(String(80), nullable=False, comment="Portal 計算節點")
    label       = Column(String(160), nullable=False)
    excel_file  = Column(String(200), nullable=False)
    excel_cell  = Column(String(120), nullable=False, comment="Sheet!儲存格")
    excel_value = Column(Numeric(20, 6), nullable=True)
    tolerance   = Column(Numeric(12, 6), nullable=False, default=0.5, server_default="0.5")
    known_diff  = Column(Text, nullable=True, comment="已知差異原因（Excel 抄錯、手改值等）")

    __table_args__ = (UniqueConstraint("period", "node_key", "excel_cell", name="uq_utility_ckpt"),)


class UtilityAuditLog(Base):
    __tablename__ = "utility_audit_logs"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    entity     = Column(String(40), nullable=False)
    entity_id  = Column(String(60), nullable=False)
    field      = Column(String(60), nullable=True)
    old_value  = Column(Text, nullable=True)
    new_value  = Column(Text, nullable=True)
    reason     = Column(Text, nullable=True)
    user_name  = Column(String(120), nullable=True)
    at         = Column(DateTime, nullable=False, server_default=func.now())


class UtilityTenantPrice(Base):
    """專櫃單價版本：每個生效月份一筆；計費依該月適用的版本（2026-11-30 18:40）。"""
    __tablename__ = "utility_tenant_prices"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    tenant_code     = Column(String(40), nullable=False, index=True)
    effective_from  = Column(String(7), nullable=False, comment="生效月份 YYYY-MM")
    price_summer    = Column(Numeric(10, 4), nullable=True)
    price_nonsummer = Column(Numeric(10, 4), nullable=True)
    water_price     = Column(Numeric(10, 4), nullable=True)
    updated_by      = Column(String(120), nullable=True)
    updated_at      = Column(DateTime, nullable=False, server_default=func.now())


class UtilityTenantWaterPrice(Base):
    """專櫃水單價版本：生效日到「年月日」（2026-12-01 裁示，獨立於電費的月份版本）。
    計費：依該期「期末抄表日」取生效日不晚於它的最新版本。"""
    __tablename__ = "utility_tenant_water_prices"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    tenant_code     = Column(String(40), nullable=False, index=True)
    effective_date  = Column(Date, nullable=False, comment="生效日 YYYY-MM-DD")
    water_price     = Column(Numeric(10, 4), nullable=True)
    updated_by      = Column(String(120), nullable=True)
    updated_at      = Column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (UniqueConstraint("tenant_code", "effective_date", name="uq_tenant_water_price_from"),)


class UtilityTenantName(Base):
    """專櫃名稱版本：名稱依生效月份變更（2026-12-08）。某月份的名稱＝該月份（含）以前最近的版本；
    早於第一筆版本的月份沿用最早版本。同一專櫃同一生效月份只會有一筆（同月覆寫）。"""
    __tablename__ = "utility_tenant_names"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    tenant_code    = Column(String(40), nullable=False, index=True)
    effective_from = Column(String(7), nullable=False, comment="生效月份 YYYY-MM")
    brand_name     = Column(String(120), nullable=True)
    updated_by     = Column(String(120), nullable=True)
    updated_at     = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("tenant_code", "effective_from", name="uq_tenant_name_from"),)


class UtilityKpiMonthly(Base):
    """飯店商場電費指標總表（2026-12-09）：2019–2025 月度數字，自 Excel「飯店商場電費指標總表-Fion更新」匯入，
    data 以欄位字母（B..AD）為鍵保存 Excel 快取值。2026 不存於此表，由計算引擎即時算出（已月結者用月結快照）。"""
    __tablename__ = "utility_kpi_monthly"

    id     = Column(Integer, primary_key=True, autoincrement=True)
    year   = Column(Integer, nullable=False)
    month  = Column(Integer, nullable=False)
    data   = Column(JSON, nullable=False)
    source = Column(String(60), nullable=False, default="excel-import")

    __table_args__ = (UniqueConstraint("year", "month", name="uq_kpi_year_month"),)


class UtilityReportCell(Base):
    """水電統計及請款附件的五張工作表，逐格保存（2026-12-31）。

    歷年值與公式由附件匯入（source＝attachment）；2026 年起的輸入格於抄表、帳單等資料存檔後由 Portal 寫入
    （source＝portal），沒有 Portal 來源的格可手動輸入（source＝manual）。畫面與匯出都只讀這張表。"""
    __tablename__ = "utility_report_cells"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    sheet      = Column(String(20), nullable=False)               # 工作表代號（utility_report_book.SHEETS）
    cell       = Column(String(10), nullable=False)               # 例：B70
    period     = Column(String(7), nullable=True)                 # 2026 年起的月份格才有
    formula    = Column(Text, nullable=True)
    value_num  = Column(Float, nullable=True)
    value_text = Column(Text, nullable=True)                      # 文字，或 #DIV/0! 等錯誤值
    source     = Column(String(12), nullable=False, default="attachment", server_default="attachment")
    portal_num = Column(Float, nullable=True)                     # 最近一次看到的 Portal 值
    note       = Column(String(300), nullable=True)
    updated_by = Column(String(120), nullable=True)
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("sheet", "cell", name="uq_utility_report_cell"),
                      Index("ix_utility_report_cell_period", "period"))
