"""lot_items.lot_producer: varchar(100) -> text

Revision ID: 20261130_02
Revises: 20261130_01
Create Date: 2026-11-30 00:00:00.000000

Real producer names run past 100 characters ("Vereinigte Hospitien Trier Serriger
Schloss Saarfelser Vogelsang Trockenbeerenauslese ..."); the insert failed and the
lot lost its detail row.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20261130_02"
down_revision = "20261130_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("lot_items", "lot_producer", type_=sa.Text(), existing_type=sa.String(100))


def downgrade() -> None:
    op.alter_column(
        "lot_items",
        "lot_producer",
        type_=sa.String(100),
        existing_type=sa.Text(),
        postgresql_using="left(lot_producer, 100)",
    )
