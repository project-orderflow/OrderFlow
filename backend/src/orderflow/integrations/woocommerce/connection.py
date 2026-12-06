import base64
import hmac

from cryptography.fernet import Fernet
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from orderflow.integrations.woocommerce.adapter import WooCommerceAdapter, get_store_source_key
from orderflow.integrations.woocommerce.models import WooCommerceConnection
from orderflow.shared.config import Settings


CONNECTION_ID = 1
LOCAL_STORE = "http://wordpress"


def allowed_store_urls(settings: Settings) -> list[str]:
    urls = []
    configured = (settings.woocommerce_base_url or "").strip().rstrip("/")
    if configured and len(configured) <= 512:
        try:
            get_store_source_key(configured)
        except ValueError:
            pass
        else:
            urls.append(configured)
    if settings.environment == "development" and LOCAL_STORE not in urls:
        urls.append(LOCAL_STORE)
    return urls


def _credentials_cipher(settings: Settings) -> Fernet:
    secret = settings.jwt_secret_key.get_secret_value().encode()
    key = hmac.digest(secret, b"orderflow/woocommerce/credentials/v1", "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


async def get_saved_connection(session: AsyncSession) -> WooCommerceConnection | None:
    return await session.get(WooCommerceConnection, CONNECTION_ID)


def get_saved_adapter(connection: WooCommerceConnection, settings: Settings) -> WooCommerceAdapter:
    credentials = _credentials_cipher(settings).decrypt(connection.encrypted_credentials)
    consumer_key, consumer_secret = credentials.decode().split(":", 1)
    return WooCommerceAdapter(connection.base_url, consumer_key, consumer_secret)


async def save_connection(
    session: AsyncSession,
    settings: Settings,
    base_url: str,
    consumer_key: str,
    consumer_secret: str,
) -> None:
    encrypted = _credentials_cipher(settings).encrypt(f"{consumer_key}:{consumer_secret}".encode())
    values = {"base_url": base_url, "encrypted_credentials": encrypted.decode()}
    statement = insert(WooCommerceConnection).values(id=CONNECTION_ID, **values)
    await session.execute(statement.on_conflict_do_update(index_elements=["id"], set_=values))
