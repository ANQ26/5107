import asyncio
import uuid
from typing import Optional, List, Dict, Any, Callable
from datetime import datetime
from loguru import logger
from abc import ABC, abstractmethod

from src.models.product import ProductInfo
from config.settings import settings


class ProductEvent:
    def __init__(self, product: ProductInfo, event_type: str = "new", 
                 platform: str = "unknown", metadata: Dict = None):
        self.event_id = f"evt_{uuid.uuid4().hex[:12]}"
        self.product = product
        self.event_type = event_type
        self.platform = platform
        self.timestamp = datetime.now()
        self.metadata = metadata or {}
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "product_id": self.product.product_id,
            "product_name": self.product.name,
            "event_type": self.event_type,
            "platform": self.platform,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata
        }


class BasePlatformListener(ABC):
    def __init__(self, platform_name: str):
        self.platform_name = platform_name
        self._callbacks: List[Callable] = []
        self._running = False
    
    def register_callback(self, callback: Callable[[ProductEvent], None]):
        self._callbacks.append(callback)
        logger.info(f"Registered callback for {self.platform_name}")
    
    def _notify_callbacks(self, event: ProductEvent):
        for callback in self._callbacks:
            try:
                callback(event)
            except Exception as e:
                logger.error(f"Callback error in {self.platform_name}: {str(e)}")
    
    @abstractmethod
    async def start(self):
        pass
    
    @abstractmethod
    async def stop(self):
        pass
    
    @abstractmethod
    async def fetch_new_products(self) -> List[ProductInfo]:
        pass


class TaobaoListener(BasePlatformListener):
    def __init__(self):
        super().__init__("taobao")
        self._poll_interval = 60
        self._last_check = datetime.now()
        self._known_product_ids: set = set()
    
    async def start(self):
        self._running = True
        logger.info("Taobao listener started")
        asyncio.create_task(self._poll_loop())
    
    async def stop(self):
        self._running = False
        logger.info("Taobao listener stopped")
    
    async def _poll_loop(self):
        while self._running:
            try:
                products = await self.fetch_new_products()
                for product in products:
                    if product.product_id not in self._known_product_ids:
                        self._known_product_ids.add(product.product_id)
                        event = ProductEvent(
                            product=product,
                            event_type="new",
                            platform="taobao"
                        )
                        self._notify_callbacks(event)
            except Exception as e:
                logger.error(f"Taobao poll error: {str(e)}")
            
            await asyncio.sleep(self._poll_interval)
    
    async def fetch_new_products(self) -> List[ProductInfo]:
        logger.debug("Fetching new products from Taobao (mock)")
        return []


class JDListener(BasePlatformListener):
    def __init__(self):
        super().__init__("jd")
        self._webhook_port = 8081
    
    async def start(self):
        self._running = True
        logger.info("JD listener started (webhook mode)")
    
    async def stop(self):
        self._running = False
        logger.info("JD listener stopped")
    
    async def fetch_new_products(self) -> List[ProductInfo]:
        return []
    
    def handle_webhook(self, payload: Dict[str, Any]) -> Optional[ProductEvent]:
        try:
            product = ProductInfo(
                product_id=str(payload.get("sku_id", uuid.uuid4())),
                name=payload.get("product_name", "未知商品"),
                description=payload.get("description", ""),
                price=float(payload.get("price", 0)),
                category=payload.get("category"),
                brand=payload.get("brand"),
                image_urls=payload.get("images", []),
                platform="jd"
            )
            
            event = ProductEvent(
                product=product,
                event_type="new",
                platform="jd",
                metadata=payload
            )
            self._notify_callbacks(event)
            return event
        except Exception as e:
            logger.error(f"JD webhook parse error: {str(e)}")
            return None


class DouyinListener(BasePlatformListener):
    def __init__(self):
        super().__init__("douyin")
        self._poll_interval = 30
    
    async def start(self):
        self._running = True
        logger.info("Douyin listener started")
        asyncio.create_task(self._poll_loop())
    
    async def stop(self):
        self._running = False
        logger.info("Douyin listener stopped")
    
    async def _poll_loop(self):
        while self._running:
            await asyncio.sleep(self._poll_interval)
    
    async def fetch_new_products(self) -> List[ProductInfo]:
        return []


class ProductListenerManager:
    def __init__(self):
        self._listeners: Dict[str, BasePlatformListener] = {}
        self._global_callbacks: List[Callable] = []
        self._initialized = False
    
    def _init_listeners(self):
        if self._initialized:
            return
        
        platform_configs = settings.ECOMMERCE_PLATFORMS
        
        for platform_name, config in platform_configs.items():
            if not config.get("enabled", False):
                logger.info(f"Platform {platform_name} is disabled, skipping")
                continue
            
            listener = self._create_listener(platform_name)
            if listener:
                self._listeners[platform_name] = listener
        
        self._initialized = True
    
    def _create_listener(self, platform_name: str) -> Optional[BasePlatformListener]:
        listeners = {
            "taobao": TaobaoListener,
            "jd": JDListener,
            "douyin": DouyinListener,
            "pinduoduo": TaobaoListener
        }
        
        listener_class = listeners.get(platform_name)
        if listener_class:
            return listener_class()
        return None
    
    def register_global_callback(self, callback: Callable[[ProductEvent], None]):
        self._global_callbacks.append(callback)
        logger.info("Registered global callback")
        
        for listener in self._listeners.values():
            listener.register_callback(callback)
    
    async def start_all(self):
        self._init_listeners()
        
        for name, listener in self._listeners.items():
            for callback in self._global_callbacks:
                listener.register_callback(callback)
            
            await listener.start()
        
        logger.info(f"Started {len(self._listeners)} platform listeners")
    
    async def stop_all(self):
        for listener in self._listeners.values():
            await listener.stop()
        logger.info("All platform listeners stopped")
    
    async def simulate_new_product(self, product: ProductInfo, platform: str = "test") -> ProductEvent:
        event = ProductEvent(
            product=product,
            event_type="new",
            platform=platform
        )
        
        for callback in self._global_callbacks:
            try:
                callback(event)
            except Exception as e:
                logger.error(f"Callback error during simulation: {str(e)}")
        
        logger.info(f"Simulated new product event: {product.product_id}")
        return event
    
    def get_listener(self, platform: str) -> Optional[BasePlatformListener]:
        return self._listeners.get(platform)
    
    def list_platforms(self) -> List[str]:
        return list(self._listeners.keys())


product_listener_manager = ProductListenerManager()
