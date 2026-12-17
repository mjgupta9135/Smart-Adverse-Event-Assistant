from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config.settings import settings
from app.middleware.auth_middleware import FirebaseAuthMiddleware
from app.routes import assessment
from app.routes import auth as auth_routes
from app.routes import cases as cases_routes
from app.routes import safety
from app.routes.documents import router as documents_router
from app.routes.extraction import router as extraction_router
from app.routes.health import router as health_router
from app.utils.exceptions import register_exception_handlers
from app.utils.logger import get_logger, setup_logging

setup_logging()
logger = get_logger("main")

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Smart Adverse Event Platform Backend API",
    docs_url="/docs",
    redoc_url="/redoc",
)

# Register FirebaseAuthMiddleware BEFORE CORSMiddleware so CORSMiddleware
# wraps it (ensuring CORS headers are attached even on 401 responses).
app.add_middleware(FirebaseAuthMiddleware)

# CORS configuration from .env
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register global exception handlers
register_exception_handlers(app)

# Register API routes
app.include_router(health_router, prefix=settings.API_PREFIX)
app.include_router(auth_routes.router)
app.include_router(cases_routes.router)
app.include_router(documents_router, prefix=settings.API_PREFIX)
app.include_router(extraction_router, prefix="/api/v1")
app.include_router(assessment.router, prefix="/api/v1")
app.include_router(safety.router)

logger.info(
    "application_initialized",
    project=settings.PROJECT_NAME,
    version=settings.VERSION,
    environment=settings.ENVIRONMENT,
)


@app.get("/")
async def root():
    logger.info("root_endpoint_called")
    return {
        "message": "Smart Adverse Event Platform API is running",
        "docs": "/docs",
        "health": f"{settings.API_PREFIX}/health",
    }