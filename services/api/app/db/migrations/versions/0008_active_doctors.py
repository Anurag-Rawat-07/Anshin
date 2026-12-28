"""a doctor can stop seeing patients without losing the visits already booked

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-29 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0008'
down_revision: str | None = '0007'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'mock_practitioner',
        sa.Column('active', sa.Boolean(), server_default='true', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('mock_practitioner', 'active')
