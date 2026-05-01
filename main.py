import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import Optional, List
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from loguru import logger
import sys

sys.path.insert(0, ".")

from config.settings import settings
from src.models.product import ProductInfo
from src.core.pipeline import (
    video_pipeline, 
    setup_pipeline_with_listeners,
    PipelineStatus,
    PipelineTask
)
from src.services.product_listener import product_listener_manager
from src.services.hyperframes_renderer import hyperframes_renderer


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


class TaskResponse(BaseModel):
    task_id: str
    product_id: str
    product_name: str
    status: str
    progress: float
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    render_output: Optional[str] = None
    error_message: Optional[str] = None


class StatisticsResponse(BaseModel):
    total_tasks: int
    pending: int
    running: int
    completed: int
    failed: int
    average_duration_seconds: float


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_pipeline_with_listeners()
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION}")
    logger.info(f"Output directory: {settings.OUTPUT_DIR}")
    logger.info(f"Resolution: {settings.HYPERFRAMES_CONFIG.get('resolution')}")
    yield
    logger.info("Shutting down...")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="全自动化电商视频生产流水线 - 代码即视频",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "status": "running",
        "features": [
            "商品上新事件监听",
            "Qwen大模型文案生成",
            "分镜脚本自动生成",
            "HyperFrames实时渲染",
            "代码即视频架构"
        ]
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


@app.post("/api/products", response_model=TaskResponse)
async def create_product(product: ProductCreateRequest, background_tasks: BackgroundTasks):
    product_info = ProductInfo(
        product_id=product.product_id,
        name=product.name,
        description=product.description,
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
    
    task = video_pipeline.create_task(product_info)
    background_tasks.add_task(video_pipeline.run_task, task)
    
    logger.info(f"Created task {task.task_id} for product {product.product_id}")
    
    return TaskResponse(**task.to_dict())


@app.get("/api/tasks/{task_id}", response_model=TaskResponse)
async def get_task(task_id: str):
    task = video_pipeline.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return TaskResponse(**task.to_dict())


@app.get("/api/tasks", response_model=List[TaskResponse])
async def list_tasks(status: Optional[str] = None):
    filter_status = None
    if status:
        try:
            filter_status = PipelineStatus(status.lower())
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid status")
    
    tasks = video_pipeline.list_tasks(filter_status)
    return [TaskResponse(**t.to_dict()) for t in tasks]


@app.get("/api/stats", response_model=StatisticsResponse)
async def get_statistics():
    stats = video_pipeline.get_statistics()
    return StatisticsResponse(**stats)


@app.post("/api/simulate/product")
async def simulate_new_product(background_tasks: BackgroundTasks):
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
    
    task = video_pipeline.create_task(sample_product)
    background_tasks.add_task(video_pipeline.run_task, task)
    
    return {
        "message": "Sample product simulation started",
        "task_id": task.task_id,
        "product": {
            "product_id": sample_product.product_id,
            "name": sample_product.name
        }
    }


@app.get("/api/output/{filename}")
async def get_output_file(filename: str):
    output_dir = settings.OUTPUT_DIR
    file_path = f"{output_dir}/{filename}"
    
    import os
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
    
    return FileResponse(
        path=file_path,
        media_type="video/mp4",
        filename=filename
    )


@app.post("/api/webhook/{platform}")
async def platform_webhook(platform: str, payload: dict):
    listener = product_listener_manager.get_listener(platform)
    if not listener:
        raise HTTPException(status_code=404, detail=f"Platform {platform} not found")
    
    if hasattr(listener, 'handle_webhook'):
        event = listener.handle_webhook(payload)
        if event:
            return {
                "status": "received",
                "event_id": event.event_id,
                "product_id": event.product.product_id
            }
    
    return {"status": "ignored"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True
    )
