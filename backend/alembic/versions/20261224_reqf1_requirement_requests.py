"""線上需求單：requirement_requests、requirement_request_files（reqf1，2026-12-24）

Revision ID: reqf1
Revises: ap3
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "reqf1"
down_revision: Union[str, None] = "ap3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    if "requirement_requests" not in tables:
        op.create_table(
            "requirement_requests",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("requirement_id", sa.Integer(),
                      sa.ForeignKey("requirements.id", ondelete="SET NULL"), nullable=True),
            sa.Column("company_id", sa.Integer(), nullable=False),
            sa.Column("company_name", sa.String(100), nullable=False, server_default=""),
            sa.Column("department_id", sa.Integer(), nullable=False),
            sa.Column("department_name", sa.String(100), nullable=False, server_default=""),
            sa.Column("requester_name", sa.String(60), nullable=False, server_default=""),
            sa.Column("kind", sa.String(10), nullable=False, server_default="modify"),
            sa.Column("module_key", sa.String(120), nullable=False, server_default=""),
            sa.Column("module_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("title", sa.String(200), nullable=False, server_default=""),
            sa.Column("content", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("it_reply", sa.Text(), nullable=True),
            sa.Column("created_by", sa.String(36), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_requirement_requests_requirement_id", "requirement_requests", ["requirement_id"])
        op.create_index("ix_requirement_requests_created_by", "requirement_requests", ["created_by"])
    if "requirement_request_files" not in tables:
        op.create_table(
            "requirement_request_files",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("request_id", sa.Integer(),
                      sa.ForeignKey("requirement_requests.id", ondelete="CASCADE"), nullable=False),
            sa.Column("orig_name", sa.String(255), nullable=False),
            sa.Column("stored_name", sa.String(80), nullable=False),
            sa.Column("content_type", sa.String(120), nullable=False, server_default="application/octet-stream"),
            sa.Column("size", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_requirement_request_files_request_id", "requirement_request_files", ["request_id"])


def downgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    if "requirement_request_files" in tables:
        op.drop_table("requirement_request_files")
    if "requirement_requests" in tables:
        op.drop_table("requirement_requests")
