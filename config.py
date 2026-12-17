"""Application configuration classes for development, testing, and production."""

import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"


class BaseConfig:
    """Shared defaults across all environments."""

    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-insecure-key-change-in-env"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Secure session cookie defaults and idle timeout
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_NAME = "diabcare_session"
    PERMANENT_SESSION_LIFETIME = timedelta(
        minutes=int(os.environ.get("SESSION_IDLE_MINUTES", "30"))
    )
    SESSION_REFRESH_EACH_REQUEST = True

    # CSRF protection
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Rate limiting and caching
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True
    CACHE_TYPE = "SimpleCache"
    CACHE_DEFAULT_TIMEOUT = 300

    # Internationalization (English default; Hindi and Marathi added in Phase 8)
    BABEL_DEFAULT_LOCALE = os.environ.get("BABEL_DEFAULT_LOCALE", "en")
    BABEL_SUPPORTED_LOCALES = ("en", "hi", "mr")

    # Upload cap (16 MB global, 10 MB per retinal image, 12 MB / 10 pages per blood report)
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    RETINAL_MAX_BYTES = 10 * 1024 * 1024
    BLOOD_MAX_BYTES = 12 * 1024 * 1024
    BLOOD_MAX_PAGES = 10


class DevelopmentConfig(BaseConfig):
    """Local development configuration (uses PostgreSQL if DATABASE_URL is set, else SQLite)."""

    DEBUG = True
    SESSION_COOKIE_SECURE = False
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{INSTANCE_DIR / 'diabcare_dev.db'}",
    )


class TestingConfig(BaseConfig):
    """Automated test suite configuration."""

    TESTING = True
    DEBUG = False
    SESSION_COOKIE_SECURE = False
    SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URI", "sqlite:///:memory:")
    # Disable Flask-Limiter global memory persistence bleed if needed per test via app fixture
    RATELIMIT_ENABLED = True


class ProductionConfig(BaseConfig):
    """Production configuration requiring explicit environment secrets and PostgreSQL."""

    DEBUG = False
    SESSION_COOKIE_SECURE = True
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "")

    @classmethod
    def validate(cls) -> None:
        if not os.environ.get("SECRET_KEY"):
            raise RuntimeError("SECRET_KEY environment variable is required in production.")
        if not os.environ.get("DATABASE_URL"):
            raise RuntimeError("DATABASE_URL environment variable is required in production.")


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
