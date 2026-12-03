"""The gate scanner. Needs the `gate` role (an admin may also scan)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import ScanIn, ScanOut
from app.security import StaffUser, require_gate
from app.services import tickets as tickets_service

router = APIRouter(prefix="/api/gate", tags=["gate"], dependencies=[Depends(require_gate)])


@router.post("/scan", response_model=ScanOut)
def scan(
    data: ScanIn,
    db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_gate),
) -> ScanOut:
    """Check one scanned QR code. The first scan wins; every scan is logged."""
    return tickets_service.scan_ticket(db, data.qr_text, by=staff.username)
