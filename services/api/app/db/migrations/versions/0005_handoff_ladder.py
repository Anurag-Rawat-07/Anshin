"""handoff ladder: cases without a journey, who was rung, and one urgent callback per case

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-28 14:30:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column('escalation', 'journey_id', existing_type=sa.String(length=40), nullable=True)
    op.add_column('escalation', sa.Column('ringing_since', sa.DateTime(timezone=True), nullable=True))
    op.add_column('escalation', sa.Column('ladder_step', sa.Integer(), server_default='0', nullable=False))
    op.add_column('escalation', sa.Column('next_action_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('escalation', sa.Column('rung_to', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False))
    op.add_column('escalation', sa.Column('joined_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('escalation', sa.Column('caller_number', sa.String(length=20), nullable=True))
    op.create_index(op.f('ix_escalation_call_id'), 'escalation', ['call_id'], unique=False)
    op.create_index(op.f('ix_escalation_next_action_at'), 'escalation', ['next_action_at'], unique=False)
    op.add_column('callback_ticket', sa.Column('escalation_id', sa.String(length=40), nullable=True))
    op.add_column('callback_ticket', sa.Column('phone', sa.String(length=20), nullable=True))
    op.create_unique_constraint('uq_callback_ticket_escalation_id', 'callback_ticket', ['escalation_id'])
    op.create_foreign_key('fk_callback_ticket_escalation_id', 'callback_ticket', 'escalation', ['escalation_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint('fk_callback_ticket_escalation_id', 'callback_ticket', type_='foreignkey')
    op.drop_constraint('uq_callback_ticket_escalation_id', 'callback_ticket', type_='unique')
    op.drop_column('callback_ticket', 'phone')
    op.drop_column('callback_ticket', 'escalation_id')
    op.drop_index(op.f('ix_escalation_next_action_at'), table_name='escalation')
    op.drop_index(op.f('ix_escalation_call_id'), table_name='escalation')
    op.drop_column('escalation', 'caller_number')
    op.drop_column('escalation', 'joined_at')
    op.drop_column('escalation', 'rung_to')
    op.drop_column('escalation', 'next_action_at')
    op.drop_column('escalation', 'ladder_step')
    op.drop_column('escalation', 'ringing_since')
    # the old schema cannot hold a case of a caller who was never identified
    op.execute('DELETE FROM escalation WHERE journey_id IS NULL')
    op.alter_column('escalation', 'journey_id', existing_type=sa.String(length=40), nullable=False)
