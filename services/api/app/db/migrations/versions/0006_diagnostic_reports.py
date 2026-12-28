"""mock register of test reports: which are ready, never what they say

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-28 19:30:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'mock_diagnostic_report',
        sa.Column('id', sa.String(length=40), nullable=False),
        sa.Column('hospital_id', sa.String(length=40), nullable=False),
        sa.Column('patient_id', sa.String(length=40), nullable=False),
        sa.Column('test_name', sa.String(length=120), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('taken_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['hospital_id'], ['hospital.id']),
        sa.ForeignKeyConstraint(['patient_id'], ['patient.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_mock_diagnostic_report_hospital_id'), 'mock_diagnostic_report', ['hospital_id'], unique=False)
    op.create_index(op.f('ix_mock_diagnostic_report_patient_id'), 'mock_diagnostic_report', ['patient_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_mock_diagnostic_report_patient_id'), table_name='mock_diagnostic_report')
    op.drop_index(op.f('ix_mock_diagnostic_report_hospital_id'), table_name='mock_diagnostic_report')
    op.drop_table('mock_diagnostic_report')
