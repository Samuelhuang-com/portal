"""商場與飯店水電管理：新增 utility_* 十張表（2026-11-29）

Revision ID: utl1
Revises: lpt1
Create Date: 2026-11-29

對應 app/models/utility.py、docs/SPEC_utility_billing.md §7。
PostgreSQL 方言，冪等（表已存在就跳過，例如啟動時 create_all 先建好）。
只新增表，不動任何既有表。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision: str = "utl1"
down_revision: Union[str, None] = "lpt1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ['utility_audit_logs', 'utility_bills', 'utility_closes', 'utility_ev_daily', 'utility_excel_checkpoints', 'utility_meters', 'utility_monthly_inputs', 'utility_params', 'utility_sessions', 'utility_readings']


def upgrade() -> None:
    existing = set(inspect(op.get_bind()).get_table_names())
    created: set[str] = set()
    if 'utility_audit_logs' not in existing:
        op.create_table('utility_audit_logs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('entity', sa.String(length=40), nullable=False),
        sa.Column('entity_id', sa.String(length=60), nullable=False),
        sa.Column('field', sa.String(length=60), nullable=True),
        sa.Column('old_value', sa.Text(), nullable=True),
        sa.Column('new_value', sa.Text(), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('user_name', sa.String(length=120), nullable=True),
        sa.Column('at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        created.add('utility_audit_logs')
    if 'utility_bills' not in existing:
        op.create_table('utility_bills',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('bill_type', sa.String(length=10), nullable=False, comment='power/water'),
        sa.Column('data', sa.JSON(), nullable=True, comment='帳單明細（欄位見 utility_service.BILL_FIELDS）'),
        sa.Column('source_refs', sa.JSON(), nullable=True, comment='欄位 → Excel 來源'),
        sa.Column('updated_by', sa.String(length=120), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('period', 'bill_type', name='uq_utility_bill_period_type')
        )
        created.add('utility_bills')
    if 'utility_closes' not in existing:
        op.create_table('utility_closes',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='open', nullable=False, comment='open/closed'),
        sa.Column('result', sa.JSON(), nullable=True, comment='月結當下的計算結果快照（nodes）'),
        sa.Column('closed_by', sa.String(length=120), nullable=True),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.Column('reopen_reason', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('period')
        )
        created.add('utility_closes')
    if 'utility_ev_daily' not in existing:
        op.create_table('utility_ev_daily',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('kwh', sa.Numeric(precision=12, scale=3), server_default='0', nullable=False),
        sa.Column('source_ref', sa.String(length=300), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('day', name='uq_utility_ev_day')
        )
        created.add('utility_ev_daily')
    if 'utility_ev_daily' in created:
        op.create_index('ix_utility_ev_period', 'utility_ev_daily', ['period'], unique=False)
    if 'utility_excel_checkpoints' not in existing:
        op.create_table('utility_excel_checkpoints',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('node_key', sa.String(length=80), nullable=False, comment='Portal 計算節點'),
        sa.Column('label', sa.String(length=160), nullable=False),
        sa.Column('excel_file', sa.String(length=200), nullable=False),
        sa.Column('excel_cell', sa.String(length=120), nullable=False, comment='Sheet!儲存格'),
        sa.Column('excel_value', sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column('tolerance', sa.Numeric(precision=12, scale=6), server_default='0.5', nullable=False),
        sa.Column('known_diff', sa.Text(), nullable=True, comment='已知差異原因（Excel 抄錯、手改值等）'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('period', 'node_key', 'excel_cell', name='uq_utility_ckpt')
        )
        created.add('utility_excel_checkpoints')
    if 'utility_meters' not in existing:
        op.create_table('utility_meters',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('code', sa.String(length=40), nullable=False, comment='錶號，如 ACB1、T-E:1-01:MGL'),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False, comment='power/water/ac_box/tenant_power/tenant_water/external'),
        sa.Column('side', sa.String(length=20), server_default='shared', nullable=False),
        sa.Column('parent_code', sa.String(length=40), nullable=True, comment='大西瓜上層錶'),
        sa.Column('group_key', sa.String(length=30), nullable=True, comment='thai6/hotel_sub/public/acbox/ext/tenant…'),
        sa.Column('multiplier', sa.Numeric(precision=12, scale=4), server_default='1', nullable=False),
        sa.Column('max_reading', sa.Numeric(precision=16, scale=2), nullable=True, comment='錶面最大值（判斷跨一輪）'),
        sa.Column('decimals', sa.Integer(), server_default='0', nullable=False),
        sa.Column('floor', sa.String(length=20), nullable=True),
        sa.Column('location', sa.String(length=120), nullable=True),
        sa.Column('route', sa.String(length=30), server_default='building', nullable=False, comment='抄表路線＝task_type'),
        sa.Column('route_seq', sa.Integer(), server_default='0', nullable=False),
        sa.Column('is_taipower', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('tenant_code', sa.String(length=40), nullable=True, comment='櫃位（專櫃錶）'),
        sa.Column('brand_name', sa.String(length=120), nullable=True),
        sa.Column('billing_group', sa.String(length=40), nullable=True, comment='收費群組（同群組一起計價）'),
        sa.Column('price_summer', sa.Numeric(precision=10, scale=4), nullable=True, comment='夏月單價（專櫃／對外）'),
        sa.Column('price_nonsummer', sa.Numeric(precision=10, scale=4), nullable=True, comment='非夏月單價'),
        sa.Column('deduct_group', sa.String(length=40), nullable=True, comment='此錶用量同時從另一收費群組扣除（例：九華樓新增電表從驢子扣）'),
        sa.Column('fee_round', sa.Boolean(), server_default='true', nullable=False, comment='收費是否 ROUND 到元（泰市場分錶為否）'),
        sa.Column('allow_zero', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('excel_ref', sa.String(length=300), nullable=True, comment='現行 Excel 對應：檔案｜Sheet!欄'),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code')
        )
        created.add('utility_meters')
    if 'utility_monthly_inputs' not in existing:
        op.create_table('utility_monthly_inputs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('key', sa.String(length=60), nullable=False),
        sa.Column('value_num', sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column('value_text', sa.String(length=300), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('source_ref', sa.String(length=300), nullable=True),
        sa.Column('updated_by', sa.String(length=120), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('period', 'key', name='uq_utility_input_period_key')
        )
        created.add('utility_monthly_inputs')
    if 'utility_params' not in existing:
        op.create_table('utility_params',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('key', sa.String(length=60), nullable=False),
        sa.Column('effective_from', sa.String(length=7), nullable=False, comment='YYYY-MM 起生效'),
        sa.Column('value_num', sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column('value_text', sa.String(length=200), nullable=True),
        sa.Column('label', sa.String(length=120), nullable=True),
        sa.Column('source_ref', sa.String(length=300), nullable=True),
        sa.Column('updated_by', sa.String(length=120), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('key', 'effective_from', name='uq_utility_param_key_from')
        )
        created.add('utility_params')
    if 'utility_sessions' not in existing:
        op.create_table('utility_sessions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False, comment='YYYY-MM'),
        sa.Column('task_type', sa.String(length=20), nullable=False),
        sa.Column('read_date', sa.Date(), nullable=False),
        sa.Column('is_month_end', sa.Boolean(), server_default='false', nullable=False, comment='本期計算用的月結讀數（全棟＝月底；專櫃／基地台＝25 日）'),
        sa.Column('status', sa.String(length=20), server_default='draft', nullable=False),
        sa.Column('submitted_by', sa.String(length=120), nullable=True),
        sa.Column('submitted_at', sa.DateTime(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('task_type', 'read_date', name='uq_utility_session_task_date')
        )
        created.add('utility_sessions')
    if 'utility_sessions' in created:
        op.create_index('ix_utility_sessions_period', 'utility_sessions', ['period'], unique=False)
    if 'utility_readings' not in existing:
        op.create_table('utility_readings',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=False),
        sa.Column('meter_id', sa.Integer(), nullable=False),
        sa.Column('face_value', sa.Numeric(precision=16, scale=2), nullable=True, comment='錶面讀數（人員輸入）'),
        sa.Column('cumulative_value', sa.Numeric(precision=18, scale=2), nullable=True, comment='累計值（含跨輪換算）'),
        sa.Column('rollover', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('unreadable_reason', sa.String(length=120), nullable=True),
        sa.Column('status', sa.String(length=10), server_default='empty', nullable=False, comment='empty/ok/warn/error/unreadable'),
        sa.Column('warn_codes', sa.String(length=200), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('source_ref', sa.String(length=300), nullable=True),
        sa.Column('entered_by', sa.String(length=120), nullable=True),
        sa.Column('entered_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['meter_id'], ['utility_meters.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['session_id'], ['utility_sessions.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('session_id', 'meter_id', name='uq_utility_reading_session_meter')
        )
        created.add('utility_readings')
    if 'utility_readings' in created:
        op.create_index('ix_utility_readings_meter', 'utility_readings', ['meter_id'], unique=False)


def downgrade() -> None:
    existing = set(inspect(op.get_bind()).get_table_names())
    for name in ["utility_readings", "utility_sessions", "utility_audit_logs", "utility_bills", "utility_closes",
                 "utility_ev_daily", "utility_excel_checkpoints", "utility_monthly_inputs", "utility_params", "utility_meters"]:
        if name in existing:
            op.drop_table(name)
