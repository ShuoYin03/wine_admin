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
