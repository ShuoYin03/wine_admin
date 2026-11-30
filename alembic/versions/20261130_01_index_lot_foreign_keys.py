"""index lot_items.lot_id and lots.auction_id

Revision ID: 20261130_01
Revises: 20260324_01
Create Date: 2026-11-30 00:00:00.000000

Both columns are foreign keys that spiders filter and delete by on every lot
(re-crawls delete a lot's items before rewriting them). Without an index each
lookup scans the whole table (~110 ms on 1.3M lot_items).
"""

from __future__ import annotations

from alembic import op


revision = "20261130_01"
down_revision = "20260324_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_lot_items_lot_id", "lot_items", ["lot_id"])
    op.create_index("ix_lots_auction_id", "lots", ["auction_id"])


def downgrade() -> None:
    op.drop_index("ix_lots_auction_id", table_name="lots")
    op.drop_index("ix_lot_items_lot_id", table_name="lot_items")
