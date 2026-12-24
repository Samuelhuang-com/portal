"""
商場／全棟週期巡檢 ORM Models（2026-12-25）

Ragic 來源（ap12.ragic.com/soutlet001/periodic-inspection）：
  site = mall  商場週期巡檢：/4 主管排定（主表）、/6 同仁執行（一個子項一筆）
  site = full  全棟週期巡檢：/8 主管排定（主表）、/9 同仁執行（一個子項一筆）

兩邊表單結構相同，共用一組資料表，以 site 區分；主鍵一律為「{site}_{Ragic Row ID}」。
  periodic_insp_batch    — 每月排程（主表）
  periodic_insp_item     — 子項（項目(子)），母項 = 樓層 + 項目(主)
  periodic_insp_worklog  — 子項底下的巡檢記錄（時間起訖、巡檢人員、照片）
"""
from sqlalchemy import Boolean, Column, DateTime, Float, Index, Integer, String, Text, func

from app.core.database import Base


class PeriodicInspBatch(Base):
    __tablename__ = "periodic_insp_batch"

    ragic_id     = Column(String(60), primary_key=True, comment="{site}_{Ragic Row ID}")
    site         = Column(String(10), nullable=False, default="", comment="mall / full")
    journal_no   = Column(String(80), nullable=False, default="", comment="編號，如 商週巡202612-001（編號月份不等於排程月份）")
    period_month = Column(String(10), nullable=False, default="", comment="排程月份 YYYY/MM")
    synced_at    = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("ix_periodic_insp_batch_site_month", "site", "period_month"),)


class PeriodicInspItem(Base):
    __tablename__ = "periodic_insp_item"

    ragic_id          = Column(String(60), primary_key=True, comment="{site}_{Ragic Row ID}")
    site              = Column(String(10), nullable=False, default="", comment="mall / full")
    batch_ragic_id    = Column(String(60), nullable=False, default="", comment="periodic_insp_batch.ragic_id")
    period_month      = Column(String(10), nullable=False, default="", comment="排程月份 YYYY/MM")
    seq_no            = Column(Integer, nullable=False, default=0, comment="項次")
    floor             = Column(String(50), nullable=False, default="", comment="樓層")
    parent_item       = Column(String(200), nullable=False, default="", comment="項目(主)＝母項")
    child_item        = Column(String(300), nullable=False, default="", comment="項目(子)＝子項")
    frequency         = Column(String(20), nullable=False, default="", comment="頻率：月/雙月/季/半年/年")
    exec_months_raw   = Column(String(100), nullable=False, default="", comment="執行月份原文")
    exec_months_json  = Column(Text, nullable=False, default="[]", comment="執行月份整數陣列 JSON")
    estimated_minutes = Column(Integer, nullable=False, default=0, comment="預估耗時（分鐘）")
    scheduled_date    = Column(String(10), nullable=False, default="", comment="排定日期 YYYY/MM/DD")
    schedule_end_date = Column(String(10), nullable=False, default="", comment="結束日期 YYYY/MM/DD")
    scheduler_name    = Column(String(200), nullable=False, default="", comment="排定人員")
    result_raw        = Column(String(200), nullable=False, default="", comment="運轉狀況(結果)")
    temperature       = Column(String(50), nullable=False, default="", comment="度數")
    humidity          = Column(String(50), nullable=False, default="", comment="濕數")
    note              = Column(Text, nullable=False, default="", comment="備註")
    work_hours        = Column(Float, nullable=True, comment="維修工時（Ragic 原值）")
    inspector_name    = Column(String(300), nullable=False, default="", comment="巡檢人員（巡檢記錄彙總）")
    start_time        = Column(String(30), nullable=False, default="", comment="最早開始時間")
    end_time          = Column(String(30), nullable=False, default="", comment="最晚結束時間")
    is_completed      = Column(Boolean, nullable=False, default=False, comment="每一筆巡檢記錄都有開始與結束時間")
    synced_at         = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_periodic_insp_item_site_month", "site", "period_month"),
        Index("ix_periodic_insp_item_batch", "batch_ragic_id"),
    )


class PeriodicInspWorklog(Base):
    __tablename__ = "periodic_insp_worklog"

    ragic_id      = Column(String(80), primary_key=True, comment="{item ragic_id}_{子表列 key}")
    item_ragic_id = Column(String(60), nullable=False, default="", comment="periodic_insp_item.ragic_id")
    seq_no        = Column(Integer, nullable=False, default=0, comment="項次")
    record_note   = Column(Text, nullable=False, default="", comment="巡檢記錄")
    start_time    = Column(String(30), nullable=False, default="", comment="時間開始")
    end_time      = Column(String(30), nullable=False, default="", comment="時間結束")
    staff_name    = Column(String(200), nullable=False, default="", comment="巡檢人員")
    images_json   = Column(Text, nullable=False, default="[]", comment="照片上傳 JSON")
    synced_at     = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("ix_periodic_insp_worklog_item", "item_ragic_id"),)
