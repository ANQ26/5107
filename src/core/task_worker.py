import asyncio
import uuid
import signal
import traceback
from typing import Optional, Dict, Any, List
from datetime import datetime
from loguru import logger
from abc import ABC, abstractmethod

from src.core.redis_manager import (
    redis_queue_manager,
    QueueTask,
    TaskType,
    TaskPriority
)
from src.core.database import TaskStatus, EventType
from src.services.data_service import (
    task_data_service,
    product_data_service,
    event_log_service
)
from src.models.product import ProductInfo
from src.services.qwen_service import qwen_service
from src.services.hyperframes_renderer import hyperframes_renderer
from config.settings import settings


class WorkerState:
    IDLE = "idle"
    WORKING = "working"
    STOPPING = "stopping"
    STOPPED = "stopped"


class BaseTaskHandler(ABC):
    @abstractmethod
    async def handle(self, task: QueueTask) -> bool:
        pass
    
    @abstractmethod
    def task_type(self) -> TaskType:
        pass


class FullPipelineHandler(BaseTaskHandler):
    def __init__(self):
        self._qwen = qwen_service
        self._renderer = hyperframes_renderer
    
    def task_type(self) -> TaskType:
        return TaskType.FULL_PIPELINE
    
    async def handle(self, queue_task: QueueTask) -> bool:
        task_id = queue_task.task_id
        product_id = queue_task.product_id
        
        logger.info(f"Starting full pipeline for task {task_id}, product {product_id}")
        
        db_task = await task_data_service.get_by_task_id(task_id)
        if not db_task:
            logger.error(f"Task {task_id} not found in database")
            return False
        
        product = await product_data_service.get_by_product_id(product_id)
        if not product:
            logger.error(f"Product {product_id} not found in database")
            await task_data_service.update_status(
                task_id,
                TaskStatus.FAILED,
                error_message=f"Product {product_id} not found"
            )
            return False
        
        product_info = ProductInfo(
            product_id=product.product_id,
            name=product.name,
            description=product.description or "",
            price=product.price,
            original_price=product.original_price,
            category=product.category,
            brand=product.brand,
            features=product.features or [],
            image_urls=product.image_urls or [],
            video_urls=product.video_urls or [],
            sales_count=product.sales_count,
            rating=product.rating,
            platform=product.platform.value if hasattr(product.platform, 'value') else product.platform
        )
        
        try:
            await task_data_service.update_status(
                task_id,
                TaskStatus.ANALYZING,
                progress=0.1
            )
            
            await event_log_service.log_event(
                event_type=EventType.TASK_STARTED,
                message=f"Task {task_id} started analyzing product",
                task_id=task_id,
                product_id=product_id,
                level="INFO"
            )
            
            recommendation = await self._qwen.analyze_product(product_info)
            
            await task_data_service.update_result(
                task_id,
                recommendation_data={
                    "unique_selling_points": recommendation.unique_selling_points,
                    "target_audience": recommendation.target_audience,
                    "pain_points": recommendation.pain_points
                }
            )
            
            await task_data_service.update_status(
                task_id,
                TaskStatus.GENERATING_SCRIPT,
                progress=0.3
            )
            
            script = await self._qwen.generate_video_script(product_info, recommendation)
            
            await task_data_service.update_result(
                task_id,
                script_data={
                    "script_id": script.script_id,
                    "title": script.title,
                    "hook_text": script.hook_text,
                    "problem_text": script.problem_text,
                    "solution_text": script.solution_text,
                    "benefit_text": script.benefit_text,
                    "cta_text": script.cta_text,
                    "hashtags": script.hashtags
                }
            )
            
            await task_data_service.update_status(
                task_id,
                TaskStatus.GENERATING_STORYBOARD,
                progress=0.5
            )
            
            storyboard = await self._qwen.generate_storyboard(product_info, script)
            
            await task_data_service.update_result(
                task_id,
                storyboard_data={
                    "storyboard_id": storyboard.storyboard_id,
                    "aspect_ratio": storyboard.aspect_ratio,
                    "total_duration": storyboard.total_duration,
                    "shots_count": len(storyboard.shots)
                }
            )
            
            await task_data_service.update_status(
                task_id,
                TaskStatus.RENDERING,
                progress=0.7
            )
            
            render_result = await self._renderer.render_storyboard(storyboard, product_info)
            
            if render_result.status == "failed":
                raise Exception(render_result.error_message)
            
            await task_data_service.update_result(
                task_id,
                render_data={
                    "render_id": render_result.render_id,
                    "duration": render_result.duration,
                    "file_size": render_result.file_size,
                    "resolution": render_result.resolution
                },
                output_path=render_result.output_path,
                output_url=render_result.output_url,
                video_duration=render_result.duration,
                file_size=render_result.file_size
            )
            
            await task_data_service.update_status(
                task_id,
                TaskStatus.COMPLETED,
                progress=1.0
            )
            
            await event_log_service.log_event(
                event_type=EventType.TASK_COMPLETED,
                message=f"Task {task_id} completed successfully",
                task_id=task_id,
                product_id=product_id,
                details={
                    "output_path": render_result.output_path,
                    "duration": render_result.duration,
                    "file_size": render_result.file_size
                },
                level="INFO"
            )
            
            logger.info(f"Task {task_id} completed successfully")
            return True
            
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Task {task_id} failed: {error_msg}")
            logger.error(traceback.format_exc())
            
            if queue_task.retries < queue_task.max_retries:
                await event_log_service.log_event(
                    event_type=EventType.TASK_RETRY,
                    message=f"Task {task_id} scheduled for retry (attempt {queue_task.retries + 1}/{queue_task.max_retries})",
                    task_id=task_id,
                    product_id=product_id,
                    details={"error": error_msg},
                    level="WARNING"
                )
                return False
            else:
                await task_data_service.update_status(
                    task_id,
                    TaskStatus.FAILED,
                    error_message=error_msg
                )
                
                await event_log_service.log_event(
                    event_type=EventType.TASK_FAILED,
                    message=f"Task {task_id} failed after {queue_task.max_retries} attempts",
                    task_id=task_id,
                    product_id=product_id,
                    details={"error": error_msg, "traceback": traceback.format_exc()},
                    level="ERROR"
                )
                
                return False


class TaskWorker:
    def __init__(self, worker_id: str = None, max_tasks: int = None):
        self._worker_id = worker_id or f"worker_{uuid.uuid4().hex[:8]}"
        self._max_tasks = max_tasks or settings.CONCURRENCY_MAX_PER_WORKER
        self._state = WorkerState.IDLE
        self._running = False
        self._current_tasks: Dict[str, QueueTask] = {}
        self._handlers: Dict[TaskType, BaseTaskHandler] = {}
        self._loop_task: Optional[asyncio.Task] = None
        
        self._register_handlers()
    
    def _register_handlers(self):
        handlers = [
            FullPipelineHandler(),
        ]
        
        for handler in handlers:
            self._handlers[handler.task_type()] = handler
            logger.info(f"Registered handler for task type: {handler.task_type().value}")
    
    @property
    def worker_id(self) -> str:
        return self._worker_id
    
    @property
    def state(self) -> str:
        return self._state
    
    @property
    def current_task_count(self) -> int:
        return len(self._current_tasks)
    
    async def start(self):
        if self._running:
            return
        
        self._running = True
        self._state = WorkerState.IDLE
        self._loop_task = asyncio.create_task(self._worker_loop())
        
        logger.info(f"Worker {self._worker_id} started with max_tasks={self._max_tasks}")
    
    async def stop(self):
        if not self._running:
            return
        
        logger.info(f"Stopping worker {self._worker_id}")
        self._state = WorkerState.STOPPING
        self._running = False
        
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        
        self._state = WorkerState.STOPPED
        logger.info(f"Worker {self._worker_id} stopped")
    
    async def _worker_loop(self):
        while self._running:
            try:
                if self.current_task_count >= self._max_tasks:
                    await asyncio.sleep(1)
                    continue
                
                self._state = WorkerState.IDLE
                
                queue_task = await redis_queue_manager.dequeue_task(timeout=5)
                
                if queue_task is None:
                    continue
                
                if self.current_task_count >= self._max_tasks:
                    logger.warning("Worker at capacity, requeueing task")
                    await redis_queue_manager.enqueue_task(queue_task)
                    continue
                
                self._state = WorkerState.WORKING
                self._current_tasks[queue_task.task_id] = queue_task
                
                asyncio.create_task(self._process_task(queue_task))
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Worker loop error: {e}")
                await asyncio.sleep(1)
    
    async def _process_task(self, queue_task: QueueTask):
        task_id = queue_task.task_id
        
        try:
            handler = self._handlers.get(queue_task.task_type)
            
            if handler is None:
                logger.error(f"No handler for task type: {queue_task.task_type}")
                await redis_queue_manager.acknowledge_task(
                    queue_task,
                    success=False,
                    error_message=f"No handler for task type {queue_task.task_type}"
                )
                return
            
            success = await handler.handle(queue_task)
            
            await redis_queue_manager.acknowledge_task(
                queue_task,
                success=success,
                error_message=None if success else "Handler execution failed"
            )
            
        except Exception as e:
            logger.error(f"Error processing task {task_id}: {e}")
            await redis_queue_manager.acknowledge_task(
                queue_task,
                success=False,
                error_message=str(e)
            )
        finally:
            self._current_tasks.pop(task_id, None)
            if not self._current_tasks and self._state == WorkerState.WORKING:
                self._state = WorkerState.IDLE
    
    def get_status(self) -> Dict[str, Any]:
        return {
            "worker_id": self._worker_id,
            "state": self._state,
            "max_tasks": self._max_tasks,
            "current_task_count": self.current_task_count,
            "running": self._running,
            "current_tasks": list(self._current_tasks.keys())
        }


class WorkerPool:
    def __init__(self, worker_count: int = None):
        self._worker_count = worker_count or settings.QUEUE_WORKER_COUNT
        self._workers: List[TaskWorker] = []
        self._running = False
    
    async def start(self):
        if self._running:
            return
        
        logger.info(f"Starting worker pool with {self._worker_count} workers")
        
        for i in range(self._worker_count):
            worker = TaskWorker(worker_id=f"worker_{i}")
            await worker.start()
            self._workers.append(worker)
        
        self._running = True
        logger.info("Worker pool started")
    
    async def stop(self):
        if not self._running:
            return
        
        logger.info("Stopping worker pool")
        
        for worker in self._workers:
            await worker.stop()
        
        self._workers = []
        self._running = False
        logger.info("Worker pool stopped")
    
    def get_status(self) -> Dict[str, Any]:
        return {
            "worker_count": self._worker_count,
            "running": self._running,
            "workers": [worker.get_status() for worker in self._workers]
        }


worker_pool = WorkerPool()
