"""Application changes endpoints."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import Application, Position
from hr_api.db import get_db
from hr_api.email_delivery import send_email
from hr_api.schemas import ApplicationCreate, EmailUpdateRequest, StatusUpdateRequest
from hr_api.security import verify_api_key

router = APIRouter()


def normalize_email(email: str) -> str:
    """Preserve the API lookup and storage normalization."""
    return email.strip().lower()


@router.post(
    "/api/applications",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)]
)

def create_application(
    application_data: ApplicationCreate,
    db: Session = Depends(get_db)
):

    try:

        # ----------------------------------
        # 1. Validate position UUID
        # ----------------------------------

        valid_position_id = str(application_data.position_id)

        # ----------------------------------
        # 2. Normalize email
        # ----------------------------------

        normalized_email = normalize_email(application_data.email)

        # ----------------------------------
        # 3. Check whether position exists
        # ----------------------------------

        position = db.query(Position).filter(
            Position.id == valid_position_id
        ).first()

        if not position:
            raise HTTPException(
                status_code=404,
                detail="Position not found."
            )

        # ----------------------------------
        # 4. Check active duplicate
        # ----------------------------------

        existing_app = db.query(Application).filter(                # проверка на соовпадение по:
            func.lower(Application.email)   == normalized_email,    # - имеющемуся email
            Application.position_id         == valid_position_id,   # - имеющейся позицией
            Application.status.in_          (["New", "Hired"])      # - только статус Новый или Принят
        ).first()

        if existing_app:

            logging.warning(
                f"Duplicate application rejected: "
                f"email={normalized_email}, "
                f"position_id={valid_position_id}"
            )

            raise HTTPException(
                status_code=409,
                detail="You have already applied for this position."
            )

        # ----------------------------------
        # 5. Create application
        # ----------------------------------

        new_app = Application(
            id          =str(uuid.uuid4()),
            position_id =valid_position_id,
            app_date    =datetime.utcnow(),
            educ        =application_data.educ,
            experience  =application_data.experience,
            full_name   =application_data.full_name,
            email       =normalized_email,
            birth_date  =application_data.birth_date,
            status      ="New"
        )

        db.add(new_app)

        db.commit()
        db.refresh(new_app)

        logging.info(
            f"Application created: {new_app.id}"
        )

        return {
            "message": "Created",
            "id": new_app.id
        }

    except HTTPException:
        raise

    except IntegrityError:
        db.rollback()

        logging.warning(
            "Database rejected duplicate application."
        )

        raise HTTPException(
            status_code=409,
            detail="You have already applied for this position."
        )

    except Exception as e:
        db.rollback()

        logging.exception(
            f"Error creating application: {e}"
        )

        raise HTTPException(
            status_code=500,
            detail="Internal server error during database operation."
        )


# ==========================================
# API: UPDATE APPLICATION STATUS
# ==========================================

@router.patch(
    "/api/applications/{app_id}/status",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_api_key)]
)
def update_application_status(
    app_id: str,
    request: StatusUpdateRequest,
    db: Session = Depends(get_db)
):
    """
    Updates application status.

    Hiring:
    - Application status becomes Hired.
    - Linked position becomes unavailable.
    - Candidate receives a hiring email.
    - Support receives a workplace notification.

    Cancellation:
    - Application status becomes Canceled.
    - Candidate receives a rejection email.

    Изменение статуса заявки - Принят/Отклонена.

    Принять:
        Статус становится   - Принят
        Позиция             - недоступна
        Кандидуту и Поддежке- по указанным адресам отправляются имэйлы

    Отказать:
        Статус становится   - Отклонена
        Кандидат получает   - по указанному адресу получает отказ

    """

    if request.status not in ["Hired", "Canceled"]:
        raise HTTPException(
            status_code=400,
            detail="Status must be 'Hired' or 'Canceled'."
        )

    try:
        # Таймаут для тестирования на несколько пользователей
        # time.sleep(5) # <-- Искусственная задержка
        # 1. Find application
        application = db.query(Application).filter(
            Application.id == app_id
        ).first()

        if not application:
            raise HTTPException(
                status_code=404,
                detail="Application not found."
            )

        # 2. Application must be New
        if application.status != "New":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Application cannot be changed because "
                    f"its current status is '{application.status}'."
                )
            )

        # 3. Find linked position
        position = db.query(Position).filter(
            Position.id == application.position_id
        ).first()

        if request.status == "Hired" and not position:
            raise HTTPException(
                status_code=404,
                detail="Linked position not found."
            )

        # 4. Update status
        application.status = request.status

        # 5. Make position unavailable after hiring
        if request.status == "Hired":
            # <-- ДОБАВИТЬ ПРОВЕРКУ ЗАНЯТОСТИ
            if not position.is_free and not request.force:
                raise HTTPException(
                    status_code=409,
                    detail="POSITION_OCCUPIED: Позиция уже занята другим кандидатом."
                )
            position.is_free = False

        db.commit()
        db.refresh(application)

        logging.info(
            f"Application {application.id} status updated "
            f"to {application.status}"
        )

        # 6. Send emails
        candidate_email_sent = False
        support_email_sent = False

        if "@" in request.email:

            if request.status == "Hired":
                candidate_email_sent = send_email(
                    request.email,
                    "Congratulations! You are hired",
                    "Congratulations, you are hired! Come work with us."
                )

            elif request.status == "Canceled":
                candidate_email_sent = send_email(
                    request.email,
                    "Application update",
                    "Sorry, your application is not a fit for us. "
                    "Have a good day."
                )

        if (
            request.status == "Hired"
            and request.support_email
            and "@" in request.support_email
        ):
            support_email_sent = send_email(
                request.support_email,
                "New employee hired",
                f"New employee {application.full_name} hired. "
                "Please prepare a workplace."
            )

        # 7. Return result
        response = {
            "message": "OK",
            "application_id": application.id,
            "status": application.status,
            "candidate_email_sent": candidate_email_sent
        }

        if request.status == "Hired":
            response["support_email_sent"] = support_email_sent

        if "@" not in request.email:
            response["warning"] = (
                "Candidate email is invalid. "
                "Application status was updated, but no candidate email was sent."
            )

        return response

    except HTTPException:
        raise

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Status update conflicts with existing application data."
        )

    except Exception as e:
        db.rollback()

        logging.exception(
            f"Error updating application status: {e}"
        )

        raise HTTPException(
            status_code=500,
            detail="Internal server error during status update."
        )


@router.patch(
    "/api/applications/{app_id}/email",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_api_key)]
)
def update_application_email(
    app_id: str,
    request: EmailUpdateRequest,
    db: Session = Depends(get_db)
):
    try:
        # Таймаут для тестирования на несколько пользователей
        # time.sleep(5) # <-- Искусственная задержка
        application = db.query(Application).filter(
            Application.id == app_id
        ).first()

        if not application:
            raise HTTPException(
                status_code=404,
                detail="Application not found."
            )

        # ПРОВЕРКА КОНФЛИКТА
        if request.expected_email is not None and application.email != request.expected_email:
            raise HTTPException(
                status_code=409,
                detail="EMAIL_CONFLICT: Email был изменён другим пользователем."
            )

        new_email = normalize_email(request.email)

        if "@" not in new_email:
            raise HTTPException(
                status_code=422,
                detail="Invalid email address."
            )

        application.email = new_email

        db.commit()
        db.refresh(application)

        return {
            "message": "Email updated successfully.",
            "application_id": application.id,
            "email": application.email
        }

    except HTTPException:
        raise

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail=(
                "This email is already used for an active "
                "application to this position."
            )
        )

    except Exception:
        db.rollback()

        logging.exception(
            "Error updating application email."
        )

        raise HTTPException(
            status_code=500,
            detail="Internal server error during email update."
        )
