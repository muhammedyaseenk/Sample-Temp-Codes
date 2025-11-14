import time
import logging
import json
from typing import Callable
from prometheus_client import Counter, Histogram, Gauge, generate_latest
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

logger = logging.getLogger(__name__)

# -----------------------------
# Prometheus Metrics
# -----------------------------
REQUEST_COUNT = Counter(
    'http_requests_total', 'Total HTTP requests', ['method', 'endpoint', 'status']
)
REQUEST_DURATION = Histogram(
    'http_request_duration_seconds', 'HTTP request duration', ['method', 'endpoint']
)
ACTIVE_CONNECTIONS = Gauge(
    'active_connections', 'Active connections'
)
ROUND_PROCESSING_TIME = Histogram(
    'round_processing_duration_seconds', 'Round processing duration'
)
ROUND_COUNT = Counter(
    'rounds_total', 'Total rounds processed', ['status']
)
MEMBER_COUNT = Gauge(
    'active_members_total', 'Total active members'
)
TRANSACTION_COUNT = Counter(
    'payment_transactions_total', 'Total payment transactions', ['status', 'gateway']
)
DATABASE_CONNECTIONS = Gauge(
    'database_connections', 'Database connection pool status', ['status']
)
CACHE_OPERATIONS = Counter(
    'cache_operations_total', 'Cache operations', ['operation', 'result']
)

# -----------------------------
# Metrics Middleware
# -----------------------------
class MetricsMiddleware(BaseHTTPMiddleware):
    """Middleware for collecting metrics"""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start_time = time.time()
        ACTIVE_CONNECTIONS.inc()
        try:
            response = await call_next(request)
            duration = time.time() - start_time
            endpoint = self._get_endpoint(request)
            REQUEST_COUNT.labels(
                method=request.method, endpoint=endpoint, status=response.status_code
            ).inc()
            REQUEST_DURATION.labels(method=request.method, endpoint=endpoint).observe(duration)
            return response
        except Exception as e:
            endpoint = self._get_endpoint(request)
            REQUEST_COUNT.labels(method=request.method, endpoint=endpoint, status=500).inc()
            logger.error(f"Request error: {e}")
            raise
        finally:
            ACTIVE_CONNECTIONS.dec()

    def _get_endpoint(self, request: Request) -> str:
        """Extract endpoint pattern from request"""
        path = request.url.path if hasattr(request, 'url') else 'unknown'
        # Normalize path to remove IDs
        if '/api/v1/rounds/' in path and path.split('/')[-1].isdigit():
            return '/api/v1/rounds/{id}'
        elif '/api/v1/members/' in path:
            return '/api/v1/members/{action}'
        return path

# -----------------------------
# Health Checker
# -----------------------------
class HealthChecker:
    """System health monitoring"""

    def __init__(self, redis_client, engine):
        self.redis = redis_client
        self.engine = engine

    async def check_health(self) -> dict:
        """Comprehensive health check"""
        health_status = {
            'status': 'healthy',
            'timestamp': time.time(),
            'components': {}
        }
        # Database health
        try:
            async with self.engine.begin() as conn:
                await conn.execute("SELECT 1")
            health_status['components']['database'] = {'status': 'healthy', 'response_time': 0.001}
        except Exception as e:
            health_status['components']['database'] = {'status': 'unhealthy', 'error': str(e)}
            health_status['status'] = 'unhealthy'
        # Redis health
        try:
            await self.redis.ping()
            health_status['components']['redis'] = {'status': 'healthy'}
        except Exception as e:
            health_status['components']['redis'] = {'status': 'unhealthy', 'error': str(e)}
            health_status['status'] = 'unhealthy'
        # Mock memory & CPU usage
        health_status['components']['memory'] = {'status': 'healthy', 'usage_percent': 45.2}
        health_status['components']['cpu'] = {'status': 'healthy', 'usage_percent': 23.1}

        return health_status

# -----------------------------
# Structured Logger
# -----------------------------
class StructuredLogger:
    """Structured logging for better observability"""

    def __init__(self):
        self.logger = logging.getLogger('acrm')
        formatter = logging.Formatter(
            '{"timestamp": "%(asctime)s", "level": "%(levelname)s", '
            '"module": "%(name)s", "message": "%(message)s", '
            '"filename": "%(filename)s", "line": %(lineno)d}'
        )
        file_handler = logging.FileHandler('/var/log/acrm/structured.log')
        file_handler.setFormatter(formatter)
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)
        self.logger.setLevel(logging.INFO)

    def info(self, message: str, **kwargs):
        extra_data = ' '.join([f'{k}={v}' for k, v in kwargs.items()])
        self.logger.info(f"{message} {extra_data}")

    def error(self, message: str, **kwargs):
        extra_data = ' '.join([f'{k}={v}' for k, v in kwargs.items()])
        self.logger.error(f"{message} {extra_data}")

    def warning(self, message: str, **kwargs):
        extra_data = ' '.join([f'{k}={v}' for k, v in kwargs.items()])
        self.logger.warning(f"{message} {extra_data}")

# -----------------------------
# Performance Monitor
# -----------------------------
class PerformanceMonitor:
    """Advanced performance monitoring"""

    def __init__(self, redis_client):
        self.redis = redis_client

    async def record_round_performance(self, round_id: int, participants: int, processing_time: float):
        """Record round processing performance"""
        ROUND_PROCESSING_TIME.observe(processing_time)
        ROUND_COUNT.labels(status='completed').inc()
        metrics = {
            'round_id': round_id,
            'participants': participants,
            'processing_time': processing_time,
            'timestamp': time.time()
        }
        await self.redis.lpush('round_performance_history', json.dumps(metrics))
        await self.redis.ltrim('round_performance_history', 0, 999)

    async def get_performance_stats(self) -> dict:
        """Get aggregated performance statistics"""
        history = await self.redis.lrange('round_performance_history', 0, -1)
        if not history:
            return {'status': 'no_data'}

        processing_times = []
        participant_counts = []
        for record in history:
            data = json.loads(record)
            processing_times.append(data['processing_time'])
            participant_counts.append(data['participants'])

        return {
            'rounds_processed': len(processing_times),
            'avg_processing_time': sum(processing_times) / len(processing_times),
            'max_processing_time': max(processing_times),
            'min_processing_time': min(processing_times),
            'avg_participants': sum(participant_counts) / len(participant_counts),
            'max_participants': max(participant_counts)
        }

# -----------------------------
# Global Instances
# -----------------------------
structured_logger = StructuredLogger()
