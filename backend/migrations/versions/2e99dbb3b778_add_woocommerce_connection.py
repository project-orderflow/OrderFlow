"""Store WooCommerce connections configured through OrderFlow."""

import sqlalchemy as sa
from alembic import op


revision = "2e99dbb3b778"
down_revision = "bed5c382e468"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "woocommerce_connection",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("base_url", sa.String(512), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_woocommerce_connection_singleton"),
    )


def downgrade() -> None:
    op.drop_table("woocommerce_connection")
