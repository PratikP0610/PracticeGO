from fastapi import APIRouter, HTTPException, status
from app.database.connection import db
from app.database.repositories.terms import TermsRepository
from app.models.schemas import TermCreate, TermResponse

router = APIRouter(prefix="/terms", tags=["Academic Terms"])

@router.get("", response_model=list[TermResponse])
def list_terms():
    repo = TermsRepository(db)
    return repo.get_all()

@router.get("/active", response_model=TermResponse | None)
def get_active_term():
    repo = TermsRepository(db)
    return repo.get_active()

@router.post("", response_model=TermResponse, status_code=status.HTTP_201_CREATED)
def create_term(term: TermCreate):
    repo = TermsRepository(db)
    if repo.get_by_id(term.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Academic term with id '{term.id}' already exists."
        )
    return repo.create(term)

