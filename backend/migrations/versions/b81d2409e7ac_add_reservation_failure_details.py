"""persist reservation failure details

Revision ID: b81d2409e7ac
Revises: a47c91e2d6f0
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b81d2409e7ac"
down_revision: Union[str, Sequence[str], None] = "a47c91e2d6f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_reservations_status", "reservations", type_="check")
    op.create_check_constraint(
        "ck_reservations_status",
        "reservations",
        "status IN ('ACTIVE', 'FAILED', 'RELEASED', 'CONSUMED')",
    )
    op.add_column("reservations", sa.Column("failure_code", sa.String(length=50), nullable=True))
    op.add_column(
        "reservations",
        sa.Column("failure_details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("reservations", "failure_details")
    op.drop_column("reservations", "failure_code")
    op.drop_constraint("ck_reservations_status", "reservations", type_="check")
    op.create_check_constraint(
        "ck_reservations_status",
        "reservations",
        "status IN ('ACTIVE', 'RELEASED', 'CONSUMED')",
    )
