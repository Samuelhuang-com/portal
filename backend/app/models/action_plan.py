"""行動計劃模組 Models（2027 資訊專案行動計畫）

- ActionPlanVersion   : 版本頭。status=draft 為編輯中草稿（每年度最多一筆）；
                        status=published 為「發布版本」快照，version_no 遞增。
- ActionPlanItem      : 版本內的一列項目。item_key 跨版本穩定，用來比對版本差異。
- ActionPlanItemMonth : 項目在某個 YYYY-MM 的狀態（planned 計畫 / done 完成）。
- ActionPlanChangeLog : 逐欄位修改紀錄（誰、何時、哪個部門、舊值→新值）。
"""
import uuid

from sqlalchemy import Column, Integer, String, Text, DateTime, Date, ForeignKey, Boolean, UniqueConstraint, Index
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.core.time import twnow


class ActionPlanVersion(Base):
    __tablename__ = "action_plan_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_year = Column(Integer, nullable=False, index=True)
    version_no = Column(Integer, nullable=True)  # 發布後才有值
    status = Column(String(12), nullable=False, default="draft")  # draft / published
    based_on_version_id = Column(Integer, ForeignKey("action_plan_versions.id", ondelete="SET NULL"), nullable=True)
    note = Column(Text, nullable=True)
    created_by = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False, default=twnow)
    published_by = Column(String(64), nullable=True)
    published_at = Column(DateTime, nullable=True)

    items = relationship("ActionPlanItem", back_populates="version", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("plan_year", "version_no", name="uq_action_plan_version_no"),
    )


class ActionPlanItem(Base):
    __tablename__ = "action_plan_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version_id = Column(Integer, ForeignKey("action_plan_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    item_key = Column(String(64), nullable=False)  # 例：S1-01（區段-項次），跨版本穩定
    section = Column(String(20), nullable=False)   # project / kpo / hold（資訊專案／KPO／暫緩區）
    item_no = Column(String(16), nullable=True)    # 原表項次，例 "1.0"、"7.1"
    name = Column(Text, nullable=False)
    weight = Column(String(16), nullable=True)     # 佔比（原表文字）
    company = Column(String(100), nullable=True)   # 公司別（取自 companies）
    need_dept = Column(String(64), nullable=True)  # 需求部門
    vendor = Column(String(128), nullable=True)    # 協發廠商
    approval_date = Column(String(32), nullable=True)  # 需求簽呈核准日（原表文字，保留格式）
    owner = Column(String(128), nullable=True)     # 專案負責人
    members = Column(Text, nullable=True)          # 專案成員
    owner_dept = Column(String(64), nullable=True) # 負責部門（分部門編輯權限依據）
    remark = Column(Text, nullable=True)
    sort_order = Column(Integer, nullable=False, default=0)

    version = relationship("ActionPlanVersion", back_populates="items")
    months = relationship("ActionPlanItemMonth", back_populates="item", cascade="all, delete-orphan")
    owners = relationship(
        "ActionPlanItemOwner", back_populates="item", cascade="all, delete-orphan",
        order_by="ActionPlanItemOwner.sort_order",
    )

    __table_args__ = (
        UniqueConstraint("version_id", "item_key", name="uq_action_plan_item_key"),
    )


class ActionPlanItemMonth(Base):
    __tablename__ = "action_plan_item_months"

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_id = Column(Integer, ForeignKey("action_plan_items.id", ondelete="CASCADE"), nullable=False, index=True)
    ym = Column(String(7), nullable=False)        # YYYY-MM
    state = Column(String(10), nullable=False)    # planned / done

    item = relationship("ActionPlanItem", back_populates="months")

    __table_args__ = (
        UniqueConstraint("item_id", "ym", name="uq_action_plan_item_month"),
        Index("ix_action_plan_item_month_ym", "ym"),
    )


class ActionPlanItemOwner(Base):
    """專案負責人（多筆）。原表的「英仕&淑靜」「英仕、安順」等字串會拆成多人，各自一筆。"""

    __tablename__ = "action_plan_item_owners"

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_id = Column(Integer, ForeignKey("action_plan_items.id", ondelete="CASCADE"), nullable=False, index=True)
    person = Column(String(64), nullable=False)   # 人員
    task = Column(String(200), nullable=True)     # 執行項目，例如「程式設計」，由人員自行輸入
    sort_order = Column(Integer, nullable=False, default=0)

    item = relationship("ActionPlanItem", back_populates="owners")


class ActionPlanChangeLog(Base):
    __tablename__ = "action_plan_change_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version_id = Column(Integer, ForeignKey("action_plan_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    item_key = Column(String(64), nullable=False)
    field = Column(String(64), nullable=False)    # 欄位名或 "month:YYYY-MM"
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    dept = Column(String(64), nullable=True)      # 編輯時所屬部門（可切換）
    changed_by = Column(String(64), nullable=True)
    changed_at = Column(DateTime, nullable=False, default=twnow)
