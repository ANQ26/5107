from typing import Optional, List, Dict, Any
from datetime import datetime
from sqlalchemy import select, update, delete, func, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from loguru import logger
import uuid

from src.core.database import (
    db_manager,
    Product, Task, EventLog, PollerCheckpoint,
    ProductPlatform, TaskStatus, EventType
)
from src.models.product import ProductInfo
from config.settings import settings


class DataServiceError(Exception):
    pass


class ProductDataService:
    @staticmethod
    async def get_by_product_id(product_id: str, session: AsyncSession = None) -> Optional[Product]:
        if session is None:
            async with db_manager.get_session() as s:
                return await ProductDataService.get_by_product_id(product_id, s)
        
        result = await session.execute(
            select(Product).where(Product.product_id == product_id)
        )
        return result.scalar_one_or_none()
    
    @staticmethod
    async def create_or_update(product_info: ProductInfo, session: AsyncSession = None) -> Product:
        if session is None:
            async with db_manager.get_session() as s:
                return await ProductDataService.create_or_update(product_info, s)
        
        existing = await ProductDataService.get_by_product_id(product_info.product_id, session)
        
        if existing:
            existing.name = product_info.name
            existing.description = product_info.description or existing.description
            existing.price = product_info.price
            existing.original_price = product_info.original_price
            existing.category = product_info.category
            existing.brand = product_info.brand
            existing.features = product_info.features
            existing.image_urls = product_info.image_urls
            existing.video_urls = product_info.video_urls
            existing.sales_count = product_info.sales_count
            existing.rating = product_info.rating
            
            logger.info(f"Updated product: {product_info.product_id}")
        else:
            platform_value = product_info.platform
            try:
                platform_enum = ProductPlatform(platform_value)
            except ValueError:
                platform_enum = ProductPlatform.MANUAL
            
            product = Product(
                product_id=product_info.product_id,
                name=product_info.name,
                description=product_info.description,
                price=product_info.price,
                original_price=product_info.original_price,
                category=product_info.category,
                brand=product_info.brand,
                features=product_info.features,
                image_urls=product_info.image_urls,
                video_urls=product_info.video_urls,
                sales_count=product_info.sales_count,
                rating=product_info.rating,
                platform=platform_enum,
                is_active=True
            )
            
            session.add(product)
            logger.info(f"Created product: {product_info.product_id}")
        
        await session.flush()
        return await ProductDataService.get_by_product_id(product_info.product_id, session)
    
    @staticmethod
    async def list_products(
        platform: Optional[str] = None,
        is_active: bool = True,
        limit: int = 100,
        offset: int = 0,
        session: AsyncSession = None
    ) -> List[Product]:
        if session is None:
            async with db_manager.get_session() as s:
                return await ProductDataService.list_products(platform, is_active, limit, offset, s)
        
        query = select(Product).where(Product.is_active == is_active)
        
        if platform:
            try:
                platform_enum = ProductPlatform(platform)
                query = query.where(Product.platform == platform_enum)
            except ValueError:
                pass
        
        query = query.order_by(Product.created_at.desc()).offset(offset).limit(limit)
        
        result = await session.execute(query)
        return list(result.scalars().all())
    
    @staticmethod
    async def count_products(
        platform: Optional[str] = None,
        is_active: bool = True,
        session: AsyncSession = None
    ) -> int:
        if session is None:
            async with db_manager.get_session() as s:
                return await ProductDataService.count_products(platform, is_active, s)
        
        query = select(func.count(Product.id)).where(Product.is_active == is_active)
        
        if platform:
            try:
                platform_enum = ProductPlatform(platform)
                query = query.where(Product.platform == platform_enum)
            except ValueError:
                pass
        
        result = await session.execute(query)
        return result.scalar() or 0


class TaskDataService:
    @staticmethod
    async def get_by_task_id(task_id: str, session: AsyncSession = None) -> Optional[Task]:
        if session is None:
            async with db_manager.get_session() as s:
                return await TaskDataService.get_by_task_id(task_id, s)
        
        result = await session.execute(
            select(Task).options(selectinload(Task.product)).where(Task.task_id == task_id)
        )
        return result.scalar_one_or_none()
    
    @staticmethod
    async def create(
        task_id: str,
        product_id: str,
        priority: int = 0,
        session: AsyncSession = None
    ) -> Task:
        if session is None:
            async with db_manager.get_session() as s:
                return await TaskDataService.create(task_id, product_id, priority, s)
        
        task = Task(
            task_id=task_id,
            product_id=product_id,
            status=TaskStatus.PENDING,
            progress=0.0,
            priority=priority,
            retry_count=0,
            max_retries=settings.TASK_RETRY_MAX_ATTEMPTS
        )
        
        session.add(task)
        await session.flush()
        
        logger.info(f"Created task: {task_id} for product: {product_id}")
        return await TaskDataService.get_by_task_id(task_id, session)
    
    @staticmethod
    async def update_status(
        task_id: str,
        status: TaskStatus,
        progress: Optional[float] = None,
        error_message: Optional[str] = None,
        session: AsyncSession = None
    ) -> Optional[Task]:
        if session is None:
            async with db_manager.get_session() as s:
                result = await TaskDataService.update_status(task_id, status, progress, error_message, s)
                await s.commit()
                return result
        
        task = await TaskDataService.get_by_task_id(task_id, session)
        if not task:
            logger.warning(f"Task not found: {task_id}")
            return None
        
        task.status = status
        
        if progress is not None:
            task.progress = max(0.0, min(1.0, progress))
        
        if status == TaskStatus.COMPLETED:
            task.completed_at = datetime.utcnow()
            logger.info(f"Task completed: {task_id}")
        elif status == TaskStatus.FAILED:
            task.error_message = error_message
            task.completed_at = datetime.utcnow()
            logger.error(f"Task failed: {task_id} - {error_message}")
        elif status == TaskStatus.RETRYING:
            task.retry_count = (task.retry_count or 0) + 1
            logger.warning(f"Task retrying: {task_id} (attempt {task.retry_count})")
        
        await session.flush()
        return task
    
    @staticmethod
    async def update_result(
        task_id: str,
        recommendation_data: Optional[Dict] = None,
        script_data: Optional[Dict] = None,
        storyboard_data: Optional[Dict] = None,
        render_data: Optional[Dict] = None,
        output_path: Optional[str] = None,
        video_duration: Optional[float] = None,
        file_size: Optional[int] = None,
        session: AsyncSession = None
    ) -> Optional[Task]:
        if session is None:
            async with db_manager.get_session() as s:
                result = await TaskDataService.update_result(
                    task_id, recommendation_data, script_data,
                    storyboard_data, render_data, output_path,
                    video_duration, file_size, s
                )
                await s.commit()
                return result
        
        task = await TaskDataService.get_by_task_id(task_id, session)
        if not task:
            return None
        
        if recommendation_data:
            task.recommendation_data = recommendation_data
        if script_data:
            task.script_data = script_data
        if storyboard_data:
            task.storyboard_data = storyboard_data
        if render_data:
            task.render_data = render_data
        if output_path:
            task.output_path = output_path
        if video_duration is not None:
            task.video_duration = video_duration
        if file_size is not None:
            task.file_size = file_size
        
        await session.flush()
        return task
    
    @staticmethod
    async def list_tasks(
        status: Optional[TaskStatus] = None,
        product_id: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
        session: AsyncSession = None
    ) -> List[Task]:
        if session is None:
            async with db_manager.get_session() as s:
                return await TaskDataService.list_tasks(status, product_id, limit, offset, s)
        
        query = select(Task).options(selectinload(Task.product))
        
        if status:
            query = query.where(Task.status == status)
        if product_id:
            query = query.where(Task.product_id == product_id)
        
        query = query.order_by(Task.created_at.desc()).offset(offset).limit(limit)
        
        result = await session.execute(query)
        return list(result.scalars().all())
    
    @staticmethod
    async def count_tasks(
        status: Optional[TaskStatus] = None,
        session: AsyncSession = None
    ) -> int:
        if session is None:
            async with db_manager.get_session() as s:
                return await TaskDataService.count_tasks(status, s)
        
        query = select(func.count(Task.id))
        if status:
            query = query.where(Task.status == status)
        
        result = await session.execute(query)
        return result.scalar() or 0
    
    @staticmethod
    async def get_stale_tasks(
        timeout_seconds: int = settings.TASK_TIMEOUT_SECONDS,
        session: AsyncSession = None
    ) -> List[Task]:
        if session is None:
            async with db_manager.get_session() as s:
                return await TaskDataService.get_stale_tasks(timeout_seconds, s)
        
        from datetime import timedelta
        
        cutoff_time = datetime.utcnow() - timedelta(seconds=timeout_seconds)
        
        query = select(Task).where(
            and_(
                Task.status.in_([TaskStatus.ANALYZING, TaskStatus.GENERATING_SCRIPT, 
                                 TaskStatus.GENERATING_STORYBOARD, TaskStatus.RENDERING]),
                Task.last_heartbeat_at < cutoff_time
            )
        )
        
        result = await session.execute(query)
        return list(result.scalars().all())


class EventLogService:
    @staticmethod
    async def log_event(
        event_type: EventType,
        message: str,
        product_id: Optional[str] = None,
        task_id: Optional[str] = None,
        details: Optional[Dict] = None,
        level: str = "INFO",
        session: AsyncSession = None
    ) -> EventLog:
        if session is None:
            async with db_manager.get_session() as s:
                result = await EventLogService.log_event(
                    event_type, message, product_id, task_id, details, level, s
                )
                await s.commit()
                return result
        
        event = EventLog(
            event_id=f"evt_{uuid.uuid4().hex[:12]}",
            event_type=event_type,
            product_id=product_id,
            task_id=task_id,
            message=message,
            details=details or {},
            level=level
        )
        
        session.add(event)
        await session.flush()
        
        log_method = logger.info
        if level == "WARNING":
            log_method = logger.warning
        elif level == "ERROR":
            log_method = logger.error
        elif level == "DEBUG":
            log_method = logger.debug
        
        log_method(f"[{event_type.value}] {message}")
        return event
    
    @staticmethod
    async def list_events(
        event_type: Optional[EventType] = None,
        level: Optional[str] = None,
        product_id: Optional[str] = None,
        task_id: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
        session: AsyncSession = None
    ) -> List[EventLog]:
        if session is None:
            async with db_manager.get_session() as s:
                return await EventLogService.list_events(
                    event_type, level, product_id, task_id, limit, offset, s
                )
        
        query = select(EventLog)
        
        if event_type:
            query = query.where(EventLog.event_type == event_type)
        if level:
            query = query.where(EventLog.level == level)
        if product_id:
            query = query.where(EventLog.product_id == product_id)
        if task_id:
            query = query.where(EventLog.task_id == task_id)
        
        query = query.order_by(EventLog.created_at.desc()).offset(offset).limit(limit)
        
        result = await session.execute(query)
        return list(result.scalars().all())


class PollerCheckpointService:
    @staticmethod
    async def get_by_platform(platform: str, session: AsyncSession = None) -> Optional[PollerCheckpoint]:
        if session is None:
            async with db_manager.get_session() as s:
                return await PollerCheckpointService.get_by_platform(platform, s)
        
        result = await session.execute(
            select(PollerCheckpoint).where(PollerCheckpoint.platform == platform)
        )
        return result.scalar_one_or_none()
    
    @staticmethod
    async def get_or_create(platform: str, session: AsyncSession = None) -> PollerCheckpoint:
        if session is None:
            async with db_manager.get_session() as s:
                result = await PollerCheckpointService.get_or_create(platform, s)
                await s.commit()
                return result
        
        checkpoint = await PollerCheckpointService.get_by_platform(platform, session)
        
        if not checkpoint:
            checkpoint = PollerCheckpoint(
                platform=platform,
                current_interval=settings.POLLER_BASE_INTERVAL,
                consecutive_failures=0,
                is_paused=False
            )
            session.add(checkpoint)
            await session.flush()
            logger.info(f"Created poller checkpoint for platform: {platform}")
        
        return checkpoint
    
    @staticmethod
    async def update_checkpoint(
        platform: str,
        last_product_id: Optional[str] = None,
        consecutive_failures: Optional[int] = None,
        current_interval: Optional[int] = None,
        is_paused: Optional[bool] = None,
        state_data: Optional[Dict] = None,
        session: AsyncSession = None
    ) -> Optional[PollerCheckpoint]:
        if session is None:
            async with db_manager.get_session() as s:
                result = await PollerCheckpointService.update_checkpoint(
                    platform, last_product_id, consecutive_failures,
                    current_interval, is_paused, state_data, s
                )
                await s.commit()
                return result
        
        checkpoint = await PollerCheckpointService.get_or_create(platform, session)
        
        if last_product_id:
            checkpoint.last_product_id = last_product_id
            checkpoint.last_check_at = datetime.utcnow()
        
        if consecutive_failures is not None:
            checkpoint.consecutive_failures = consecutive_failures
        
        if current_interval:
            checkpoint.current_interval = current_interval
        
        if is_paused is not None:
            checkpoint.is_paused = is_paused
        
        if state_data:
            existing = checkpoint.state_data or {}
            existing.update(state_data)
            checkpoint.state_data = existing
        
        checkpoint.last_synced_at = datetime.utcnow()
        logger.debug(f"Updated checkpoint for {platform}: failures={checkpoint.consecutive_failures}, interval={checkpoint.current_interval}")
        
        return checkpoint
    
    @staticmethod
    async def record_success(platform: str, last_product_id: Optional[str] = None, session: AsyncSession = None):
        base_interval = settings.POLLER_BASE_INTERVAL
        
        checkpoint = await PollerCheckpointService.get_or_create(platform, session)
        new_interval = max(settings.POLLER_MIN_INTERVAL, checkpoint.current_interval // 2)
        
        await PollerCheckpointService.update_checkpoint(
            platform=platform,
            last_product_id=last_product_id,
            consecutive_failures=0,
            current_interval=new_interval,
            session=session
        )
        
        logger.info(f"Poller success for {platform}, resetting interval to {new_interval}s")
    
    @staticmethod
    async def record_failure(platform: str, error_message: str, session: AsyncSession = None):
        checkpoint = await PollerCheckpointService.get_or_create(platform, session)
        
        new_failures = checkpoint.consecutive_failures + 1
        new_interval = min(
            settings.POLLER_MAX_INTERVAL,
            checkpoint.current_interval * settings.POLLER_RETRY_BACKOFF_BASE
        )
        
        should_pause = new_failures >= settings.POLLER_MAX_RETRIES
        
        await PollerCheckpointService.update_checkpoint(
            platform=platform,
            consecutive_failures=new_failures,
            current_interval=new_interval,
            is_paused=should_pause,
            state_data={"last_error": error_message},
            session=session
        )
        
        logger.warning(
            f"Poller failure for {platform} (attempt {new_failures}/{settings.POLLER_MAX_RETRIES}). "
            f"Interval: {new_interval}s. Paused: {should_pause}"
        )


product_data_service = ProductDataService()
task_data_service = TaskDataService()
event_log_service = EventLogService()
poller_checkpoint_service = PollerCheckpointService()
