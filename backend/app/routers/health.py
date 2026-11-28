from fastapi import APIRouter
from app.config import settings
from app.database.connection import db
from app.database.repositories.terms import TermsRepository
from app.models.schemas import HealthResponse

router = APIRouter(prefix="/health", tags=["Health"])

@router.get("", response_model=HealthResponse)
def get_health() -> HealthResponse:
    is_ok, msgs = db.check_integrity()
    active_term = TermsRepository(db).get_active()
    active_term_name = active_term["name"] if active_term else None

    return HealthResponse(
        status="healthy" if is_ok else "degraded",
        app_name=settings.app_name,
        version=settings.version,
        database_connected=True,
        database_integrity="ok" if is_ok else "; ".join(msgs),
        active_term=active_term_name,
        free_tier_enforced=True
    )

