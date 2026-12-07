"""Lembrete de batida: contagem de avisos por marcação (o aviso se repete a cada 10 minutos, até 3 vezes)

Revision ID: 0025
Revises: 0024
"""
import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("punch_reminders", sa.Column("sends", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    op.drop_column("punch_reminders", "sends")
