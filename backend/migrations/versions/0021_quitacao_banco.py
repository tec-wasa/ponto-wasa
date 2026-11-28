"""Quitação do banco de horas: percentual da hora extra paga no lançamento

Revision ID: 0021
Revises: 0020
"""
import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hour_bank_entries", sa.Column("paid_percent", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("hour_bank_entries", "paid_percent")
