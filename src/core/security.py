import re
import hmac
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from enum import Enum
from dataclasses import dataclass

from fastapi import Request, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, validator, ValidationError
from loguru import logger

from config.settings import settings


class SecurityLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer(auto_error=False)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.SECURITY_ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire, "iat": datetime.utcnow()})
    encoded_jwt = jwt.encode(to_encode, settings.SECURITY_JWT_SECRET, algorithm=settings.SECURITY_JWT_ALGORITHM)
    
    return encoded_jwt


async def get_current_user(token: Optional[HTTPAuthorizationCredentials] = Depends(security)) -> Optional[str]:
    if token is None:
        return None
    
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    try:
        payload = jwt.decode(token.credentials, settings.SECURITY_JWT_SECRET, algorithms=[settings.SECURITY_JWT_ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
        return user_id
    except JWTError:
        raise credentials_exception


class APIKeyValidator:
    def __init__(self):
        self._valid_keys = set()
        if settings.SECURITY_API_KEY:
            self._valid_keys.add(settings.SECURITY_API_KEY)
    
    def validate(self, request: Request) -> bool:
        if not self._valid_keys:
            return True
        
        api_key = request.headers.get("X-API-Key") or request.query_params.get("api_key")
        
        if not api_key:
            return False
        
        return hmac.compare_digest(api_key, settings.SECURITY_API_KEY) if settings.SECURITY_API_KEY else True
    
    async def __call__(self, request: Request):
        if not self.validate(request):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid or missing API key"
            )
        return True


api_key_validator = APIKeyValidator()


class InputValidator:
    PRODUCT_ID_PATTERN = re.compile(r'^[a-zA-Z0-9_-]{1,64}$')
    NAME_MAX_LENGTH = 255
    DESCRIPTION_MAX_LENGTH = 4096
    URL_MAX_LENGTH = 512
    
    @staticmethod
    def validate_product_id(product_id: str) -> bool:
        if not product_id or len(product_id) > 64:
            return False
        return bool(InputValidator.PRODUCT_ID_PATTERN.match(product_id))
    
    @staticmethod
    def validate_price(price: Optional[float]) -> bool:
        if price is None:
            return True
        return price >= 0
    
    @staticmethod
    def validate_rating(rating: Optional[float]) -> bool:
        if rating is None:
            return True
        return 0 <= rating <= 5
    
    @staticmethod
    def validate_url(url: str) -> bool:
        if not url:
            return True
        if len(url) > InputValidator.URL_MAX_LENGTH:
            return False
        
        url_pattern = re.compile(
            r'^https?://'
            r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|'
            r'localhost|'
            r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})'
            r'(?::\d+)?'
            r'(?:/?|[/?]\S+)$', re.IGNORECASE
        )
        
        return bool(url_pattern.match(url))
    
    @staticmethod
    def validate_name(name: str) -> bool:
        if not name or not name.strip():
            return False
        return len(name) <= InputValidator.NAME_MAX_LENGTH
    
    @staticmethod
    def validate_description(description: str) -> bool:
        if description is None:
            return True
        return len(description) <= InputValidator.DESCRIPTION_MAX_LENGTH
    
    @staticmethod
    def sanitize_input(input_str: str) -> str:
        if not input_str:
            return ""
        
        dangerous_patterns = [
            r'<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>',
            r'javascript:',
            r'on\w+\s*=',
            r'eval\s*\(',
            r'expr\s*\(',
        ]
        
        result = input_str
        for pattern in dangerous_patterns:
            result = re.sub(pattern, '', result, flags=re.IGNORECASE)
        
        return result


@dataclass
class ValidationResult:
    valid: bool
    errors: List[str]
    warnings: List[str]
    
    def __bool__(self) -> bool:
        return self.valid


class ProductRequestValidator:
    @staticmethod
    def validate(product_data: Dict[str, Any]) -> ValidationResult:
        errors = []
        warnings = []
        
        if not product_data.get("product_id"):
            errors.append("product_id is required")
        elif not InputValidator.validate_product_id(product_data["product_id"]):
            errors.append("product_id must be 1-64 characters (alphanumeric, underscore, hyphen)")
        
        if not product_data.get("name"):
            errors.append("name is required")
        elif not InputValidator.validate_name(product_data["name"]):
            errors.append(f"name must be 1-{InputValidator.NAME_MAX_LENGTH} characters")
        
        if "price" in product_data and not InputValidator.validate_price(product_data.get("price")):
            errors.append("price must be a non-negative number")
        
        if "original_price" in product_data and not InputValidator.validate_price(product_data.get("original_price")):
            errors.append("original_price must be a non-negative number")
        
        if "rating" in product_data and not InputValidator.validate_rating(product_data.get("rating")):
            errors.append("rating must be between 0 and 5")
        
        image_urls = product_data.get("image_urls", [])
        for i, url in enumerate(image_urls):
            if not InputValidator.validate_url(url):
                warnings.append(f"image_urls[{i}] may be an invalid URL")
        
        product_data["name"] = InputValidator.sanitize_input(product_data.get("name", ""))
        product_data["description"] = InputValidator.sanitize_input(product_data.get("description", ""))
        
        return ValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings
        )


class RateLimiterMiddleware:
    def __init__(self, redis_client=None):
        self._redis = redis_client
        self._in_memory_limits: Dict[str, Dict] = {}
    
    async def check_rate_limit(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
        if not settings.RATE_LIMIT_ENABLED:
            return True, 0, limit
        
        current_time = int(datetime.utcnow().timestamp())
        window_start = current_time - window_seconds
        
        if self._redis:
            try:
                pipe = self._redis.pipeline()
                pipe.zremrangebyscore(key, 0, window_start)
                pipe.zadd(key, {f"{current_time}:{secrets.token_hex(8)}": current_time})
                pipe.zcard(key)
                pipe.expire(key, window_seconds + 10)
                results = await pipe.execute()
                
                current_count = results[2]
                remaining = max(0, limit - current_count)
                
                return current_count <= limit, current_count, remaining
            except Exception as e:
                logger.warning(f"Redis rate limiter failed: {e}, falling back to in-memory")
        
        return self._in_memory_check(key, limit, window_seconds)
    
    def _in_memory_check(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int, int]:
        current_time = int(datetime.utcnow().timestamp())
        
        if key not in self._in_memory_limits:
            self._in_memory_limits[key] = {
                "requests": [],
                "window_start": current_time
            }
        
        data = self._in_memory_limits[key]
        
        if current_time - data["window_start"] > window_seconds:
            data["requests"] = []
            data["window_start"] = current_time
        
        data["requests"].append(current_time)
        
        current_count = len(data["requests"])
        remaining = max(0, limit - current_count)
        
        return current_count <= limit, current_count, remaining


input_validator = InputValidator()
product_request_validator = ProductRequestValidator()
