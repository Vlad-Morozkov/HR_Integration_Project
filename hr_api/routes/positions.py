"""Positions endpoints."""
from __future__ import annotations

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models import Position
from hr_api.db import get_db
from hr_api.schemas import PositionCreate, PositionResponse
from hr_api.security import verify_api_key

router = APIRouter()


@router.get(
    "/api/positions",
    response_model=List[PositionResponse],
    dependencies=[Depends(verify_api_key)]
)
def get_positions(
    db: Session = Depends(get_db)
):
    try:
        return db.query(Position).all()

    except SQLAlchemyError:
        logging.exception(
            "Database error while retrieving positions"
        )

        raise HTTPException(
            status_code=503,
            detail="The database is temporarily unavailable. Please try again later."
        )


@router.post("/api/positions",
          status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)]
          )
def create_position(
    position_data: PositionCreate,
    db: Session = Depends(get_db)
):
    # 1. Достаем имя и убираем лишние пробелы
    pos_name = position_data.pos_name.strip()

    # 2. Проверяем на дубли ДО создания объекта
    existing = db.query(Position).filter(Position.pos_name == pos_name).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail="POSITION_EXISTS: Должность с таким названием уже существует."
        )

    # 3. Создаем
    new_position = Position(
        pos_name=pos_name,
        is_free=position_data.is_free
    )

    db.add(new_position)
    db.commit()
    db.refresh(new_position)

    return new_position
