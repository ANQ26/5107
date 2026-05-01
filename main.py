import asyncio
import uuid
import os
from contextlib import asynccontextmanager
from typing import Optional, List, Dict, Any
from datetime import datetime
from fastapi import FastAPI, HTTPException, BackgroundTasks, Request, Depends, status
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, validator
from loguru import logger
import sys

sys.path.insert(0, ".")

from config.settings import settings
from src.models.product import ProductInfo
from src.core.database import TaskStatus, EventType, db_manager
from src.core.redis_manager import (
    redis_queue_manager,
    QueueTask,
    TaskType,
    TaskPriority
)
from src.core.task_worker import worker_pool, WorkerState
from src.services.enhanced_listener import enhanced_listener_manager
from src.services.data_service import (
    product_data_service,
    task_data_service,
    event_log_service,
    poller_checkpoint_service
)
from src.core.security import (
    api_key_validator,
    input_validator,
    product_request_validator,
    create_access_token,
    get_current_user,
    SecurityLevel
)
from src.services.qwen_service import qwen_service
from src.services.hyperframes_renderer import hyperframes_renderer
from src.core.pipeline import (
    video_pipeline,
    PipelineStatus,
    PipelineTask
)


class ProductCreateRequest(BaseModel):
    product_id: str
    name: str
    description: str = ""
    price: Optional[float] = None
    original_price: Optional[float] = None
    category: Optional[str] = None
    brand: Optional[str] = None
    features: List[str] = []
    image_urls: List[str] = []
    video_urls: List[str] = []
    sales_count: Optional[int] = None
    rating: Optional[float] = None
    platform: str = "manual"
    
    @validator('product_id')
    def validate_product_id(cls, v):
        if not input_validator.validate_product_id(v):
            raise ValueError('Invalid product_id format')
        return v
    
    @validator('price')
    def validate_price(cls, v):
        if v is not None and v < 0:
            raise ValueError('Price must be non-negative')
        return v
    
    @validator('rating')
    def validate_rating(cls, v):
        if v is not None and (v < 0 or v > 5):
            raise ValueError('Rating must be between 0 and 5')
        return v


class TaskResponse(BaseModel):
    task_id: str
    product_id: str
    product_name: str
    status: str
    progress: float
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    output_path: Optional[str] = None
    output_url: Optional[str] = None
    error_message: Optional[str] = None


class StatisticsResponse(BaseModel):
    total_products: int
    total_tasks: int
    pending_tasks: int
    running_tasks: int
    completed_tasks: int
    failed_tasks: int
    queue_stats: Dict[str, Any]
    worker_pool_stats: Dict[str, Any]


class SystemStatusResponse(BaseModel):
    status: str
    version: str
    environment: str
    uptime_seconds: float
    database_status: str
    redis_status: str
    listeners_status: Dict[str, Any]
    worker_pool_status: Dict[str, Any]


_startup_time = datetime.now()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _startup_time
    
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION}")
    logger.info(f"Environment: {settings.ENVIRONMENT}")
    logger.info(f"Output directory: {settings.OUTPUT_DIR}")
    
    try:
        await db_manager.init_engine()
        await db_manager.create_tables()
        logger.info("Database initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")
        raise
    
    try:
        await redis_queue_manager.init_redis()
        logger.info("Redis initialized successfully")
    except Exception as e:
        logger.warning(f"Redis not available, running in mock mode: {e}")
    
    try:
        await worker_pool.start()
        logger.info("Worker pool started")
    except Exception as e:
        logger.error(f"Failed to start worker pool: {e}")
        raise
    
    try:
        await enhanced_listener_manager.start_all()
        logger.info("Enhanced listeners started")
    except Exception as e:
        logger.error(f"Failed to start enhanced listeners: {e}")
        raise
    
    _startup_time = datetime.now()
    
    logger.info(f"{settings.PROJECT_NAME} v{settings.VERSION} is running!")
    
    yield
    
    logger.info("Shutting down...")
    
    try:
        await enhanced_listener_manager.stop_all()
        logger.info("Enhanced listeners stopped")
    except Exception as e:
        logger.error(f"Error stopping enhanced listeners: {e}")
    
    try:
        await worker_pool.stop()
        logger.info("Worker pool stopped")
    except Exception as e:
        logger.error(f"Error stopping worker pool: {e}")
    
    try:
        await redis_queue_manager.close()
        logger.info("Redis connection closed")
    except Exception as e:
        logger.error(f"Error closing Redis: {e}")
    
    try:
        await db_manager.close()
        logger.info("Database connection closed")
    except Exception as e:
        logger.error(f"Error closing database: {e}")
    
    logger.info("Shutdown complete")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="全自动化电商视频生产流水线 v2.0 - 代码即视频",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.SECURITY_CORS_ORIGINS if settings.SECURITY_CORS_ORIGINS != ["*"] else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

security = HTTPBearer(auto_error=False)


async def get_api_key_auth(request: Request):
    if not api_key_validator.validate(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing API key"
        )
    return True


async def optional_api_key_auth(request: Request):
    return api_key_validator.validate(request)


@app.get("/")
async def root():
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "status": "running",
        "environment": settings.ENVIRONMENT,
        "features": [
            "商品上新事件监听（轮询+Webhook）",
            "Qwen大模型文案生成",
            "分镜脚本自动生成",
            "HyperFrames实时渲染",
            "Redis异步任务队列",
            "数据库持久化",
            "熔断机制与重试",
            "API安全认证"
        ]
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


@app.get("/api/status", response_model=SystemStatusResponse)
async def get_system_status():
    global _startup_time
    
    uptime = (datetime.now() - _startup_time).total_seconds()
    
    database_status = "connected" if db_manager._engine else "disconnected"
    redis_status = "connected" if redis_queue_manager._redis and not redis_queue_manager._mock_mode else "mock"
    
    listeners_status = enhanced_listener_manager.get_all_status()
    worker_pool_status = worker_pool.get_status()
    
    return SystemStatusResponse(
        status="running",
        version=settings.VERSION,
        environment=settings.ENVIRONMENT,
        uptime_seconds=uptime,
        database_status=database_status,
        redis_status=redis_status,
        listeners_status=listeners_status,
        worker_pool_status=worker_pool_status
    )


@app.post("/api/products", response_model=TaskResponse)
async def create_product(
    product: ProductCreateRequest,
    background_tasks: BackgroundTasks,
    auth: bool = Depends(get_api_key_auth)
):
    validation_result = product_request_validator.validate(product.dict())
    if not validation_result.valid:
        raise HTTPException(
            status_code=400,
            detail={"errors": validation_result.errors, "warnings": validation_result.warnings}
        )
    
    product_info = ProductInfo(
        product_id=product.product_id,
        name=product.name,
        description=product.description or "",
        price=product.price,
        original_price=product.original_price,
        category=product.category,
        brand=product.brand,
        features=product.features,
        image_urls=product.image_urls,
        video_urls=product.video_urls,
        sales_count=product.sales_count,
        rating=product.rating,
        platform=product.platform
    )
    
    db_product = await product_data_service.create_or_update(product_info)
    
    queue_task = await redis_queue_manager.create_full_pipeline_task(
        product_id=product.product_id,
        priority=TaskPriority.NORMAL,
        payload={"platform": product.platform, "source": "api"}
    )
    
    await task_data_service.create(
        task_id=queue_task.task_id,
        product_id=product.product_id,
        priority=queue_task.priority.value
    )
    
    await event_log_service.log_event(
        event_type=EventType.PRODUCT_CREATED,
        message=f"New product created via API: {product.name}",
        product_id=product.product_id,
        level="INFO"
    )
    
    logger.info(f"Created task {queue_task.task_id} for product {product.product_id}")
    
    return TaskResponse(
        task_id=queue_task.task_id,
        product_id=product.product_id,
        product_name=product.name,
        status=TaskStatus.PENDING.value,
        progress=0.0,
        created_at=datetime.now().isoformat()
    )


@app.get("/api/tasks/{task_id}", response_model=TaskResponse)
async def get_task(task_id: str, auth: bool = Depends(optional_api_key_auth)):
    db_task = await task_data_service.get_by_task_id(task_id)
    
    if not db_task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    return TaskResponse(
        task_id=db_task.task_id,
        product_id=db_task.product_id,
        product_name=db_task.product.name if db_task.product else "Unknown",
        status=db_task.status.value if hasattr(db_task.status, 'value') else db_task.status,
        progress=db_task.progress,
        created_at=db_task.created_at.isoformat() if db_task.created_at else None,
        started_at=db_task.started_at.isoformat() if db_task.started_at else None,
        completed_at=db_task.completed_at.isoformat() if db_task.completed_at else None,
        output_path=db_task.output_path,
        output_url=db_task.output_url,
        error_message=db_task.error_message
    )


@app.get("/api/tasks", response_model=List[TaskResponse])
async def list_tasks(
    status: Optional[str] = None,
    product_id: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    auth: bool = Depends(optional_api_key_auth)
):
    filter_status = None
    if status:
        try:
            filter_status = TaskStatus(status.lower())
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid status")
    
    tasks = await task_data_service.list_tasks(
        status=filter_status,
        product_id=product_id,
        limit=limit,
        offset=offset
    )
    
    return [
        TaskResponse(
            task_id=t.task_id,
            product_id=t.product_id,
            product_name=t.product.name if t.product else "Unknown",
            status=t.status.value if hasattr(t.status, 'value') else t.status,
            progress=t.progress,
            created_at=t.created_at.isoformat() if t.created_at else None,
            started_at=t.started_at.isoformat() if t.started_at else None,
            completed_at=t.completed_at.isoformat() if t.completed_at else None,
            output_path=t.output_path,
            output_url=t.output_url,
            error_message=t.error_message
        )
        for t in tasks
    ]


@app.get("/api/stats", response_model=StatisticsResponse)
async def get_statistics(auth: bool = Depends(optional_api_key_auth)):
    total_products = await product_data_service.count_products()
    total_tasks = await task_data_service.count_tasks()
    pending_tasks = await task_data_service.count_tasks(TaskStatus.PENDING)
    running_tasks = sum([
        await task_data_service.count_tasks(TaskStatus.ANALYZING),
        await task_data_service.count_tasks(TaskStatus.GENERATING_SCRIPT),
        await task_data_service.count_tasks(TaskStatus.GENERATING_STORYBOARD),
        await task_data_service.count_tasks(TaskStatus.RENDERING)
    ])
    completed_tasks = await task_data_service.count_tasks(TaskStatus.COMPLETED)
    failed_tasks = await task_data_service.count_tasks(TaskStatus.FAILED)
    
    queue_stats = await redis_queue_manager.get_queue_stats()
    worker_pool_stats = worker_pool.get_status()
    
    return StatisticsResponse(
        total_products=total_products,
        total_tasks=total_tasks,
        pending_tasks=pending_tasks,
        running_tasks=running_tasks,
        completed_tasks=completed_tasks,
        failed_tasks=failed_tasks,
        queue_stats=queue_stats,
        worker_pool_stats=worker_pool_stats
    )


@app.post("/api/simulate/product")
async def simulate_new_product(
    background_tasks: BackgroundTasks,
    auth: bool = Depends(get_api_key_auth)
):
    sample_product = ProductInfo(
        product_id=f"sample_{uuid.uuid4().hex[:8]}",
        name="智能无线蓝牙耳机",
        description="高品质无线蓝牙耳机，支持主动降噪，续航长达30小时。采用人体工学设计，佩戴舒适。",
        price=199.0,
        original_price=399.0,
        category="电子产品",
        brand="TechPro",
        features=["主动降噪", "30小时续航", "蓝牙5.3", "IPX5防水", "高清通话"],
        image_urls=[],
        sales_count=15680,
        rating=4.8,
        platform="test"
    )
    
    db_product = await product_data_service.create_or_update(sample_product)
    
    queue_task = await redis_queue_manager.create_full_pipeline_task(
        product_id=sample_product.product_id,
        priority=TaskPriority.HIGH,
        payload={"platform": "test", "source": "simulation"}
    )
    
    await task_data_service.create(
        task_id=queue_task.task_id,
        product_id=sample_product.product_id,
        priority=queue_task.priority.value
    )
    
    await event_log_service.log_event(
        event_type=EventType.PRODUCT_CREATED,
        message=f"Simulated new product: {sample_product.name}",
        product_id=sample_product.product_id,
        level="INFO"
    )
    
    return {
        "message": "Sample product simulation started",
        "task_id": queue_task.task_id,
        "product": {
            "product_id": sample_product.product_id,
            "name": sample_product.name
        }
    }


@app.get("/api/output/{filename}")
async def get_output_file(filename: str, auth: bool = Depends(optional_api_key_auth)):
    output_dir = settings.OUTPUT_DIR
    file_path = os.path.join(output_dir, filename)
    
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
    
    return FileResponse(
        path=file_path,
        media_type="video/mp4",
        filename=filename
    )


@app.post("/api/webhook/{platform}")
async def platform_webhook(
    platform: str,
    payload: dict,
    request: Request,
    background_tasks: BackgroundTasks
):
    signature = request.headers.get("X-Signature") or request.headers.get("signature")
    
    if platform == "jd":
        if settings.JD_ENABLED:
            jd_listener = enhanced_listener_manager._jd_listener
            if jd_listener:
                result = await jd_listener._handle_webhook(payload, signature)
                return result
    
    raise HTTPException(status_code=404, detail=f"Platform {platform} not found or not enabled")


@app.get("/api/listeners/status")
async def get_listeners_status(auth: bool = Depends(get_api_key_auth)):
    return enhanced_listener_manager.get_all_status()


@app.get("/api/workers/status")
async def get_workers_status(auth: bool = Depends(get_api_key_auth)):
    return worker_pool.get_status()


@app.get("/api/queue/status")
async def get_queue_status(auth: bool = Depends(get_api_key_auth)):
    return await redis_queue_manager.get_queue_stats()


@app.get("/api/events")
async def get_events(
    level: Optional[str] = None,
    event_type: Optional[str] = None,
    limit: int = 100,
    auth: bool = Depends(get_api_key_auth)
):
    events = await event_log_service.list_events(
        level=level,
        limit=limit
    )
    
    return [e.to_dict() for e in events]


@app.post("/api/auth/token")
async def create_token():
    if not settings.SECURITY_API_KEY:
        raise HTTPException(
            status_code=400,
            detail="API key authentication is not configured"
        )
    
    token = create_access_token(data={"sub": "api_user"})
    return {"access_token": token, "token_type": "bearer"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True
    )
