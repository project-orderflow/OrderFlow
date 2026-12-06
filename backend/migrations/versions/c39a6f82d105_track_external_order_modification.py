"""track WooCommerce order versions for status webhooks

Revision ID: c39a6f82d105
Revises: b81d2409e7ac
Create Date: 2026-12-06
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c39a6f82d105"
down_revision: Union[str, Sequence[str], None] = "b81d2409e7ac"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "external_orders",
        sa.Column("external_modified_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("external_orders", "external_modified_at")
