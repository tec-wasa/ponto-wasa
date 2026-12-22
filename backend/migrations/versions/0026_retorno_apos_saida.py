"""Retorno depois da saída: par extra de batidas (até 6 no dia), marcado na entrada que reabre a jornada

Revision ID: 0026
Revises: 0025
"""
import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("punches", sa.Column("resumed", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("punches") as batch:
        batch.drop_column("resumed")
