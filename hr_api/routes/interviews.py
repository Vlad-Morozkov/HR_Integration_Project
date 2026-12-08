"""Interviews endpoints."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import List

import requests
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from models import Application, Interview
from hr_api.calcom import cancel_calcom_booking, parse_calcom_datetime, prune_old_interviews
from hr_api.config import CALCOM_API_KEY, CALCOM_EVENT_TYPE
from hr_api.db import get_db
from hr_api.schemas import BookedSlotResponse, InterviewRequest, InterviewResponse
from hr_api.security import verify_api_key

router = APIRouter()


@router.post(
    "/api/interviews",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)]
)
def create_interview(
    request: InterviewRequest,
    db: Session = Depends(get_db)
):
    """
    Creates an interview booking on Cal.com.

    Принимает подготовленные данные из фронтенда,
    создаёт бронь в Cal.com, возвращает uid брони.
    """

    # 1. Server configuration
    if not CALCOM_API_KEY or not CALCOM_EVENT_TYPE:
        raise HTTPException(
            status_code=503,
            detail="Calendar integration is not configured on the server."
        )

    # 2. Validate the application exists
    application = db.query(Application).filter(
        Application.id == request.application_id
    ).first()

    if not application:
        raise HTTPException(
            status_code=404,
            detail="Application not found."
        )

    # 3. Вычисляем длительность
    try:
        start_dt = parse_calcom_datetime(request.booking_start)
        end_dt = parse_calcom_datetime(request.booking_end)
    except Exception as e:
        logging.error(f"Error parsing dates: {e}")
        raise HTTPException(status_code=400, detail="Invalid date format")

    # Нарезаем на куски по 30 минут
    chunks = []
    current = start_dt
    while current < end_dt:
        next_chunk = current + timedelta(minutes=30)
        if next_chunk > end_dt:
            next_chunk = end_dt
        chunks.append((current, next_chunk))
        current = next_chunk

    # 4. Отправляем каждый кусок в Cal.com
    created_uids = []
    calcom_headers = {
        "Authorization":   f"Bearer {CALCOM_API_KEY}",
        "Content-Type":    "application/json",
        "cal-api-version": "2024-08-13",
    }

    for chunk_start, chunk_end in chunks:
        # Округляем до минут, чтобы Cal.com не ругался
        start_str = chunk_start.strftime("%Y-%m-%dT%H:%M:00.000Z")

        calcom_body = {
            "start": start_str,
            "eventTypeId": CALCOM_EVENT_TYPE,
            "attendee": {
                "name":     request.full_name or application.full_name,
                "email":    request.email     or application.email,
                "timeZone": request.timezone,
                "language": request.language,
            },
            "metadata": {
                "application_id": str(application.id),
                "support_email":  request.support_email or "",
            },
        }

        try:
            response = requests.post(
                "https://api.cal.com/v2/bookings",
                json=calcom_body,
                headers=calcom_headers,
                timeout=15,
            )
        except requests.RequestException as e:
            # Если сеть упала, отменяем то, что уже успели создать
            for uid in created_uids:
                cancel_calcom_booking(uid)
            raise HTTPException(status_code=502, detail=f"Calendar service unavailable: {e}")

        if response.status_code not in (200, 201):
            # Если Cal.com отклонил один кусок — отменяем предыдущие (откат)
            for uid in created_uids:
                cancel_calcom_booking(uid)

            detail = response.json().get("message", response.text[:200])
            raise HTTPException(
                status_code=response.status_code,
                detail=f"Cal.com rejected: {detail}"
            )

        # 5. Сохраняем успешный кусок в БД
        data = response.json().get("data", {})
        booking_uid = data.get("uid")
        created_uids.append(booking_uid)

        interview = Interview(
            application_id = application.id,
            calcom_uid     = booking_uid,
            booking_start  = chunk_start,
            booking_end    = chunk_end,
            attendee_email = request.email     or application.email,
            attendee_name  = request.full_name or application.full_name,
            attendee_tz    = request.timezone,
            support_email  = request.support_email or "",
            status         = "confirmed",
        )
        db.add(interview)

    db.commit()

    # 6. Очищаем старые, если превысили лимит
    prune_old_interviews(db, keep_last=20)

    logging.info(f"Booked {len(chunks)} chunks for application {application.id}")

    return {
        "message":        "Interview booked.",
        "application_id": application.id,
        "booking_uid":    created_uids[0] if created_uids else "",
        "booking_start":  request.booking_start,
        "booking_end":    request.booking_end,
    }

@router.get(
    "/api/interviews/booked-slots",
    response_model=List[BookedSlotResponse],
    dependencies=[Depends(verify_api_key)]
)
def get_booked_slots(
    db: Session = Depends(get_db)
):
    """
    Возвращает все подтверждённые брони в форме, которую ждёт FullCalendar.
    """
    try:
        interviews = (
            db.query(Interview)
              .filter(Interview.status == "confirmed")
              .order_by(Interview.booking_start)
              .all()
        )
    except SQLAlchemyError:
        logging.exception("Error fetching booked slots.")
        raise HTTPException(
            status_code=503,
            detail="Database is temporarily unavailable."
        )

    return [
        {
            "start":          i.booking_start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "end":            i.booking_end.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "booking_uid":    i.calcom_uid,
            "application_id": i.application_id,
            # --- ADDED LINKS BELOW ---
            "cancel_url":     f"https://app.cal.com/booking/{i.calcom_uid}?cancel=true",
            "reschedule_url": f"https://app.cal.com/booking/{i.calcom_uid}?reschedule=true"
        }
        for i in interviews
    ]


@router.post(
    "/api/interviews/{booking_uid}/cancel",
    dependencies=[Depends(verify_api_key)]
        )
def cancel_interview(
    booking_uid: str,
    db: Session = Depends(get_db)
):
    # 1. Find the booking in our database
    interview = db.query(Interview).filter(
        Interview.calcom_uid == booking_uid
    ).first()

    if not interview:
        raise HTTPException(
            status_code=404,
            detail="Booking not found."
        )

    # 2. Check that the booking is still active
    if interview.status != "confirmed":
        raise HTTPException(
            status_code=409,
            detail="Booking is not active."
        )

    # 3. Cancel the booking in Cal.com
    success = cancel_calcom_booking(booking_uid)

    if not success:
        raise HTTPException(
            status_code=502,
            detail="Could not cancel booking in Cal.com."
        )

    # 4. Update our local database
    try:
        interview.status = "cancelled"
        interview.cancelled_at = datetime.utcnow()
        db.commit()

    except SQLAlchemyError:
        db.rollback()
        logging.exception("Error updating cancelled interview.")
        raise HTTPException(
            status_code=500,
            detail="Booking was cancelled in Cal.com, but database update failed."
        )

    return {
        "message": "Booking cancelled successfully.",
        "booking_uid": booking_uid,
        "status": "cancelled"
    }


# для отладки полный список

@router.get(
    "/api/interviews",
    response_model=List[InterviewResponse],
    dependencies=[Depends(verify_api_key)]
)
def get_interviews(
    status_filter: str = "confirmed",
    db: Session = Depends(get_db)
):
    query = db.query(Interview)
    if status_filter:
        query = query.filter(Interview.status == status_filter)
    return query.order_by(Interview.booking_start).all()
