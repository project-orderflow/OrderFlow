"""store payment return URL and test mode

Revision ID: 4b7e2a9513fc
Revises: d6e1a1c9f4b2
Create Date: 2026-12-10
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "4b7e2a9513fc"
down_revision: Union[str, Sequence[str], None] = "d6e1a1c9f4b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "payments",
        sa.Column(
            "return_url",
            sa.Text(),
            server_default="http://localhost/",
            nullable=False,
        ),
    )
    op.alter_column("payments", "return_url", server_default=None)
    op.add_column(
        "payments",
        sa.Column("is_test", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("payments", "is_test")
    op.drop_column("payments", "return_url")
