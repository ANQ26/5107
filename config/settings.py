import os
from typing import Optional
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    PROJECT_NAME: str = "电商视频生产流水线"
    VERSION: str = "1.0.0"
    
    QWEN_API_KEY: Optional[str] = os.getenv("QWEN_API_KEY")
    QWEN_BASE_URL: str = os.getenv("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    QWEN_MODEL: str = os.getenv("QWEN_MODEL", "qwen-plus")
    QWEN_VL_MODEL: str = os.getenv("QWEN_VL_MODEL", "qwen-vl-plus")
    
    HYPERFRAMES_CONFIG: dict = {
        "resolution": "1080x1920",
        "fps": 30,
        "codec": "h264",
        "bitrate": "5M"
    }
    
    OUTPUT_DIR: str = os.getenv("OUTPUT_DIR", "./output")
    TEMP_DIR: str = os.getenv("TEMP_DIR", "./data/temp")
    ASSETS_DIR: str = os.getenv("ASSETS_DIR", "./data/assets")
    
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./data/app.db")
    
    MAX_VIDEO_DURATION: float = 30.0
    DEFAULT_VIDEO_DURATION: float = 15.0
    ASPECT_RATIO: str = "9:16"
    
    ECOMMERCE_PLATFORMS: dict = {
        "taobao": {"enabled": False, "webhook_url": ""},
        "jd": {"enabled": False, "webhook_url": ""},
        "douyin": {"enabled": False, "webhook_url": ""},
        "pinduoduo": {"enabled": False, "webhook_url": ""}
    }
    
    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
