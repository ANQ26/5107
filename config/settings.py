import os
from typing import Optional, Dict, Any, List
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    PROJECT_NAME: str = "电商视频生产流水线"
    VERSION: str = "2.0.0"
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    
    QWEN_API_KEY: Optional[str] = os.getenv("QWEN_API_KEY")
    QWEN_BASE_URL: str = os.getenv("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    QWEN_MODEL: str = os.getenv("QWEN_MODEL", "qwen-plus")
    QWEN_VL_MODEL: str = os.getenv("QWEN_VL_MODEL", "qwen-vl-plus")
    QWEN_MAX_RETRIES: int = int(os.getenv("QWEN_MAX_RETRIES", "3"))
    QWEN_TIMEOUT: int = int(os.getenv("QWEN_TIMEOUT", "60"))
    
    HYPERFRAMES_CONFIG: Dict[str, Any] = {
        "resolution": os.getenv("HYPERFRAMES_RESOLUTION", "1080x1920"),
        "fps": int(os.getenv("HYPERFRAMES_FPS", "30")),
        "codec": os.getenv("HYPERFRAMES_CODEC", "h264"),
        "bitrate": os.getenv("HYPERFRAMES_BITRATE", "5M")
    }
    
    OUTPUT_DIR: str = os.getenv("OUTPUT_DIR", "./output")
    TEMP_DIR: str = os.getenv("TEMP_DIR", "./data/temp")
    ASSETS_DIR: str = os.getenv("ASSETS_DIR", "./data/assets")
    LOG_DIR: str = os.getenv("LOG_DIR", "./logs")
    
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./data/app.db")
    DATABASE_POOL_SIZE: int = int(os.getenv("DATABASE_POOL_SIZE", "10"))
    DATABASE_MAX_OVERFLOW: int = int(os.getenv("DATABASE_MAX_OVERFLOW", "20"))
    DATABASE_POOL_RECYCLE: int = int(os.getenv("DATABASE_POOL_RECYCLE", "3600"))
    DATABASE_ECHO: bool = os.getenv("DATABASE_ECHO", "false").lower() == "true"
    
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    REDIS_PASSWORD: Optional[str] = os.getenv("REDIS_PASSWORD")
    REDIS_POOL_SIZE: int = int(os.getenv("REDIS_POOL_SIZE", "20"))
    REDIS_SOCKET_TIMEOUT: int = int(os.getenv("REDIS_SOCKET_TIMEOUT", "5"))
    REDIS_SOCKET_CONNECT_TIMEOUT: int = int(os.getenv("REDIS_SOCKET_CONNECT_TIMEOUT", "5"))
    
    QUEUE_NAME: str = os.getenv("QUEUE_NAME", "video_pipeline:tasks")
    QUEUE_MAX_SIZE: int = int(os.getenv("QUEUE_MAX_SIZE", "10000"))
    QUEUE_WORKER_COUNT: int = int(os.getenv("QUEUE_WORKER_COUNT", "3"))
    
    CONCURRENCY_MAX_TASKS: int = int(os.getenv("CONCURRENCY_MAX_TASKS", "5"))
    CONCURRENCY_MAX_PER_WORKER: int = int(os.getenv("CONCURRENCY_MAX_PER_WORKER", "2"))
    
    RATE_LIMIT_PER_MINUTE: int = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))
    RATE_LIMIT_PER_HOUR: int = int(os.getenv("RATE_LIMIT_PER_HOUR", "1000"))
    RATE_LIMIT_ENABLED: bool = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
    
    POLLER_BASE_INTERVAL: int = int(os.getenv("POLLER_BASE_INTERVAL", "60"))
    POLLER_MIN_INTERVAL: int = int(os.getenv("POLLER_MIN_INTERVAL", "10"))
    POLLER_MAX_INTERVAL: int = int(os.getenv("POLLER_MAX_INTERVAL", "600"))
    POLLER_MAX_RETRIES: int = int(os.getenv("POLLER_MAX_RETRIES", "5"))
    POLLER_RETRY_BACKOFF_BASE: int = int(os.getenv("POLLER_RETRY_BACKOFF_BASE", "2"))
    POLLER_ENABLE_DYNAMIC_INTERVAL: bool = os.getenv("POLLER_ENABLE_DYNAMIC_INTERVAL", "true").lower() == "true"
    POLLER_CHECKPOINT_INTERVAL: int = int(os.getenv("POLLER_CHECKPOINT_INTERVAL", "300"))
    
    MAX_VIDEO_DURATION: float = float(os.getenv("MAX_VIDEO_DURATION", "30.0"))
    DEFAULT_VIDEO_DURATION: float = float(os.getenv("DEFAULT_VIDEO_DURATION", "15.0"))
    ASPECT_RATIO: str = os.getenv("ASPECT_RATIO", "9:16")
    
    TAOBAO_ENABLED: bool = os.getenv("TAOBAO_ENABLED", "false").lower() == "true"
    TAOBAO_APP_KEY: Optional[str] = os.getenv("TAOBAO_APP_KEY")
    TAOBAO_APP_SECRET: Optional[str] = os.getenv("TAOBAO_APP_SECRET")
    TAOBAO_POLL_INTERVAL: int = int(os.getenv("TAOBAO_POLL_INTERVAL", "60"))
    
    JD_ENABLED: bool = os.getenv("JD_ENABLED", "false").lower() == "true"
    JD_APP_KEY: Optional[str] = os.getenv("JD_APP_KEY")
    JD_APP_SECRET: Optional[str] = os.getenv("JD_APP_SECRET")
    JD_WEBHOOK_PORT: int = int(os.getenv("JD_WEBHOOK_PORT", "8081"))
    JD_WEBHOOK_SECRET: Optional[str] = os.getenv("JD_WEBHOOK_SECRET")
    
    DOUYIN_ENABLED: bool = os.getenv("DOUYIN_ENABLED", "false").lower() == "true"
    DOUYIN_ACCESS_TOKEN: Optional[str] = os.getenv("DOUYIN_ACCESS_TOKEN")
    DOUYIN_POLL_INTERVAL: int = int(os.getenv("DOUYIN_POLL_INTERVAL", "30"))
    
    PDD_ENABLED: bool = os.getenv("PDD_ENABLED", "false").lower() == "true"
    PDD_CLIENT_ID: Optional[str] = os.getenv("PDD_CLIENT_ID")
    PDD_CLIENT_SECRET: Optional[str] = os.getenv("PDD_CLIENT_SECRET")
    
    ECOMMERCE_PLATFORMS: Dict[str, Dict[str, Any]] = {
        "taobao": {
            "enabled": TAOBAO_ENABLED,
            "app_key": TAOBAO_APP_KEY,
            "app_secret": TAOBAO_APP_SECRET,
            "poll_interval": TAOBAO_POLL_INTERVAL
        },
        "jd": {
            "enabled": JD_ENABLED,
            "app_key": JD_APP_KEY,
            "app_secret": JD_APP_SECRET,
            "webhook_port": JD_WEBHOOK_PORT,
            "webhook_secret": JD_WEBHOOK_SECRET
        },
        "douyin": {
            "enabled": DOUYIN_ENABLED,
            "access_token": DOUYIN_ACCESS_TOKEN,
            "poll_interval": DOUYIN_POLL_INTERVAL
        },
        "pinduoduo": {
            "enabled": PDD_ENABLED,
            "client_id": PDD_CLIENT_ID,
            "client_secret": PDD_CLIENT_SECRET
        }
    }
    
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_FORMAT: str = os.getenv("LOG_FORMAT", "json")
    LOG_ROTATION: str = os.getenv("LOG_ROTATION", "1 day")
    LOG_RETENTION: str = os.getenv("LOG_RETENTION", "7 days")
    LOG_COMPRESSION: str = os.getenv("LOG_COMPRESSION", "zip")
    
    MONITORING_ENABLED: bool = os.getenv("MONITORING_ENABLED", "true").lower() == "true"
    ALERTING_ENABLED: bool = os.getenv("ALERTING_ENABLED", "false").lower() == "true"
    ALERT_EMAIL_FROM: Optional[str] = os.getenv("ALERT_EMAIL_FROM")
    ALERT_EMAIL_TO: List[str] = os.getenv("ALERT_EMAIL_TO", "").split(",") if os.getenv("ALERT_EMAIL_TO") else []
    ALERT_WEBHOOK_URL: Optional[str] = os.getenv("ALERT_WEBHOOK_URL")
    
    HEALTH_CHECK_INTERVAL: int = int(os.getenv("HEALTH_CHECK_INTERVAL", "30"))
    CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = int(os.getenv("CIRCUIT_BREAKER_FAILURE_THRESHOLD", "5"))
    CIRCUIT_BREAKER_RECOVERY_TIMEOUT: int = int(os.getenv("CIRCUIT_BREAKER_RECOVERY_TIMEOUT", "60"))
    
    SECURITY_API_KEY: Optional[str] = os.getenv("SECURITY_API_KEY")
    SECURITY_JWT_SECRET: str = os.getenv("SECURITY_JWT_SECRET", "change-me-in-production")
    SECURITY_JWT_ALGORITHM: str = os.getenv("SECURITY_JWT_ALGORITHM", "HS256")
    SECURITY_ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("SECURITY_ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
    SECURITY_CORS_ORIGINS: List[str] = os.getenv("SECURITY_CORS_ORIGINS", "*").split(",")
    
    TASK_RETRY_MAX_ATTEMPTS: int = int(os.getenv("TASK_RETRY_MAX_ATTEMPTS", "3"))
    TASK_RETRY_DELAY_SECONDS: int = int(os.getenv("TASK_RETRY_DELAY_SECONDS", "5"))
    TASK_TIMEOUT_SECONDS: int = int(os.getenv("TASK_TIMEOUT_SECONDS", "300"))
    TASK_EXPIRE_HOURS: int = int(os.getenv("TASK_EXPIRE_HOURS", "168"))
    
    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
