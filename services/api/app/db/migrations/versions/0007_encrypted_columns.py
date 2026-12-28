"""text columns for encrypted values, and search codes for patients

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-28 23:30:00

This only makes room. ``app/db/protect.py`` encrypts the rows, because it needs PII_KEY.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# table, column, the type before
WIDER = (
    ('patient', 'name', sa.String(200)),
    ('patient', 'dob', sa.Date()),
    ('patient', 'phone', sa.String(32)),
    ('patient', 'abha_number', sa.String(32)),
    ('escalation', 'caller_number', sa.String(20)),
    ('callback_ticket', 'phone', sa.String(20)),
    ('outbox', 'to_address', sa.String(160)),
    ('mock_appointment', 'reason', sa.String(200)),
)


def upgrade() -> None:
    for table, column, before in WIDER:
        op.alter_column(
            table, column, existing_type=before, type_=sa.Text(), postgresql_using=f'{column}::text'
        )
    op.add_column(
        'patient',
        sa.Column('codes', postgresql.ARRAY(sa.String(32)), server_default='{}', nullable=False),
    )
    op.add_column('patient', sa.Column('key_id', sa.String(8), nullable=True))
    op.create_index('ix_patient_codes', 'patient', ['codes'], postgresql_using='gin')
    op.add_column('channel_identity', sa.Column('key_id', sa.String(8), nullable=True))


def downgrade() -> None:
    encrypted = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM patient WHERE name LIKE 'enc1:%'")
    )
    if encrypted:
        raise RuntimeError('Patient data is encrypted. The older version cannot read it.')
    op.drop_column('channel_identity', 'key_id')
    op.drop_index('ix_patient_codes', table_name='patient')
    op.drop_column('patient', 'key_id')
    op.drop_column('patient', 'codes')
    for table, column, before in WIDER:
        kind = before.compile(dialect=postgresql.dialect())
        op.alter_column(
            table,
            column,
            existing_type=sa.Text(),
            type_=before,
            postgresql_using=f'{column}::{kind}',
        )
