import asyncio
import uuid
import hmac
import hashlib
import time
from typing import Optional, List, Dict, Any, Callable
from datetime import datetime
from abc import ABC, abstractmethod
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from src.models.product import ProductInfo
from src.core.database import EventType
from src.services.data_service import (
    poller_checkpoint_service,
    event_log_service,
    product_data_service
)
from src.core.redis_manager import redis_queue_manager, TaskPriority
from config.settings import settings


class CircuitBreakerState:
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 5, recovery_timeout: int = 60):
        self._state = CircuitBreakerState.CLOSED
        self._failure_count = 0
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._last_failure_time = None
        self._half_open_attempts = 0
        self._max_half_open_attempts = 3
    
    def can_execute(self) -> bool:
        if self._state == CircuitBreakerState.CLOSED:
            return True
        
        if self._state == CircuitBreakerState.OPEN:
            if self._last_failure_time and \
               (time.time() - self._last_failure_time) > self._recovery_timeout:
                self._state = CircuitBreakerState.HALF_OPEN
                self._half_open_attempts = 0
                logger.info("Circuit breaker transitioning to HALF_OPEN state")
                return True
            return False
        
        if self._state == CircuitBreakerState.HALF_OPEN:
            return self._half_open_attempts < self._max_half_open_attempts
        
        return False
    
    def record_success(self):
        self._failure_count = 0
        self._half_open_attempts = 0
        
        if self._state == CircuitBreakerState.HALF_OPEN:
            self._state = CircuitBreakerState.CLOSED
            logger.info("Circuit breaker closed after successful recovery")
    
    def record_failure(self):
        self._failure_count += 1
        self._last_failure_time = time.time()
        
        if self._state == CircuitBreakerState.HALF_OPEN:
            self._half_open_attempts += 1
            if self._half_open_attempts >= self._max_half_open_attempts:
                self._state = CircuitBreakerState.OPEN
                logger.warning("Circuit breaker opened after half-open failures")
        elif self._failure_count >= self._failure_threshold:
            self._state = CircuitBreakerState.OPEN
            logger.warning(
                f"Circuit breaker opened after {self._failure_count} failures"
            )
    
    @property
    def state(self) -> str:
        return self._state
    
    def get_status(self) -> Dict[str, Any]:
        return {
            "state": self._state,
            "failure_count": self._failure_count,
            "failure_threshold": self._failure_threshold,
            "recovery_timeout": self._recovery_timeout,
            "last_failure_time": self._last_failure_time
        }


class EnhancedBaseListener(ABC):
    def __init__(self, platform_name: str):
        self.platform_name = platform_name
        self._running = False
        self._poll_task = None
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=settings.CIRCUIT_BREAKER_FAILURE_THRESHOLD,
            recovery_timeout=settings.CIRCUIT_BREAKER_RECOVERY_TIMEOUT
        )
        self._current_interval = settings.POLLER_BASE_INTERVAL
        self._consecutive_failures = 0
        self._last_checkpoint_time = 0
    
    @abstractmethod
    async def _fetch_products_internal(self, last_product_id: Optional[str] = None) -> List[ProductInfo]:
        pass
    
    def _should_verify_signature(self) -> bool:
        return False
    
    def _verify_signature(self, payload: Dict[str, Any], signature: str) -> bool:
        if not settings.JD_WEBHOOK_SECRET:
            return True
        
        expected_signature = hmac.new(
            settings.JD_WEBHOOK_SECRET.encode(),
            str(payload).encode(),
            hashlib.sha256
        ).hexdigest()
        
        return hmac.compare_digest(signature, expected_signature)
    
    async def _process_products(self, products: List[ProductInfo]) -> int:
        if not products:
            return 0
        
        processed_count = 0
        last_product_id = None
        
        for product in products:
            try:
                db_product = await product_data_service.create_or_update(product)
                
                await redis_queue_manager.create_full_pipeline_task(
                    product_id=product.product_id,
                    priority=TaskPriority.NORMAL,
                    payload={"platform": self.platform_name}
                )
                
                await event_log_service.log_event(
                    event_type=EventType.PRODUCT_CREATED,
                    message=f"New product from {self.platform_name}: {product.name}",
                    product_id=product.product_id,
                    level="INFO"
                )
                
                last_product_id = product.product_id
                processed_count += 1
                
            except Exception as e:
                logger.error(f"Error processing product {product.product_id}: {e}")
                await event_log_service.log_event(
                    event_type=EventType.SYSTEM_ALERT,
                    message=f"Failed to process product: {e}",
                    product_id=product.product_id,
                    level="ERROR"
                )
        
        if last_product_id:
            await poller_checkpoint_service.record_success(
                platform=self.platform_name,
                last_product_id=last_product_id
            )
        
        return processed_count
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((ConnectionError, TimeoutError, asyncio.TimeoutError))
    )
    async def _safe_fetch(self) -> List[ProductInfo]:
        if not self._circuit_breaker.can_execute():
            logger.warning(
                f"Circuit breaker is {self._circuit_breaker.state} for {self.platform_name}, skipping poll"
            )
            return []
        
        checkpoint = await poller_checkpoint_service.get_or_create(self.platform_name)
        
        try:
            products = await self._fetch_products_internal(
                last_product_id=checkpoint.last_product_id
            )
            self._circuit_breaker.record_success()
            return products
        except Exception as e:
            self._circuit_breaker.record_failure()
            logger.error(f"Poll failed for {self.platform_name}: {e}")
            raise
    
    def _calculate_dynamic_interval(self, products_count: int, has_errors: bool = False) -> int:
        if not settings.POLLER_ENABLE_DYNAMIC_INTERVAL:
            return settings.POLLER_BASE_INTERVAL
        
        if has_errors:
            new_interval = min(
                settings.POLLER_MAX_INTERVAL,
                self._current_interval * settings.POLLER_RETRY_BACKOFF_BASE
            )
            return new_interval
        
        if products_count > 0:
            new_interval = max(
                settings.POLLER_MIN_INTERVAL,
                self._current_interval // 2
            )
        else:
            new_interval = min(
                settings.POLLER_MAX_INTERVAL,
                self._current_interval + 10
            )
        
        return new_interval
    
    async def _poll_loop(self):
        logger.info(f"Starting poll loop for {self.platform_name}")
        
        while self._running:
            start_time = time.time()
            products_count = 0
            has_errors = False
            
            try:
                products = await self._safe_fetch()
                products_count = await self._process_products(products)
                
                if products_count > 0:
                    logger.info(
                        f"Polled {products_count} new products from {self.platform_name}"
                    )
                
                self._consecutive_failures = 0
                
            except Exception as e:
                has_errors = True
                self._consecutive_failures += 1
                
                await poller_checkpoint_service.record_failure(
                    platform=self.platform_name,
                    error_message=str(e)
                )
                
                await event_log_service.log_event(
                    event_type=EventType.POLLER_ERROR,
                    message=f"Poller error for {self.platform_name}: {e}",
                    details={
                        "consecutive_failures": self._consecutive_failures,
                        "circuit_breaker_state": self._circuit_breaker.state
                    },
                    level="ERROR"
                )
                
                logger.error(
                    f"Poll loop error for {self.platform_name} "
                    f"(attempt {self._consecutive_failures}): {e}"
                )
            
            self._current_interval = self._calculate_dynamic_interval(
                products_count, has_errors
            )
            
            elapsed = time.time() - start_time
            sleep_time = max(0, self._current_interval - elapsed)
            
            logger.debug(
                f"Poll cycle completed for {self.platform_name}: "
                f"found {products_count} products, next poll in {sleep_time:.1f}s"
            )
            
            for _ in range(int(sleep_time)):
                if not self._running:
                    break
                await asyncio.sleep(1)
    
    async def start(self):
        if self._running:
            return
        
        self._running = True
        self._poll_task = asyncio.create_task(self._poll_loop())
        logger.info(f"Enhanced listener started for {self.platform_name}")
    
    async def stop(self):
        self._running = False
        
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        
        logger.info(f"Enhanced listener stopped for {self.platform_name}")
    
    def get_status(self) -> Dict[str, Any]:
        return {
            "platform": self.platform_name,
            "running": self._running,
            "current_interval": self._current_interval,
            "consecutive_failures": self._consecutive_failures,
            "circuit_breaker": self._circuit_breaker.get_status()
        }


class EnhancedTaobaoListener(EnhancedBaseListener):
    def __init__(self):
        super().__init__("taobao")
    
    async def _fetch_products_internal(self, last_product_id: Optional[str] = None) -> List[ProductInfo]:
        logger.debug(f"Fetching products from Taobao (last_id: {last_product_id})")
        return []


class EnhancedDouyinListener(EnhancedBaseListener):
    def __init__(self):
        super().__init__("douyin")
    
    async def _fetch_products_internal(self, last_product_id: Optional[str] = None) -> List[ProductInfo]:
        logger.debug(f"Fetching products from Douyin (last_id: {last_product_id})")
        return []


class EnhancedJDListener:
    def __init__(self):
        self.platform_name = "jd"
        self._running = False
        self._app = None
        self._server = None
        self._circuit_breaker = CircuitBreaker()
    
    async def _handle_webhook(self, payload: Dict[str, Any], signature: Optional[str] = None):
        logger.info(f"Received JD webhook: {payload.get('type', 'unknown')}")
        
        if signature and not self._verify_signature(payload, signature):
            logger.warning("Invalid webhook signature")
            return {"status": "rejected", "reason": "invalid_signature"}
        
        try:
            product = ProductInfo(
                product_id=str(payload.get("sku_id", uuid.uuid4())),
                name=payload.get("product_name", "未知商品"),
                description=payload.get("description", ""),
                price=float(payload.get("price", 0)) if payload.get("price") else None,
                category=payload.get("category"),
                brand=payload.get("brand"),
                image_urls=payload.get("images", []),
                platform="jd"
            )
            
            db_product = await product_data_service.create_or_update(product)
            
            await redis_queue_manager.create_full_pipeline_task(
                product_id=product.product_id,
                priority=TaskPriority.HIGH,
                payload={"platform": "jd", "webhook": True}
            )
            
            await event_log_service.log_event(
                event_type=EventType.PRODUCT_CREATED,
                message=f"New product from JD webhook: {product.name}",
                product_id=product.product_id,
                level="INFO"
            )
            
            self._circuit_breaker.record_success()
            
            return {
                "status": "accepted",
                "product_id": product.product_id,
                "message": "Product queued for video generation"
            }
            
        except Exception as e:
            self._circuit_breaker.record_failure()
            logger.error(f"Error processing JD webhook: {e}")
            await event_log_service.log_event(
                event_type=EventType.SYSTEM_ALERT,
                message=f"Failed to process JD webhook: {e}",
                level="ERROR"
            )
            return {"status": "error", "message": str(e)}
    
    def _verify_signature(self, payload: Dict[str, Any], signature: str) -> bool:
        if not settings.JD_WEBHOOK_SECRET:
            return True
        
        message = f"{payload.get('timestamp', '')}{payload.get('nonce', '')}"
        expected_signature = hmac.new(
            settings.JD_WEBHOOK_SECRET.encode(),
            message.encode(),
            hashlib.sha256
        ).hexdigest()
        
        return hmac.compare_digest(signature, expected_signature)
    
    async def start(self):
        if self._running:
            return
        
        from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
        from fastapi.middleware.cors import CORSMiddleware
        import uvicorn
        
        self._app = FastAPI(title=f"JD Webhook Service - {settings.PROJECT_NAME}")
        
        self._app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        
        @self._app.post("/webhook/jd")
        async def jd_webhook(request: Request, background_tasks: BackgroundTasks):
            try:
                payload = await request.json()
                signature = request.headers.get("X-JD-Signature") or request.headers.get("signature")
                
                result = await self._handle_webhook(payload, signature)
                
                if result["status"] == "rejected":
                    raise HTTPException(status_code=403, detail=result["reason"])
                
                return result
                
            except Exception as e:
                logger.error(f"Webhook endpoint error: {e}")
                raise HTTPException(status_code=500, detail=str(e))
        
        @self._app.get("/health")
        async def health_check():
            return {
                "status": "healthy",
                "platform": "jd",
                "circuit_breaker": self._circuit_breaker.get_status()
            }
        
        self._running = True
        
        config = uvicorn.Config(
            self._app,
            host="0.0.0.0",
            port=settings.JD_WEBHOOK_PORT,
            log_level="info"
        )
        server = uvicorn.Server(config)
        
        import threading
        
        def run_server():
            asyncio.run(server.serve())
        
        self._server_thread = threading.Thread(target=run_server, daemon=True)
        self._server_thread.start()
        
        logger.info(f"JD Webhook service started on port {settings.JD_WEBHOOK_PORT}")
    
    async def stop(self):
        self._running = False
        logger.info("JD Webhook service stopped")
    
    def get_status(self) -> Dict[str, Any]:
        return {
            "platform": "jd",
            "running": self._running,
            "port": settings.JD_WEBHOOK_PORT,
            "circuit_breaker": self._circuit_breaker.get_status()
        }


class EnhancedListenerManager:
    def __init__(self):
        self._listeners: Dict[str, EnhancedBaseListener] = {}
        self._jd_listener: Optional[EnhancedJDListener] = None
        self._initialized = False
    
    def _init_listeners(self):
        if self._initialized:
            return
        
        if settings.TAOBAO_ENABLED:
            self._listeners["taobao"] = EnhancedTaobaoListener()
        
        if settings.DOUYIN_ENABLED:
            self._listeners["douyin"] = EnhancedDouyinListener()
        
        if settings.JD_ENABLED:
            self._jd_listener = EnhancedJDListener()
        
        self._initialized = True
        logger.info(f"Initialized {len(self._listeners)} poll listeners, JD webhook: {self._jd_listener is not None}")
    
    async def start_all(self):
        self._init_listeners()
        
        for name, listener in self._listeners.items():
            await listener.start()
        
        if self._jd_listener:
            await self._jd_listener.start()
        
        logger.info("All enhanced listeners started")
    
    async def stop_all(self):
        for listener in self._listeners.values():
            await listener.stop()
        
        if self._jd_listener:
            await self._jd_listener.stop()
        
        logger.info("All enhanced listeners stopped")
    
    def get_listener_status(self, platform: str) -> Optional[Dict[str, Any]]:
        if platform == "jd" and self._jd_listener:
            return self._jd_listener.get_status()
        
        listener = self._listeners.get(platform)
        if listener:
            return listener.get_status()
        
        return None
    
    def get_all_status(self) -> Dict[str, Any]:
        status = {
            "poll_listeners": {},
            "webhook_listeners": {}
        }
        
        for name, listener in self._listeners.items():
            status["poll_listeners"][name] = listener.get_status()
        
        if self._jd_listener:
            status["webhook_listeners"]["jd"] = self._jd_listener.get_status()
        
        return status


enhanced_listener_manager = EnhancedListenerManager()
