from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse
from app.database.connection import db
from app.database.services.backup import BackupService
from app.models.schemas import BackupResponse, RestoreRequest, RestoreResponse

router = APIRouter(prefix="/backups", tags=["Backups"])

@router.get("", response_model=list[BackupResponse])
def list_backups():
    service = BackupService(db)
    return service.list_backups()

@router.post("", response_model=BackupResponse, status_code=status.HTTP_201_CREATED)
def create_backup():
    service = BackupService(db)
    try:
        return service.create_backup(backup_type="manual")
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create database backup: {e}"
        )

@router.post("/restore", response_model=RestoreResponse)
def restore_backup(request: RestoreRequest):
    service = BackupService(db)
    try:
        return service.restore_backup(request.backup_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Restoration failed: {e}")

@router.get("/export")
def export_archive():
    service = BackupService(db)
    try:
        archive_path = service.export_archive()
        return FileResponse(
            path=str(archive_path),
            filename=archive_path.name,
            media_type="application/zip"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to export term archive: {e}"
        )

