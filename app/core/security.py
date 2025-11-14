import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
import secrets
# 5. Security & Authentication
import bcrypt
import jwt
from cryptography.fernet import Fernet
from passlib.context import CryptContext
import redis.asyncio as redis
from .config import settings

logger = logging.getLogger(__name__)

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Encryption for sensitive data
encryption_key = Fernet.generate_key()
# In production, load from secure key management
cipher_suite = Fernet(encryption_key)


class SecurityManager:
    """Centralized security management"""

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.failed_attempts_threshold = 5
        self.lockout_duration = 3600  # 1 hour

    def hash_password(self, password: str) -> str:
        """Hash password using bcrypt"""
        return pwd_context.hash(password)

    def verify_password(self, plain_password: str, hashed_password: str) -> bool:
        """Verify password against hash"""
        return pwd_context.verify(plain_password, hashed_password)

    def hash_aadhaar(self, aadhaar: str) -> str:
        """Hash Aadhaar number for storage"""
        # Add salt for additional security
        salt = settings.secret_key.encode()
        return hashlib.sha256(salt + aadhaar.encode()).hexdigest()

    def encrypt_sensitive_data(self, data: str) -> str:
        """Encrypt sensitive data"""
        return cipher_suite.encrypt(data.encode()).decode()

    def decrypt_sensitive_data(self, encrypted_data: str) -> str:
        """Decrypt sensitive data"""
        return cipher_suite.decrypt(encrypted_data.encode()).decode()

    def create_access_token(self, data: Dict[str, Any]) -> str:
        """Create JWT access token"""
        to_encode = data.copy()
        expire = datetime.utcnow() + timedelta(minutes=settings.access_token_expire_minut)
        to_encode.update({"exp": expire})
        encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)
        return encoded_jwt

    def verify_token(self, token: str) -> Dict[str, Any]:
        """Verify and decode JWT token"""
        try:
            payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
            return payload
        except jwt.PyJWTError as e:
            logger.error(f"Token verification failed: {e}")
            raise ValueError("Invalid token")

    async def check_rate_limit(self, identifier: str, action: str) -> bool:
        """Check if action is rate limited"""
        key = f"rate_limit:{identifier}:{action}"
        current_count = await self.redis.get(key)
        if current_count is None:
            # First request
            await self.redis.setex(key, settings.rate_limit_window, 1)
            return True
        if int(current_count) >= settings.rate_limit_requests:
            return False
        # Increment counter
        await self.redis.incr(key)
        return True

    async def check_failed_login_attempts(self, identifier: str) -> bool:
        """Check if account is locked due to failed attempts"""
        key = f"failed_attempts:{identifier}"
        attempts = await self.redis.get(key)
        if attempts and int(attempts) >= self.failed_attempts_threshold:
            # Account locked
            return False
        return True

    async def record_failed_login(self, identifier: str):
        """Record failed login attempt"""
        key = f"failed_attempts:{identifier}"
        current_attempts = await self.redis.get(key)
        if current_attempts:
            new_attempts = int(current_attempts) + 1
        else:
            new_attempts = 1
        await self.redis.setex(key, self.lockout_duration, new_attempts)
        if new_attempts >= self.failed_attempts_threshold:
            logger.warning(f"Account locked due to failed attempts: {identifier}")

    async def clear_failed_login_attempts(self, identifier: str):
        """Clear failed login attempts after successful login"""
        key = f"failed_attempts:{identifier}"
        await self.redis.delete(key)

    def generate_secure_id(self, prefix: str = "") -> str:
        """Generate cryptographically secure ID"""
        random_part = secrets.token_hex(16)
        timestamp = str(int(time.time()))
        return f"{prefix}{timestamp}_{random_part}"

    def verify_webhook_signature(self, payload: str, signature: str, secret: str) -> b:
        """Verify webhook signature"""
        expected_signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected_signature)

    def generate_audit_hash(round_obj) -> str:
        """Generate audit hash for round"""
        data = f"{round_obj.round_number}{round_obj.winner_id}{round_obj.total_pool}{datetime}"
        return hashlib.sha256(data.encode()).hexdigest()


def verify_token(token: str) -> Dict[str, Any]:
    """Standalone token verification"""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        return payload
    except jwt.PyJWTError as e:
        logger.error(f"Token verification failed: {e}")
        raise ValueError("Invalid token")


class RateLimiter:
    """Advanced rate limiting"""

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client

    async def allow_request(self, identifier: str, action: str = "api") -> bool:
        """Check if request is allowed under rate limit"""
        key = f"rate_limit:{identifier}:{action}"
        # Get current window data
        current_window = int(time.time()) // settings.rate_limit_window
        window_key = f"{key}:{current_window}"
        # Get current count
        current_count = await self.redis.get(window_key)
        if current_count is None:
            # First request in window
            await self.redis.setex(window_key, settings.rate_limit_window, 1)
            return True
        if int(current_count) >= settings.rate_limit_requests:
            return False
        # Increment counter
        await self.redis.incr(window_key)
        return True

    async def get_remaining_requests(self, identifier: str, action: str = "api") -> int:
        """Get remaining requests in current window"""
        key = f"rate_limit:{identifier}:{action}"
        current_window = int(time.time()) // settings.rate_limit_window
        window_key = f"{key}:{current_window}"
        current_count = await self.redis.get(window_key)
        if current_count is None:
            return settings.rate_limit_requests
        return max(0, settings.rate_limit_requests - int(current_count))
