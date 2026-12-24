"""
線上需求單（2026-12-24）：使用者在 Portal 填寫的需求規格。

一張需求單建立時同步建立一筆 requirements（開發統計「需求」，REQ-xxxx），
處理狀態以 requirements.status 為唯一來源；本表只存使用者填寫的內容與資訊部回覆。
公司／部門存 id 與當下名稱（主檔改名後，舊單仍顯示填寫當時的名稱）。
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from app.core.database import Base


class RequirementRequest(Base):
    __tablename__ = "requirement_requests"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    requirement_id   = Column(Integer, ForeignKey("requirements.id", ondelete="SET NULL"), nullable=True, index=True)
    company_id       = Column(Integer, nullable=False)
    company_name     = Column(String(100), nullable=False, default="")
    department_id    = Column(Integer, nullable=False)
    department_name  = Column(String(100), nullable=False, default="")
    requester_name   = Column(String(60), nullable=False, default="")
    kind             = Column(String(10), nullable=False, default="modify", comment="modify／new")
    module_key       = Column(String(120), nullable=False, default="", comment="修改現行模組時的選單路徑；新增時為空")
    module_name      = Column(String(120), nullable=False, default="")
    title            = Column(String(200), nullable=False, default="")
    content          = Column(Text, nullable=False, default="{}", comment="表單其餘欄位（JSON）")
    it_reply         = Column(Text, nullable=True, comment="資訊部回覆／待確認事項")
    created_by       = Column(String(36), nullable=False, index=True, comment="users.id")
    created_at       = Column(DateTime, nullable=False)
    updated_at       = Column(DateTime, nullable=False)


class RequirementRequestFile(Base):
    __tablename__ = "requirement_request_files"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    request_id   = Column(Integer, ForeignKey("requirement_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    orig_name    = Column(String(255), nullable=False)
    stored_name  = Column(String(80), nullable=False)
    content_type = Column(String(120), nullable=False, default="application/octet-stream")
    size         = Column(Integer, nullable=False, default=0)
    uploaded_at  = Column(DateTime, nullable=False)
