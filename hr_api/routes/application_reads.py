"""Application reads endpoints."""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from models import Application, Position
from hr_api.db import get_db
from hr_api.schemas import ApplicationResponse
from hr_api.security import verify_api_key

router = APIRouter()


@router.get(
    "/api/applications",
    response_model=List[ApplicationResponse],
    dependencies=[Depends(verify_api_key)]
)

def get_applications(
    position: str = None,
    full_name: str = None,
    db: Session = Depends(get_db)
):
    query = db.query(
        Application,
        Position.pos_name.label("position_name")
    ).join(
        Position,
        Application.position_id == Position.id
    )

    if position:
        query = query.filter(
            Position.pos_name.ilike(f"%{position}%")
        )

    if full_name:
        query = query.filter(
            Application.full_name.ilike(f"%{full_name}%")
        )

    results = query.all()

    return [
        ApplicationResponse(
            id=application.id,
            position_id=application.position_id,
            position_name=position_name,
            app_date=application.app_date,
            educ=application.educ,
            experience=application.experience,
            full_name=application.full_name,
            email=application.email,
            birth_date=application.birth_date,
            status=application.status
        )
        for application, position_name in results
    ]
