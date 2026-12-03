from datetime import datetime, timezone
from fastapi import APIRouter

from app.config.settings import settings
from app.schemas.health import HealthResponse
from app.utils.logger import get_logger

router = APIRouter(tags=["Health"])
logger = get_logger("health_route")


@router.get("/health", response_model=HealthResponse)
async def health_check():
    logger.info("health_check_called", environment=settings.ENVIRONMENT)
    return HealthResponse(
        status="healthy",
        application=settings.PROJECT_NAME,
        version=settings.VERSION,
        environment=settings.ENVIRONMENT,
        timestamp=datetime.now(timezone.utc),
    )