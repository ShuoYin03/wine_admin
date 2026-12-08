from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260324_01"
down_revision = "20260315_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("TRUNCATE TABLE lwin_matching RESTART IDENTITY")
    op.alter_column("lwin_matching", "lot_id", new_column_name="lot_item_id")
    op.create_unique_constraint("uq_lwin_matching_lot_item_id", "lwin_matching", ["lot_item_id"])
    op.create_foreign_key(
        "fk_lwin_matching_lot_item_id",
        "lwin_matching",
        "lot_items",
        ["lot_item_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_lwin_matching_lot_item_id", "lwin_matching", type_="foreignkey")
    op.drop_constraint("uq_lwin_matching_lot_item_id", "lwin_matching", type_="unique")
    op.alter_column("lwin_matching", "lot_item_id", new_column_name="lot_id")
