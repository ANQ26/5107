import asyncio
import json
import uuid
import time
from typing import Optional, Dict, Any, List, Callable, AsyncGenerator
from datetime import datetime, timedelta
from contextlib import asynccontextmanager
from enum import Enum
from dataclasses import dataclass, asdict

try:
    import aioredis
    from aioredis import Redis as AsyncRedis
    HAS_REDIS = True
except ImportError:
    HAS_REDIS = False
    AsyncRedis = None

from loguru import logger
from config.settings import settings


class TaskPriority(int, Enum):
    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


class TaskType(str, Enum):
    PRODUCT_ANALYSIS = "product_analysis"
    SCRIPT_GENERATION = "script_generation"
    STORYBOARD_GENERATION = "storyboard_generation"
    VIDEO_RENDERING = "video_rendering"
    FULL_PIPELINE = "full_pipeline"


class QueueType(str, Enum):
    TASK_QUEUE = "video_pipeline:tasks"
    DELAYED_QUEUE = "video_pipeline:delayed"
    DEAD_LETTER_QUEUE = "video_pipeline:dead_letter"
    PROCESSING_SET = "video_pipeline:processing"
    COMPLETED_SET = "video_pipeline:completed"
    FAILED_SET = "video_pipeline:failed"


@dataclass
class QueueTask:
    task_id: str
    task_type: TaskType
    product_id: str
    priority: TaskPriority = TaskPriority.NORMAL
    payload: Dict[str, Any] = None
    retries: int = 0
    max_retries: int = 3
    created_at: float = None
    scheduled_at: float = None
    
    def __post_init__(self):
        if self.created_at is None:
            self.created_at = time.time()
        if self.payload is None:
            self.payload = {}
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type.value if isinstance(self.task_type, TaskType) else self.task_type,
            "product_id": self.product_id,
            "priority": self.priority.value if isinstance(self.priority, TaskPriority) else self.priority,
            "payload": self.payload,
            "retries": self.retries,
            "max_retries": self.max_retries,
            "created_at": self.created_at,
            "scheduled_at": self.scheduled_at,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "QueueTask":
        return cls(
            task_id=data["task_id"],
            task_type=TaskType(data["task_type"]) if isinstance(data["task_type"], str) else data["task_type"],
            product_id=data["product_id"],
            priority=TaskPriority(data["priority"]) if isinstance(data["priority"], int) else data["priority"],
            payload=data.get("payload", {}),
            retries=data.get("retries", 0),
            max_retries=data.get("max_retries", 3),
            created_at=data.get("created_at"),
            scheduled_at=data.get("scheduled_at"),
        )


class RateLimiter:
    def __init__(self, redis_client: AsyncRedis, 
                 per_minute: int = 60,
                 per_hour: int = 1000,
                 prefix: str = "rate_limit"):
        self._redis = redis_client
        self._per_minute = per_minute
        self._per_hour = per_hour
        self._prefix = prefix
    
    async def check_and_acquire(self, key: str) -> bool:
        if not settings.RATE_LIMIT_ENABLED:
            return True
        
        minute_key = f"{self._prefix}:{key}:minute:{int(time.time() // 60)}"
        hour_key = f"{self._prefix}:{key}:hour:{int(time.time() // 3600)}"
        
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(minute_key)
            pipe.incr(hour_key)
            pipe.expire(minute_key, 120)
            pipe.expire(hour_key, 7200)
            results = await pipe.execute()
        
        minute_count = results[0]
        hour_count = results[1]
        
        if minute_count > self._per_minute:
            logger.warning(f"Rate limit exceeded for {key} (minute: {minute_count}/{self._per_minute})")
            return False
        
        if hour_count > self._per_hour:
            logger.warning(f"Rate limit exceeded for {key} (hour: {hour_count}/{self._per_hour})")
            return False
        
        return True
    
    async def get_current_usage(self, key: str) -> Dict[str, Any]:
        minute_key = f"{self._prefix}:{key}:minute:{int(time.time() // 60)}"
        hour_key = f"{self._prefix}:{key}:hour:{int(time.time() // 3600)}"
        
        minute_count = await self._redis.get(minute_key) or 0
        hour_count = await self._redis.get(hour_key) or 0
        
        return {
            "per_minute": {
                "current": int(minute_count),
                "limit": self._per_minute,
                "remaining": max(0, self._per_minute - int(minute_count))
            },
            "per_hour": {
                "current": int(hour_count),
                "limit": self._per_hour,
                "remaining": max(0, self._per_hour - int(hour_count))
            }
        }


class SemaphoreManager:
    def __init__(self, redis_client: AsyncRedis,
                 max_concurrent: int = 5,
                 semaphore_key: str = "video_pipeline:semaphore"):
        self._redis = redis_client
        self._max_concurrent = max_concurrent
        self._semaphore_key = semaphore_key
        self._lock_key = f"{semaphore_key}:lock"
    
    async def acquire(self, worker_id: str, timeout: int = 300) -> bool:
        lock_acquired = await self._redis.set(
            self._lock_key,
            worker_id,
            nx=True,
            ex=10
        )
        
        if not lock_acquired:
            for _ in range(50):
                await asyncio.sleep(0.1)
                lock_acquired = await self._redis.set(
                    self._lock_key,
                    worker_id,
                    nx=True,
                    ex=10
                )
                if lock_acquired:
                    break
        
        if not lock_acquired:
            logger.warning(f"Could not acquire semaphore lock for {worker_id}")
            return False
        
        try:
            current_count = await self._redis.scard(self._semaphore_key)
            
            if current_count >= self._max_concurrent:
                logger.debug(f"Semaphore full: {current_count}/{self._max_concurrent}")
                return False
            
            await self._redis.sadd(self._semaphore_key, worker_id)
            await self._redis.expire(self._semaphore_key, timeout)
            
            logger.debug(f"Acquired semaphore for {worker_id} ({current_count + 1}/{self._max_concurrent})")
            return True
        finally:
            await self._redis.delete(self._lock_key)
    
    async def release(self, worker_id: str) -> bool:
        removed = await self._redis.srem(self._semaphore_key, worker_id)
        if removed:
            logger.debug(f"Released semaphore for {worker_id}")
        return removed > 0
    
    async def get_current_count(self) -> int:
        return await self._redis.scard(self._semaphore_key)


class RedisQueueManager:
    def __init__(self):
        self._redis: Optional[AsyncRedis] = None
        self._rate_limiter: Optional[RateLimiter] = None
        self._semaphore: Optional[SemaphoreManager] = None
        self._mock_mode = not HAS_REDIS
        self._mock_queues: Dict[str, List[Dict]] = {
            QueueType.TASK_QUEUE.value: [],
            QueueType.DELAYED_QUEUE.value: [],
            QueueType.DEAD_LETTER_QUEUE.value: [],
        }
        self._mock_processing: set = set()
        
        if self._mock_mode:
            logger.warning("Redis not available. Running in mock mode.")
    
    async def init_redis(self):
        if self._mock_mode:
            return
        
        if self._redis is not None:
            return
        
        try:
            redis_url = settings.REDIS_URL
            if settings.REDIS_PASSWORD:
                redis_url = redis_url.replace(
                    "redis://",
                    f"redis://:{settings.REDIS_PASSWORD}@"
                )
            
            self._redis = aioredis.from_url(
                redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_timeout=settings.REDIS_SOCKET_TIMEOUT,
                socket_connect_timeout=settings.REDIS_SOCKET_CONNECT_TIMEOUT,
                max_connections=settings.REDIS_POOL_SIZE
            )
            
            self._rate_limiter = RateLimiter(
                self._redis,
                per_minute=settings.RATE_LIMIT_PER_MINUTE,
                per_hour=settings.RATE_LIMIT_PER_HOUR
            )
            
            self._semaphore = SemaphoreManager(
                self._redis,
                max_concurrent=settings.CONCURRENCY_MAX_TASKS
            )
            
            logger.info("Redis connection established")
        except Exception as e:
            logger.error(f"Failed to connect to Redis: {e}")
            self._mock_mode = True
    
    async def close(self):
        if self._redis is not None:
            await self._redis.close()
            self._redis = None
            logger.info("Redis connection closed")
    
    @property
    def rate_limiter(self) -> RateLimiter:
        return self._rate_limiter
    
    @property
    def semaphore(self) -> SemaphoreManager:
        return self._semaphore
    
    async def enqueue_task(self, task: QueueTask) -> bool:
        if self._mock_mode:
            self._mock_queues[QueueType.TASK_QUEUE.value].append(task.to_dict())
            logger.info(f"[Mock] Enqueued task: {task.task_id}")
            return True
        
        await self.init_redis()
        
        task_data = json.dumps(task.to_dict())
        
        if task.scheduled_at and task.scheduled_at > time.time():
            await self._redis.zadd(
                QueueType.DELAYED_QUEUE.value,
                {task_data: task.scheduled_at}
            )
            logger.info(f"Enqueued delayed task: {task.task_id} for {task.scheduled_at}")
        else:
            score = -task.priority.value
            await self._redis.zadd(
                QueueType.TASK_QUEUE.value,
                {task_data: score}
            )
            logger.info(f"Enqueued task: {task.task_id} (priority: {task.priority.name})")
        
        return True
    
    async def dequeue_task(self, timeout: int = 5) -> Optional[QueueTask]:
        if self._mock_mode:
            queue = self._mock_queues[QueueType.TASK_QUEUE.value]
            if queue:
                task_data = queue.pop(0)
                return QueueTask.from_dict(task_data)
            return None
        
        await self.init_redis()
        
        await self._process_delayed_tasks()
        
        result = await self._redis.bzpopmin(
            QueueType.TASK_QUEUE.value,
            timeout=timeout
        )
        
        if result is None:
            return None
        
        _, task_data, _ = result
        task = QueueTask.from_dict(json.loads(task_data))
        
        await self._redis.sadd(QueueType.PROCESSING_SET.value, task.task_id)
        
        logger.info(f"Dequeued task: {task.task_id}")
        return task
    
    async def _process_delayed_tasks(self):
        now = time.time()
        
        ready_tasks = await self._redis.zrangebyscore(
            QueueType.DELAYED_QUEUE.value,
            0,
            now
        )
        
        for task_data in ready_tasks:
            task = QueueTask.from_dict(json.loads(task_data))
            
            await self._redis.zrem(QueueType.DELAYED_QUEUE.value, task_data)
            
            score = -task.priority.value
            await self._redis.zadd(
                QueueType.TASK_QUEUE.value,
                {task_data: score}
            )
            
            logger.info(f"Moved delayed task to ready queue: {task.task_id}")
    
    async def acknowledge_task(self, task: QueueTask, success: bool,
                                error_message: str = None) -> bool:
        if self._mock_mode:
            self._mock_processing.discard(task.task_id)
            return True
        
        await self.init_redis()
        
        await self._redis.srem(QueueType.PROCESSING_SET.value, task.task_id)
        
        if success:
            await self._redis.sadd(QueueType.COMPLETED_SET.value, task.task_id)
            logger.info(f"Task completed: {task.task_id}")
        else:
            if task.retries < task.max_retries:
                task.retries += 1
                delay_seconds = self._calculate_backoff(task.retries)
                task.scheduled_at = time.time() + delay_seconds
                
                await self.enqueue_task(task)
                logger.info(f"Task scheduled for retry: {task.task_id} (retry {task.retries}/{task.max_retries})")
            else:
                await self._redis.sadd(QueueType.FAILED_SET.value, task.task_id)
                
                dead_letter_data = {
                    **task.to_dict(),
                    "error_message": error_message,
                    "failed_at": time.time()
                }
                await self._redis.rpush(
                    QueueType.DEAD_LETTER_QUEUE.value,
                    json.dumps(dead_letter_data)
                )
                
                logger.error(f"Task failed and moved to DLQ: {task.task_id} - {error_message}")
        
        return True
    
    def _calculate_backoff(self, retry_count: int) -> int:
        base = settings.POLLER_RETRY_BACKOFF_BASE
        return min(
            base ** retry_count,
            settings.POLLER_MAX_INTERVAL
        )
    
    async def get_queue_stats(self) -> Dict[str, Any]:
        if self._mock_mode:
            return {
                "task_queue_size": len(self._mock_queues[QueueType.TASK_QUEUE.value]),
                "delayed_queue_size": len(self._mock_queues[QueueType.DELAYED_QUEUE.value]),
                "dead_letter_size": len(self._mock_queues[QueueType.DEAD_LETTER_QUEUE.value]),
                "processing_count": len(self._mock_processing),
            }
        
        await self.init_redis()
        
        async with self._redis.pipeline() as pipe:
            pipe.zcard(QueueType.TASK_QUEUE.value)
            pipe.zcard(QueueType.DELAYED_QUEUE.value)
            pipe.llen(QueueType.DEAD_LETTER_QUEUE.value)
            pipe.scard(QueueType.PROCESSING_SET.value)
            pipe.scard(QueueType.COMPLETED_SET.value)
            pipe.scard(QueueType.FAILED_SET.value)
            
            results = await pipe.execute()
        
        return {
            "task_queue_size": results[0],
            "delayed_queue_size": results[1],
            "dead_letter_size": results[2],
            "processing_count": results[3],
            "completed_count": results[4],
            "failed_count": results[5],
        }
    
    async def create_full_pipeline_task(self, product_id: str,
                                         priority: TaskPriority = TaskPriority.NORMAL,
                                         payload: Dict[str, Any] = None) -> QueueTask:
        task = QueueTask(
            task_id=f"task_{uuid.uuid4().hex[:12]}",
            task_type=TaskType.FULL_PIPELINE,
            product_id=product_id,
            priority=priority,
            payload=payload or {},
            max_retries=settings.TASK_RETRY_MAX_ATTEMPTS
        )
        
        await self.enqueue_task(task)
        return task


redis_queue_manager = RedisQueueManager()
