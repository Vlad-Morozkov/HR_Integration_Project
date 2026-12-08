"""Cal.com signature, timestamp and cancellation helpers."""
from datetime import datetime, timezone
import hashlib
import hmac
import logging

import requests
from sqlalchemy.orm import Session

from models import Interview
from .config import CALCOM_API_KEY, CALCOM_WEBHOOK_SECRET

def verify_calcom_signature(raw_body: bytes, signature_header: str | None) -> bool:
    if not signature_header or not CALCOM_WEBHOOK_SECRET:
        return False
    expected = hmac.new(
        CALCOM_WEBHOOK_SECRET.encode(),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(signature_header, expected)

# ----------------------------------
# Timezone naive-UTC datetime return for SQLite и Postgres
# ----------------------------------

def parse_calcom_datetime(value: str) -> datetime:
    """
    Безопасный парсинг ISO-8601 для Python 3.8.
    Отрезает миллисекунды (например, .000Z), которые старый Python не понимает.
    """
    if "." in value:
        parts = value.split(".")
        if "Z" in parts[1]:
            value = parts[0] + "Z"
        elif "+" in parts[1]:
            value = parts[0] + "+" + parts[1].split("+")[1]
        elif "-" in parts[1] and parts[1].find("-") > 0:
            value = parts[0] + parts[1][parts[1].find("-"):]
        else:
            value = parts[0]

    value = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def cancel_calcom_booking(booking_uid: str) -> bool:

    # now If Cal.com returns "404 Not Found"
    # (meaning it's already cancelled),
    # it returns a special flag.
    # And i can delete already cancelled at calcom
    # slot, that shows at my prj like active

    if not CALCOM_API_KEY:
        logging.warning("CALCOM_API_KEY missing, cannot cancel booking.")
        return False

    url = f"https://api.cal.com/v2/bookings/{booking_uid}/cancel"
    headers = {
        "Authorization":   f"Bearer {CALCOM_API_KEY}",
        "Content-Type":    "application/json",
        "cal-api-version": "2024-08-13",
    }
    body = {
        "cancellationReason": "Demo reset",
    }

    try:
        r = requests.post(url, json=body, headers=headers, timeout=10)

        # 1. Success (200 or 204)
        if r.status_code in (200, 204):
            logging.info(f"Cal.com booking {booking_uid} cancelled.")
            return True

        # 2. Robust check for "already cancelled" or "not found"
        response_text = r.text.lower()

        # If Cal.com says 404/410, it's gone.
        # If it says 400, but the text contains BOTH "cancel" and "already",
        # it means "cancelled already", "already cancelled", "canceled already", etc.
        is_already_gone = (
            r.status_code in (404, 410)
            or ("cancel" in response_text and "already" in response_text)
            or ("cancel" in response_text and "not found" in response_text)
        )

        if is_already_gone:
            logging.info(f"Cal.com booking {booking_uid} is already cancelled or missing.")
            return True

        # 3. Real error (e.g., Cal.com is down, or bad API key)
        logging.warning(
            f"Cal.com cancel failed for {booking_uid}: "
            f"{r.status_code} {r.text[:200]}"
        )
        return False

    except requests.RequestException as e:
        logging.exception(f"Cal.com cancel request error: {e}")
        return False


def prune_old_interviews(db: Session, keep_last: int = 20):
    """
    Оставляет в БД только `keep_last` самых свежих записей.
    Перед удалением старых броней отменяет их в Cal.com.
    """
    try:
        # Получаем все брони, сортируя от новых к старым (по дате создания)
        interviews = db.query(Interview).order_by(Interview.created_at.desc()).all()

        if len(interviews) > keep_last:
            to_delete = interviews[keep_last:] # Берем всё, что идет после 10-й записи

            for old_int in to_delete:
                # Если бронь еще активна, отменяем её в Cal.com
                if old_int.status == "confirmed":
                    cancel_calcom_booking(old_int.calcom_uid)

                # Удаляем из локальной БД
                db.delete(old_int)

            db.commit()
            logging.info(f"Pruned {len(to_delete)} old interviews. Kept last {keep_last}.")

    except Exception:
        db.rollback()
        logging.exception("Error pruning old interviews.")
