"""Settings. Everything can be overridden with an environment variable (see .env.example)."""

from __future__ import annotations

import json
from functools import cached_property, lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict

IST = ZoneInfo("Asia/Kolkata")
MANUAL_BPS = 65535  # same marker as ClaimManager.MANUAL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CROP_", extra="ignore")

    # folders
    secrets_dir: Path = Path("/run/crop/secrets")
    files_dir: Path = Path("/data/files")
    contracts_file: Path = Path(__file__).resolve().parents[2] / "blockchain" / "build" / "contracts.json"

    # database
    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "crop"
    db_user: str = "crop"
    database_url: str = ""  # full override, used by the tests

    # other services
    chain_rpc_url: str = "http://chain:8545"
    chain_poll_seconds: float = 0.5
    model_url: str = "http://model:8100"

    # sessions and login protection
    farmer_session_days: int = 14
    officer_session_hours: int = 8
    login_window_minutes: int = 15
    login_max_failures: int = 5            # per account and device address
    login_max_failures_account: int = 20   # per account, from addresses that never logged in to it
    login_max_failures_address: int = 40   # per device address, any account
    register_max_per_hour: int = 20        # per device address

    # uploads
    max_photo_mb: int = 20
    max_aerial_mb: int = 100
    max_photo_megapixels: int = 80         # JPG, which phones make
    max_other_photo_megapixels: int = 40   # PNG, WEBP and TIFF need much more memory to open
    max_aerial_megapixels: int = 60
    max_photos: int = 8
    max_open_uploads: int = 40             # pictures of one person that belong to no claim yet
    max_open_upload_mb: int = 400
    min_free_disk_mb: int = 1024
    draft_file_hours: int = 24 * 30

    # insurance rules
    claim_window_days: int = 30            # how long after the end of a policy a claim can be sent
    insurer_opening_balance_rupees: int = 5_000_000

    # demo data
    demo_data: bool = True

    push_contact: str = "mailto:admin@example.com"
    # the notification services of Chrome, Edge, Firefox and Safari; nothing is ever sent anywhere else
    push_hosts: tuple[str, ...] = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")
    max_push_devices: int = 10

    def secret(self, name: str) -> str:
        return (self.secrets_dir / name).read_text(encoding="utf-8").strip()

    @cached_property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+psycopg://{self.db_user}:{self.secret('db_password')}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @cached_property
    def chain_keys(self) -> dict:
        """
        The worker has the admin, recorder and decider keys. The API only has the seed from which the
        farmers' account addresses are derived, so it can read the chain but never write to it.
        """
        everything = self.secrets_dir / "chain_keys.json"
        return json.loads(self.secret("chain_keys.json" if everything.exists() else "farmer_seed.json"))


@lru_cache
def get_settings() -> Settings:
    return Settings()
