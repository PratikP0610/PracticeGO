from fastapi import APIRouter, HTTPException, Query, status
from app.database.connection import db
from app.database.repositories.subjects import SubjectsRepository
from app.models.schemas import SubjectCreate, SubjectResponse

router = APIRouter(prefix="/subjects", tags=["Subjects"])

@router.get("", response_model=list[SubjectResponse])
def list_subjects(term_id: str | None = Query(None)):
    repo = SubjectsRepository(db)
    return repo.get_all(term_id=term_id)

@router.get("/{subject_id}", response_model=SubjectResponse)
def get_subject(subject_id: str):
    repo = SubjectsRepository(db)
    subject = repo.get_by_id(subject_id)
    if not subject:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Subject '{subject_id}' not found."
        )
    return subject

@router.post("", response_model=SubjectResponse, status_code=status.HTTP_201_CREATED)
def create_subject(subject: SubjectCreate):
    repo = SubjectsRepository(db)
    if repo.get_by_id(subject.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Subject with id '{subject.id}' already exists."
        )
    return repo.create(subject)

