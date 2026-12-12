import os

from dotenv import load_dotenv

load_dotenv()


class ConfigError(RuntimeError):
    pass


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"required env var {name} is not set")
    return value


class Settings:
    def __init__(self) -> None:
        self.database_url = _require("DATABASE_URL")
        self.supabase_jwt_secret = _require("SUPABASE_JWT_SECRET")


settings = Settings()
