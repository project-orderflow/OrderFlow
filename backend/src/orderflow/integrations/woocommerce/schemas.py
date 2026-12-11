from datetime import datetime, timezone
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class ConnectStoreRequest(BaseModel):
    base_url: str = Field(max_length=512)
    consumer_key: SecretStr
    consumer_secret: SecretStr


class StoreConnectionResponse(BaseModel):
    base_url: str | None
    allowed_urls: list[str]


class CatalogSyncResponse(BaseModel):
    source: str
    created: int
    updated: int
    skipped: int
    removed: int


class FullCatalogSyncRequest(BaseModel):
    base_url: str = Field(max_length=512)


class WooCommercePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")


class WooProduct(WooCommercePayload):
    id: int = Field(gt=0)
    sku: str | None = None
    name: str = ""
    price: Decimal | None = None
    status: str = "publish"

    @field_validator("sku", mode="before")
    @classmethod
    def blank_sku_is_missing(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @field_validator("price", mode="before")
    @classmethod
    def blank_price_is_missing(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value


class WooBilling(WooCommercePayload):
    first_name: str = ""
    last_name: str = ""
    email: str | None = None


class WooOrderItem(WooCommercePayload):
    product_id: int | None = None
    variation_id: int | None = None
    sku: str | None = Field(default=None, max_length=100)
    name: str = ""
    quantity: int = Field(default=1, gt=0)
    price: Decimal | None = None
    total: Decimal | None = None

    @field_validator("sku", mode="before")
    @classmethod
    def blank_sku_is_missing(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @field_validator("price", "total", mode="before")
    @classmethod
    def blank_amount_is_missing(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value


class WooOrder(WooCommercePayload):
    id: int = Field(gt=0)
    number: str | None = None
    status: str = Field(default="pending", min_length=1, max_length=30)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    total: Decimal
    date_modified_gmt: datetime | None = None
    billing: WooBilling = Field(default_factory=WooBilling)
    line_items: list[WooOrderItem] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, value: str) -> str:
        return value.upper()

    @field_validator("date_modified_gmt")
    @classmethod
    def modified_at_in_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        # WooCommerce sends GMT dates without an explicit timezone suffix.
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class WooOrderUpdate(WooOrder):
    date_modified_gmt: datetime
