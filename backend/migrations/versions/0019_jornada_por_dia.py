"""Jornada com horário próprio por dia da semana

Revision ID: 0019
Revises: 0018
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("schedules", sa.Column("day_plans", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("schedules", "day_plans")
