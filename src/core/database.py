import json
from typing import AsyncGenerator, Optional, Any, Dict, List
from datetime import datetime
from contextlib import asynccontextmanager
from enum import Enum as PyEnum

from sqlalchemy import (
    Column, String, Integer, Float, Boolean, DateTime, Text,
    ForeignKey, Index, Enum as SQLEnum, JSON,
    create_engine, text, func
)
from sqlalchemy.ext.asyncio import (
    AsyncSession, create_async_engine, async_sessionmaker
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.dialects.sqlite import JSON as SQLiteJSON

from config.settings import settings


class Base(DeclarativeBase):
    pass


class ProductPlatform(str, PyEnum):
    TAOBAO = "taobao"
    JD = "jd"
    DOUYIN = "douyin"
    PINDUODUO = "pinduoduo"
    MANUAL = "manual"
    TEST = "test"


class TaskStatus(str, PyEnum):
    PENDING = "pending"
    ANALYZING = "analyzing"
    GENERATING_SCRIPT = "generating_script"
    GENERATING_STORYBOARD = "generating_storyboard"
    RENDERING = "rendering"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"
    CANCELLED = "cancelled"


class EventType(str, PyEnum):
    PRODUCT_CREATED = "product_created"
    PRODUCT_UPDATED = "product_updated"
    TASK_STARTED = "task_started"
    TASK_PROGRESS = "task_progress"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    TASK_RETRY = "task_retry"
    POLLER_ERROR = "poller_error"
    SYSTEM_ALERT = "system_alert"


class Product(Base):
    __tablename__ = "products"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    original_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    brand: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    features: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True,
        default=list
    )
    image_urls: Mapped[Optional[List[str]]] = mapped_column(
        SQLiteJSON,
        nullable=True,
        default=list
    )
    video_urls: Mapped[Optional[List[str]]] = mapped_column(
        SQLiteJSON,
        nullable=True,
        default=list
    )
    sales_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    platform: Mapped[str] = mapped_column(
        SQLEnum(ProductPlatform),
        default=ProductPlatform.MANUAL,
        index=True
    )
    platform_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )
    
    tasks = relationship("Task", back_populates="product", cascade="all, delete-orphan")
    events = relationship("EventLog", back_populates="product", cascade="all, delete-orphan")
    
    __table_args__ = (
        Index('idx_products_platform_created', 'platform', 'created_at'),
    )
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "product_id": self.product_id,
            "name": self.name,
            "description": self.description,
            "price": self.price,
            "original_price": self.original_price,
            "category": self.category,
            "brand": self.brand,
            "features": self.features or [],
            "image_urls": self.image_urls or [],
            "video_urls": self.video_urls or [],
            "sales_count": self.sales_count,
            "rating": self.rating,
            "platform": self.platform.value if isinstance(self.platform, ProductPlatform) else self.platform,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Task(Base):
    __tablename__ = "tasks"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    product_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("products.product_id"),
        index=True,
        nullable=False
    )
    
    status: Mapped[str] = mapped_column(
        SQLEnum(TaskStatus),
        default=TaskStatus.PENDING,
        index=True
    )
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    
    recommendation_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    script_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    storyboard_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    render_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    
    output_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    output_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    video_duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_details: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    
    priority: Mapped[int] = mapped_column(Integer, default=0, index=True)
    worker_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    last_heartbeat_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    
    product = relationship("Product", back_populates="tasks")
    events = relationship("EventLog", back_populates="task", cascade="all, delete-orphan")
    
    __table_args__ = (
        Index('idx_tasks_status_created', 'status', 'created_at'),
        Index('idx_tasks_product_status', 'product_id', 'status'),
        Index('idx_tasks_worker_status', 'worker_id', 'status'),
    )
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "product_id": self.product_id,
            "status": self.status.value if isinstance(self.status, TaskStatus) else self.status,
            "progress": self.progress,
            "recommendation_data": self.recommendation_data,
            "script_data": self.script_data,
            "storyboard_data": self.storyboard_data,
            "render_data": self.render_data,
            "output_path": self.output_path,
            "output_url": self.output_url,
            "video_duration": self.video_duration,
            "file_size": self.file_size,
            "retry_count": self.retry_count,
            "max_retries": self.max_retries,
            "error_message": self.error_message,
            "priority": self.priority,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


class EventLog(Base):
    __tablename__ = "event_logs"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    event_type: Mapped[str] = mapped_column(
        SQLEnum(EventType),
        index=True,
        nullable=False
    )
    
    product_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("products.product_id"),
        index=True,
        nullable=True
    )
    task_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id"),
        index=True,
        nullable=True
    )
    
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    level: Mapped[str] = mapped_column(String(32), default="INFO", index=True)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True
    )
    
    product = relationship("Product", back_populates="events")
    task = relationship("Task", back_populates="events")
    
    __table_args__ = (
        Index('idx_event_logs_type_created', 'event_type', 'created_at'),
        Index('idx_event_logs_level_created', 'level', 'created_at'),
    )
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "event_id": self.event_id,
            "event_type": self.event_type.value if isinstance(self.event_type, EventType) else self.event_type,
            "product_id": self.product_id,
            "task_id": self.task_id,
            "message": self.message,
            "details": self.details,
            "level": self.level,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PollerCheckpoint(Base):
    __tablename__ = "poller_checkpoints"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    
    last_check_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    last_product_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    current_interval: Mapped[int] = mapped_column(Integer, default=60)
    is_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    
    state_data: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        SQLiteJSON,
        nullable=True
    )
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "platform": self.platform,
            "last_check_at": self.last_check_at.isoformat() if self.last_check_at else None,
            "last_product_id": self.last_product_id,
            "last_synced_at": self.last_synced_at.isoformat() if self.last_synced_at else None,
            "consecutive_failures": self.consecutive_failures,
            "current_interval": self.current_interval,
            "is_paused": self.is_paused,
            "state_data": self.state_data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class DatabaseManager:
    def __init__(self):
        self._engine = None
        self._async_session_maker = None
    
    def _get_engine_kwargs(self) -> Dict[str, Any]:
        kwargs = {
            "echo": settings.DATABASE_ECHO,
            "pool_size": settings.DATABASE_POOL_SIZE,
            "max_overflow": settings.DATABASE_MAX_OVERFLOW,
            "pool_recycle": settings.DATABASE_POOL_RECYCLE,
            "pool_pre_ping": True,
        }
        return kwargs
    
    async def init_engine(self):
        if self._engine is None:
            self._engine = create_async_engine(
                settings.DATABASE_URL,
                **self._get_engine_kwargs()
            )
            self._async_session_maker = async_sessionmaker(
                self._engine,
                class_=AsyncSession,
                expire_on_commit=False
            )
    
    @asynccontextmanager
    async def get_session(self) -> AsyncGenerator[AsyncSession, None]:
        if self._engine is None:
            await self.init_engine()
        
        async with self._async_session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
    
    async def create_tables(self):
        if self._engine is None:
            await self.init_engine()
        
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    
    async def close(self):
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._async_session_maker = None


db_manager = DatabaseManager()
