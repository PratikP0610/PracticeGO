import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database.connection import db
from app.database.migrations.runner import MigrationRunner
from app.services.auth import auth_service

from app.routers import (
    health,
    terms,
    subjects,
    topics,
    questions,
    attempts,
    study_sessions,
    analytics,
    backups,
    quotes,
    settings as settings_router,
    materials,
    practice,
    maths,
    planner,
    revision
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("practicego")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Enforce strict user-only permissions for any new files/directories created by process
    os.umask(0o077)
    logger.info("Initializing PracticeGO Backend v%s (umask 0077)...", settings.version)
    settings.ensure_directories()
    
    # Initialize ephemeral application session token
    auth_service.initialize()

    # Run database migrations up to authorized limit
    runner = MigrationRunner(db)
    applied = runner.run_migrations(target_version=settings.max_authorized_migration)
    if applied:
        logger.info("Applied database migrations: %s", applied)
    else:
        logger.info("Database schema is up to date (max authorized v%d).", settings.max_authorized_migration)

    # Reconcile materials directory on startup (clean orphaned/stale files)
    from app.services.material import material_service
    reconcile_stats = material_service.reconcile_materials_directory(db)
    logger.info("Materials directory reconciled: %s", reconcile_stats)
        
    yield
    
    logger.info("Shutting down PracticeGO Backend...")
    auth_service.cleanup()
    db.close()

app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS setup for desktop React app
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Loopback Security Middleware: Validates that requests possess the verified ephemeral session token
@app.middleware("http")
async def verify_loopback_client(request: Request, call_next):
    # Public endpoints: health probe, docs, OpenAPI schema
    public_paths = {"/api/v1/health", "/", "/docs", "/openapi.json", "/redoc"}
    if request.url.path in public_paths or request.method == "OPTIONS":
        return await call_next(request)

    origin = request.headers.get("Origin")

    # Reject requests with unauthorized Origin immediately
    if origin and origin not in settings.cors_origins:
        logger.warning("Rejected unauthorized Origin: '%s' (allowed: %s)", origin, settings.cors_origins)
        return JSONResponse(
            status_code=403,
            content={
                "detail": "Access forbidden: Origin is not permitted."
            }
        )

    # Extract Bearer token from Authorization header (case-insensitive scheme, tolerates variable whitespace)
    auth_header = request.headers.get("Authorization")
    token = None
    if auth_header:
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip()

    # Validate against in-memory session token using constant-time comparison
    if not auth_service.validate_token(token):
        logger.warning("Rejected request to %s: missing or invalid session token", request.url.path)
        return JSONResponse(
            status_code=401,
            content={
                "detail": "Unauthorized: Invalid or missing application session token."
            }
        )

    return await call_next(request)

# Mount all routers under /api/v1
api_prefix = "/api/v1"
app.include_router(health.router, prefix=api_prefix)
app.include_router(terms.router, prefix=api_prefix)
app.include_router(subjects.router, prefix=api_prefix)
app.include_router(topics.router, prefix=api_prefix)
app.include_router(questions.router, prefix=api_prefix)
app.include_router(attempts.router, prefix=api_prefix)
app.include_router(study_sessions.router, prefix=api_prefix)
app.include_router(analytics.router, prefix=api_prefix)
app.include_router(backups.router, prefix=api_prefix)
app.include_router(quotes.router, prefix=api_prefix)
app.include_router(settings_router.router, prefix=api_prefix)
app.include_router(materials.router, prefix=api_prefix)
app.include_router(practice.router, prefix=api_prefix)
app.include_router(maths.router, prefix=api_prefix)
app.include_router(planner.router, prefix=api_prefix)
app.include_router(revision.router, prefix=api_prefix)

@app.get("/")
def root():
    return {
        "app": settings.app_name,
        "version": settings.version,
        "api_docs": "/docs",
        "health_check": f"{api_prefix}/health"
    }

