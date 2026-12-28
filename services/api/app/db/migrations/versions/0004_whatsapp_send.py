"""real WhatsApp: Meta's message id, and the address of a reply to a number not on record

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28 14:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('outbox', sa.Column('to_address', sa.String(length=160), nullable=True))
    op.add_column('outbox', sa.Column('provider_message_id', sa.String(length=200), nullable=True))
    op.create_index(op.f('ix_outbox_provider_message_id'), 'outbox', ['provider_message_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_outbox_provider_message_id'), table_name='outbox')
    op.drop_column('outbox', 'provider_message_id')
    op.drop_column('outbox', 'to_address')
