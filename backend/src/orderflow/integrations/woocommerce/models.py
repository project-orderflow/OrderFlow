from sqlalchemy import CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from orderflow.shared.db.base import Base


class WooCommerceConnection(Base):
    __tablename__ = "woocommerce_connection"
    __table_args__ = (CheckConstraint("id = 1", name="ck_woocommerce_connection_singleton"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False)
