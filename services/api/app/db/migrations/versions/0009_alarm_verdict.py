"""what a nurse says an alarm was, and earlier alarms from the same number

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-29 14:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0009'
down_revision: str | None = '0008'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('escalation', sa.Column('verdict', sa.String(length=16), nullable=True))
    op.add_column('escalation', sa.Column('caller_code', sa.String(length=32), nullable=True))
    op.create_index(op.f('ix_escalation_caller_code'), 'escalation', ['caller_code'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_escalation_caller_code'), table_name='escalation')
    op.drop_column('escalation', 'caller_code')
    op.drop_column('escalation', 'verdict')
