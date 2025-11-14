import os
from functools import lru_cache
from typing import List, Optional
from pydantic import BaseSettings, PostgresDsn, validator


class Settings(BaseSettings):
    """Application settings"""

    # Environment
    debug: bool = False
    environment: str = "production"

    # Database
    database_url: PostgresDsn
    database_pool_size: int = 50
    database_max_overflow: int = 100

    # Redis
    redis_url: str
    redis_max_connections: int = 1000

    # Kafka
    kafka_brokers: List[str] = ["localhost:9092"]

    # Security
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # CORS
    cors_origins: List[str] = ["*"]
    allowed_hosts: List[str] = ["*"]

    # Rate Limiting
    rate_limit_requests: int = 1000
    rate_limit_window: int = 3600  # 1 hour

    # Payment
    payment_gateway_key: str
    payment_gateway_secret: str
    payment_webhook_secret: str

    # Logging
    log_level: str = "INFO"
    log_file: str = "/var/log/acrm/app.log"

    # ACRM Specific
    default_contribution_amount: int = 120
    foreman_commission_rate: float = 0.03
    base_unlock_percentage: float = 0.30
    escrow_release_rounds: int = 100

    # Scalability
    max_concurrent_rounds: int = 1000
    round_processing_batch_size: int = 10000

    @validator("database_url", pre=True)
    def assemble_db_connection(cls, v: Optional[str]) -> PostgresDsn:
        """Assemble database URL from environment variables if not provided."""
        if isinstance(v, str):
            return v
        return PostgresDsn.build(
            scheme="postgresql+asyncpg",
            user=os.getenv("DB_USER", "acrm"),
            password=os.getenv("DB_PASSWORD", ""),
            host=os.getenv("DB_HOST", "localhost"),
            port=os.getenv("DB_PORT", "5432"),
            path=f"/{os.getenv('DB_NAME', 'acrm')}"
        )

    class Config:
        env_file = ".env"
        case_sensitive = False


@lru_cache()
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


settings = get_settings()
