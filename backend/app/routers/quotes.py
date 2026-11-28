from fastapi import APIRouter
from app.database.connection import db
from app.database.repositories.quotes import QuotesRepository
from app.models.schemas import QuoteResponse

router = APIRouter(prefix="/quotes", tags=["Quotes"])

@router.get("/next", response_model=QuoteResponse)
def get_next_quote():
    repo = QuotesRepository(db)
    return repo.get_next_quote()

@router.get("", response_model=list[QuoteResponse])
def get_all_quotes():
    repo = QuotesRepository(db)
    return repo.get_all()

