"""unknown callers: patient idempotency key, chat messages without a patient

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-27 16:30:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('patient', sa.Column('idempotency_key', sa.String(length=80), nullable=True))
    op.create_unique_constraint(None, 'patient', ['idempotency_key'])
    op.add_column('sim_message', sa.Column('identity_id', sa.String(length=40), nullable=True))
    op.create_index(op.f('ix_sim_message_identity_id'), 'sim_message', ['identity_id'], unique=False)
    op.create_foreign_key(None, 'sim_message', 'channel_identity', ['identity_id'], ['id'])
    op.alter_column('sim_message', 'patient_id', existing_type=sa.String(length=40), nullable=True)


def downgrade() -> None:
    # The old schema cannot hold a message without a patient.
    op.execute('DELETE FROM sim_message WHERE patient_id IS NULL')
    op.alter_column('sim_message', 'patient_id', existing_type=sa.String(length=40), nullable=False)
    op.drop_index(op.f('ix_sim_message_identity_id'), table_name='sim_message')
    op.drop_column('sim_message', 'identity_id')  # drops its foreign key too
    op.drop_column('patient', 'idempotency_key')  # drops its unique constraint too
