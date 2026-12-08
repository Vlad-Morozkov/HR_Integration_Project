"""Webhook endpoints."""
from __future__ import annotations

import json
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from models import Interview
from hr_api.calcom import verify_calcom_signature
from hr_api.db import get_db
from hr_api.schemas import CalcomWebhookPayload

router = APIRouter()


@router.post(
        "/api/webhooks/calcom"
        )

async def calcom_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Принимает события от Cal.com.
    Проверяет подпись X-Cal-Signature-256.
    """
    raw_body = await request.body()
    signature = request.headers.get("X-Cal-Signature-256")

    if not verify_calcom_signature(raw_body, signature):
        raise HTTPException(status_code=401, detail="Invalid signature")

    try:
        event = CalcomWebhookPayload(**json.loads(raw_body))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payload")

    trigger = event.triggerEvent
    data = event.payload

    if trigger == "BOOKING_CANCELLED":
        booking_uid = data.get("uid")
        if not booking_uid:
            raise HTTPException(status_code=400, detail="Missing booking uid")

        interview = db.query(Interview).filter(
            Interview.calcom_uid == booking_uid,
            Interview.status == "confirmed",
        ).first()

        if interview:
            interview.status = "cancelled"
            interview.cancelled_at = datetime.utcnow()
            db.commit()
            logging.info(f"Interview {interview.id} cancelled via webhook (cal.com uid={booking_uid})")
        else:
            logging.warning(f"Webhook cancellation for unknown/ already-cancelled uid={booking_uid}")

    elif trigger == "BOOKING_RESCHEDULED":
        new_uid = data.get("uid")
        old_uid = data.get("rescheduleUid") # <-- Cal.com's secret weapon for reschedules

        if not new_uid:
            raise HTTPException(status_code=400, detail="Missing booking uid for reschedule")

        new_start_str = data.get("startTime") or data.get("start")
        new_end_str = data.get("endTime") or data.get("end")

        if new_start_str and new_end_str:
            # Find the OLD booking in the database using rescheduleUid
            search_uid = old_uid if old_uid else new_uid

            interview = db.query(Interview).filter(
                Interview.calcom_uid == search_uid,
                Interview.status == "confirmed",
            ).first()

            if interview:
                try:
                    new_start_dt = datetime.fromisoformat(new_start_str.replace("Z", "+00:00")).replace(tzinfo=None)
                    new_end_dt = datetime.fromisoformat(new_end_str.replace("Z", "+00:00")).replace(tzinfo=None)

                    # Update times
                    interview.booking_start = new_start_dt
                    interview.booking_end = new_end_dt

                    # CRITICAL: Save the new UID so future cancellations/reschedules work!
                    interview.calcom_uid = new_uid

                    db.commit()
                    logging.info(f"Interview {interview.id} rescheduled! New UID: {new_uid}")
                except Exception as e:
                    logging.error(f"Failed to parse rescheduled time: {e}")
                    db.rollback()
            else:
                logging.warning(f"Webhook reschedule for unknown uid={search_uid}")

    return {"status": "ok"}
