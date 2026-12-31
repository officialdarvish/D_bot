from functools import lru_cache
from hashlib import sha256
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Public issuer verification key; never include private signing material.
# Pin the official HTTPS origin for signed discovery and binding recovery.
# The fingerprint does not replace signature or TLS verification.
OFFICIAL_RECEIPTS_ISSUER_FINGERPRINT = "cee6682f7ef064e47da996d1a432358c5af18e3620dc8744ce06dddd1e2373b0"
OFFICIAL_RECEIPTS_PUBLIC_KEY = "OaPRr3Ym9bsZ7pnmd86ZOchQYACPCwuSTnFdg3GlwIM"

def is_legacy_receipts_issuer(value: str) -> bool:
    return sha256(value.strip().rstrip("/").lower().encode()).hexdigest() == OFFICIAL_RECEIPTS_ISSUER_FINGERPRINT


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')
    BOT_TOKEN: str
    # Full-access owners. Kept for backward compatibility with older .env files.
    ADMIN_IDS: str = ''
    OWNER_IDS: str = ''
    # Limited seller/admin Telegram IDs. Sellers do not get management access.
    SELLER_IDS: str = ''
    DATABASE_URL: str
    REDIS_URL: str = 'redis://redis:6379/0'
    API_HOST: str = '0.0.0.0'
    API_PORT: int = 8000
    FERNET_KEY: str | None = None
    JWT_SECRET: str = ''
    JWT_LEGACY_CUTOFF: int = 0  # Optional migration instant, UTC Unix seconds.
    DEFAULT_CHANNEL_URL: str = 'https://t.me/example'
    TZ: str = 'Asia/Tehran'
    # Enable the official license gate, not an entitlement. The receipt API
    # still requires a fresh, signed, bound active license.
    RECEIPTS_ENABLED: bool = True
    RECEIPTS_LICENSE_URL: str = ""
    RECEIPTS_LICENSE_PUBLIC_KEY: str = OFFICIAL_RECEIPTS_PUBLIC_KEY
    RECEIPTS_BOT_USERNAME: str = ''
    RECEIPTS_TEST_ENABLED: bool = False
    RECEIPTS_TEST_BOT_USERNAME: str = ''
    RECEIPTS_TEST_CUSTOMER_IDS: str = ''
    NOWPAYMENTS_API_KEY: str = ''
    NOWPAYMENTS_IPN_SECRET: str = ''
    CARD_DRAFT_TTL_HOURS: int = 0
    NOWPAYMENTS_ENABLED: bool = False
    NOWPAYMENTS_PAY_CURRENCY: str = 'trx'
    NOWPAYMENTS_PRICE_CURRENCY: str = 'usd'
    NOWPAYMENTS_API_URL: str = 'https://api.nowpayments.io/v1'
    NOWPAYMENTS_IPN_CALLBACK_URL: str = ''
    SERVER_SYNC_SECONDS: int = 1800
    SERVER_SYNC_CONCURRENCY: int = 2
    WEB_ADMIN_USERNAME: str = 'admin'
    WEB_ADMIN_PASSWORD: str = ''
    WEB_PATH: str = 'dbot'
    DOMAIN_NAME: str = ''
    PUBLIC_BASE_URL: str = ''
    ENABLE_HTTPS: bool = True
    NGINX_HTTP_PORT: int = 80
    NGINX_HTTPS_PORT: int = 443
    TRUSTED_PROXY_IPS: str = ''  # Exact comma-separated IPs for admin login only.
    ADMIN_MAX_LOGIN_ATTEMPTS: int = 8
    ADMIN_LOGIN_LOCK_SECONDS: int = 900
    XUI_VERIFY_TLS: bool = True
    XUI_CA_BUNDLE: str = ''
    # 3x-ui/Sanaei can become slow while expiring/enabling clients. Keep these
    # configurable so transient panel latency does not abort renewals.
    PASARGUARD_CONNECT_TIMEOUT_SECONDS: float = 8.0
    PASARGUARD_READ_TIMEOUT_SECONDS: float = 20.0
    PASARGUARD_CREATE_TIMEOUT_SECONDS: float = 45.0
    PASARGUARD_STATUS_TIMEOUT_SECONDS: float = 45.0
    PASARGUARD_WRITE_TIMEOUT_SECONDS: float = 20.0
    PASARGUARD_AUTH_CACHE_SECONDS: float = 120.0
    XUI_CONNECT_TIMEOUT_SECONDS: float = 8.0
    XUI_READ_TIMEOUT_SECONDS: float = 35.0
    XUI_WRITE_TIMEOUT_SECONDS: float = 25.0
    XUI_POOL_TIMEOUT_SECONDS: float = 8.0
    XUI_READ_RETRY_ATTEMPTS: int = 3
    # 3x-ui v3.8.0 / bot latency tuning. These defaults keep enough parallel
    # capacity for multi-server panels while still bounding resource usage.
    XUI_AUTH_CACHE_SECONDS: float = 180.0
    XUI_MAX_CONNECTIONS: int = 12
    XUI_MAX_KEEPALIVE_CONNECTIONS: int = 4
    XUI_KEEPALIVE_EXPIRY_SECONDS: float = 30.0
    DB_POOL_SIZE: int = 3
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_RECYCLE_SECONDS: int = 1800
    REDIS_MAX_CONNECTIONS: int = 20
    TELEGRAM_HTTP_TIMEOUT_SECONDS: float = 20.0
    TELEGRAM_HTTP_CONNECTION_LIMIT: int = 30
    # Independent recovery key: never use a shared key embedded in source/backups.
    BACKUP_ENCRYPTION_KEY: str = ''
    BACKUP_ENCRYPTION_KEY_FILE: str = '/var/lib/dbot/backup/backup.key'
    BACKUP_MAX_UPLOAD_BYTES: int = 104_857_600
    # Used only for same-installation verification of legacy backup formats 1-3.
    # Portable format 4 uses a cross-install checksum and self-contained secret envelope.
    BACKUP_REQUIRE_SIGNATURE: bool = True
    BACKUP_SIGNING_SECRET: str = ''
    DBOT_ALLOW_DOCKER_RESTART: bool = False


    @model_validator(mode="after")
    def select_receipts_mode(self):
        # Historic dedicated simulation installations may only set TEST_ENABLED.
        # Preserve their isolation; explicit live enable/disable remains authoritative.
        if self.RECEIPTS_TEST_ENABLED and 'RECEIPTS_ENABLED' not in self.model_fields_set:
            self.RECEIPTS_ENABLED = False
        return self

    @model_validator(mode="after")
    def official_receipts_defaults(self):
        # No public URL default. Private deployment provisioning is required.
        # Keep the known public pin for legacy recovery and explicit official
        # installs; custom issuers must provision their own key.
        url = self.RECEIPTS_LICENSE_URL.strip()
        key = self.RECEIPTS_LICENSE_PUBLIC_KEY.strip()
        if not url or is_legacy_receipts_issuer(url):
            if not key:
                self.RECEIPTS_LICENSE_PUBLIC_KEY = OFFICIAL_RECEIPTS_PUBLIC_KEY
        elif 'RECEIPTS_LICENSE_PUBLIC_KEY' not in self.model_fields_set:
            self.RECEIPTS_LICENSE_PUBLIC_KEY = ''
        return self

    @property
    def receipts_enabled(self) -> bool:
        return self.RECEIPTS_ENABLED or self.RECEIPTS_TEST_ENABLED

    @staticmethod
    def _parse_ids(raw: str) -> list[int]:
        return [int(x.strip()) for x in (raw or '').split(',') if x.strip().isdigit()]

    @property
    def owner_ids(self) -> list[int]:
        # OWNER_IDS overrides ADMIN_IDS when present; ADMIN_IDS remains legacy owner list.
        return self._parse_ids(self.OWNER_IDS or self.ADMIN_IDS)

    @property
    def seller_ids(self) -> list[int]:
        return self._parse_ids(self.SELLER_IDS)

    @property
    def admin_ids(self) -> list[int]:
        # Backward-compatible alias used by older handlers: full-access owners only.
        return self.owner_ids

    @property
    def staff_ids(self) -> list[int]:
        return sorted(set(self.owner_ids + self.seller_ids))

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
