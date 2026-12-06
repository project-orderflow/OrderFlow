"""merge inventory and WooCommerce migrations

Revision ID: a73d7c1ccdd3
Revises: 2e99dbb3b778, c39a6f82d105
Create Date: 2026-12-06 20:47:01.747124

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a73d7c1ccdd3'
down_revision: Union[str, Sequence[str], None] = ('2e99dbb3b778', 'c39a6f82d105')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
