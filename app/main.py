# main.py — FastAPI Application Entry Point

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

import uvicorn
import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, Depends, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from prometheus_client import make_asgi_app
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession

# --- Core Application Code ---
from .core.config import settings
from .core.database import Base, get_session
from .core.security import verify_token, RateLimiter
from .services.round_service import RoundService
from .services.member_service import MemberService
from .services.payment_service import PaymentService
from .models.responses import *
from .middleware.metrics import MetricsMiddleware
from .middleware.security import SecurityMiddleware

# --- Configure Logging ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("/var/log/acrm/app.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# --- Global Services ---
redis_client: Optional[redis.Redis] = None
round_service: Optional[RoundService] = None
member_service: Optional[MemberService] = None
payment_service: Optional[PaymentService] = None


# --- Application Lifecycle ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown management."""
    global redis_client, round_service, member_service, payment_service

    # --- Startup ---
    logger.info("Starting ACRM Application...")

    redis_client = await redis.from_url(
        settings.redis_url,
        encoding="utf-8",
        decode_responses=True,
        max_connections=1000,
    )

    engine = create_async_engine(
        settings.database_url,
        pool_size=50,
        max_overflow=100,
        pool_timeout=30,
        pool_recycle=3600,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Initialize services
    round_service = RoundService(engine, redis_client)
    member_service = MemberService(engine, redis_client)
    payment_service = PaymentService(engine, redis_client)

    # Start background processors
    asyncio.create_task(round_service.start_round_processor())
    asyncio.create_task(payment_service.start_payment_processor())

    logger.info("ACRM Application started successfully.")
    yield

    # --- Shutdown ---
    logger.info("Shutting down ACRM Application...")
    await redis_client.close()
    await engine.dispose()
    logger.info("ACRM Application stopped.")


# --- FastAPI App Setup ---
app = FastAPI(
    title="ACRM - Algorithmic Cooperative Rotation Model",
    description="Production-grade cooperative savings platform",
    version="3.0.0",
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    lifespan=lifespan,
)

# --- Middlewares ---
app.add_middleware(SecurityMiddleware)
app.add_middleware(MetricsMiddleware)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

# --- Prometheus Metrics ---
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)

# --- Security ---
security = HTTPBearer()
rate_limiter = RateLimiter(redis_client)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    session: AsyncSession = Depends(get_session),
):
    """Verify JWT token and rate-limit requests."""
    try:
        payload = verify_token(credentials.credentials)
        member_id = payload.get("sub")
        if not member_id:
            raise HTTPException(status_code=401, detail="Invalid token")

        # Rate limiting
        if not await rate_limiter.allow_request(member_id):
            raise HTTPException(status_code=429, detail="Rate limit exceeded")

        return member_id
    except Exception as e:
        logger.error(f"Authentication error: {e}")
        raise HTTPException(status_code=401, detail="Invalid token")


# --- Health Check ---
@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "timestamp": asyncio.get_event_loop().time(),
        "version": "3.0.0",
    }


# --- API Routes ---
@app.post("/api/v1/members/register", response_model=MemberResponse)
async def register_member(
    request: MemberRegistrationRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
):
    """Register a new member with KYC verification."""
    try:
        member = await member_service.register_member(request, session)
        background_tasks.add_task(member_service.process_kyc_verification, member.member_id)
        return MemberResponse.from_orm(member)
    except Exception as e:
        logger.error(f"Member registration error: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/rounds/participate")
async def participate_in_round(
    request: ParticipationRequest,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Participate in a round."""
    try:
        result = await round_service.participate_in_round(current_user, request, session)
        return result
    except Exception as e:
        logger.error(f"Round participation error: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/rounds/{round_id}")
async def get_round_status(
    round_id: int,
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Get round status and results."""
    try:
        return await round_service.get_round_status(round_id, session)
    except Exception as e:
        logger.error(f"Get round status error: {e}")
        raise HTTPException(status_code=404, detail="Round not found")


@app.get("/api/v1/members/profile")
async def get_member_profile(
    current_user: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Get member profile with statistics."""
    try:
        return await member_service.get_member_profile(current_user, session)
    except Exception as e:
        logger.error(f"Get member profile error: {e}")
        raise HTTPException(status_code=404, detail="Member not found")


@app.post("/api/v1/payments/webhook")
async def payment_webhook(
    request: PaymentWebhookRequest,
    background_tasks: BackgroundTasks,
):
    """Handle payment gateway webhooks."""
    try:
        if not payment_service.verify_webhook_signature(request):
            raise HTTPException(status_code=400, detail="Invalid signature")

        background_tasks.add_task(payment_service.process_payment_webhook, request)
        return {"status": "accepted"}
    except Exception as e:
        logger.error(f"Payment webhook error: {e}")
        raise HTTPException(status_code=400, detail=str(e))


# --- Entrypoint ---
if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        workers=4 if not settings.debug else 1,
        log_level="info",
        access_log=True,
    )
