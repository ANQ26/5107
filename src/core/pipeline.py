import asyncio
import uuid
from typing import Optional, Dict, Any, List, Callable
from datetime import datetime
from enum import Enum
from dataclasses import dataclass, field
from loguru import logger

from src.models.product import ProductInfo, ProductRecommendation
from src.models.content import VideoScript
from src.models.video import Storyboard, RenderResult
from src.services.qwen_service import qwen_service, QwenService
from src.services.hyperframes_renderer import hyperframes_renderer, HyperFramesRenderer
from src.services.product_listener import ProductEvent, product_listener_manager


class PipelineStatus(str, Enum):
    PENDING = "pending"
    ANALYZING = "analyzing"
    GENERATING_SCRIPT = "generating_script"
    GENERATING_STORYBOARD = "generating_storyboard"
    RENDERING = "rendering"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class PipelineTask:
    task_id: str
    product: ProductInfo
    status: PipelineStatus = PipelineStatus.PENDING
    progress: float = 0.0
    recommendation: Optional[ProductRecommendation] = None
    script: Optional[VideoScript] = None
    storyboard: Optional[Storyboard] = None
    render_result: Optional[RenderResult] = None
    error_message: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "product_id": self.product.product_id,
            "product_name": self.product.name,
            "status": self.status.value,
            "progress": self.progress,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "error_message": self.error_message,
            "render_output": self.render_result.output_path if self.render_result else None,
            "duration": self.render_result.duration if self.render_result else 0
        }


class VideoPipeline:
    def __init__(self, qwen_service_instance: QwenService = None,
                 renderer: HyperFramesRenderer = None):
        self.qwen = qwen_service_instance or qwen_service
        self.renderer = renderer or hyperframes_renderer
        self._tasks: Dict[str, PipelineTask] = {}
        self._status_callbacks: List[Callable] = []
        self._semaphore = asyncio.Semaphore(5)
    
    def register_status_callback(self, callback: Callable[[PipelineTask], None]):
        self._status_callbacks.append(callback)
        logger.info("Registered pipeline status callback")
    
    def _notify_status_change(self, task: PipelineTask):
        for callback in self._status_callbacks:
            try:
                callback(task)
            except Exception as e:
                logger.error(f"Status callback error: {str(e)}")
    
    def create_task(self, product: ProductInfo) -> PipelineTask:
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        task = PipelineTask(
            task_id=task_id,
            product=product
        )
        self._tasks[task_id] = task
        logger.info(f"Created pipeline task: {task_id} for product: {product.product_id}")
        return task
    
    def get_task(self, task_id: str) -> Optional[PipelineTask]:
        return self._tasks.get(task_id)
    
    def list_tasks(self, status: Optional[PipelineStatus] = None) -> List[PipelineTask]:
        tasks = list(self._tasks.values())
        if status:
            tasks = [t for t in tasks if t.status == status]
        return tasks
    
    async def run_task(self, task: PipelineTask) -> PipelineTask:
        async with self._semaphore:
            task.started_at = datetime.now()
            task.status = PipelineStatus.ANALYZING
            task.progress = 0.1
            self._notify_status_change(task)
            
            try:
                logger.info(f"Starting pipeline for task: {task.task_id}")
                
                task.progress = 0.15
                task.recommendation = await self.qwen.analyze_product(task.product)
                logger.info(f"[{task.task_id}] Product analysis completed")
                
                task.status = PipelineStatus.GENERATING_SCRIPT
                task.progress = 0.3
                self._notify_status_change(task)
                
                task.script = await self.qwen.generate_video_script(
                    task.product, 
                    task.recommendation
                )
                logger.info(f"[{task.task_id}] Script generation completed")
                
                task.status = PipelineStatus.GENERATING_STORYBOARD
                task.progress = 0.5
                self._notify_status_change(task)
                
                task.storyboard = await self.qwen.generate_storyboard(
                    task.product,
                    task.script
                )
                logger.info(f"[{task.task_id}] Storyboard generation completed")
                
                task.status = PipelineStatus.RENDERING
                task.progress = 0.7
                self._notify_status_change(task)
                
                task.render_result = await self.renderer.render_storyboard(
                    task.storyboard,
                    task.product
                )
                
                if task.render_result.status == "failed":
                    raise Exception(task.render_result.error_message)
                
                task.progress = 1.0
                task.status = PipelineStatus.COMPLETED
                task.completed_at = datetime.now()
                
                self._notify_status_change(task)
                logger.info(f"[{task.task_id}] Pipeline completed successfully")
                
                return task
                
            except Exception as e:
                task.status = PipelineStatus.FAILED
                task.error_message = str(e)
                task.completed_at = datetime.now()
                self._notify_status_change(task)
                logger.error(f"[{task.task_id}] Pipeline failed: {str(e)}")
                return task
    
    async def process_product_event(self, event: ProductEvent) -> PipelineTask:
        task = self.create_task(event.product)
        asyncio.create_task(self.run_task(task))
        return task
    
    async def process_product(self, product: ProductInfo) -> PipelineTask:
        task = self.create_task(product)
        await self.run_task(task)
        return task
    
    def get_statistics(self) -> Dict[str, Any]:
        total = len(self._tasks)
        pending = sum(1 for t in self._tasks.values() if t.status == PipelineStatus.PENDING)
        running = sum(1 for t in self._tasks.values() 
                      if t.status in [PipelineStatus.ANALYZING, 
                                      PipelineStatus.GENERATING_SCRIPT,
                                      PipelineStatus.GENERATING_STORYBOARD,
                                      PipelineStatus.RENDERING])
        completed = sum(1 for t in self._tasks.values() if t.status == PipelineStatus.COMPLETED)
        failed = sum(1 for t in self._tasks.values() if t.status == PipelineStatus.FAILED)
        
        avg_duration = 0
        if completed > 0:
            durations = []
            for t in self._tasks.values():
                if t.completed_at and t.started_at:
                    durations.append((t.completed_at - t.started_at).total_seconds())
            if durations:
                avg_duration = sum(durations) / len(durations)
        
        return {
            "total_tasks": total,
            "pending": pending,
            "running": running,
            "completed": completed,
            "failed": failed,
            "average_duration_seconds": round(avg_duration, 2)
        }


video_pipeline = VideoPipeline()


def setup_pipeline_with_listeners():
    def on_product_event(event: ProductEvent):
        logger.info(f"Received product event: {event.event_id}")
        asyncio.create_task(video_pipeline.process_product_event(event))
    
    product_listener_manager.register_global_callback(on_product_event)
    logger.info("Pipeline connected to product listeners")
    
    return video_pipeline
