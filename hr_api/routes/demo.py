"""Demo endpoints."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

import requests
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from models import Application, Interview, Position
from hr_api import security
from hr_api.calcom import cancel_calcom_booking
from hr_api.config import CALCOM_API_KEY, CALCOM_EVENT_TYPE
from hr_api.db import get_db
from hr_api.demo_data import APPLICATION_DEMO_COLLECTION
from hr_api.security import verify_api_key

router = APIRouter()


@router.post(
    "/api/initialize-demo",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_api_key)]
)
def initialize_demo_data(
    db: Session = Depends(get_db)
):
    try:
        # Do not overwrite existing data
        if db.query(Position).first():
            return {
                "message": "Database already contains positions. No changes made."
            }

        demo_positions = [
            "Senior Backend Developer",
            "Frontend Engineer",
            "HR Manager"
        ]

        positions_by_name = {}

        # Create demo positions
        for position_name in demo_positions:
            position = Position(
                id=str(uuid.uuid4()),
                pos_name=position_name,
                is_free=True
            )
            db.add(position)
            positions_by_name[position_name] = position

        db.flush()

        # Create demo applications using the existing collection
        applications_created = 0

        for language in APPLICATION_DEMO_COLLECTION:
            for app_data in APPLICATION_DEMO_COLLECTION[language]:
                app_data = app_data.copy()
                app_data.pop("lang", None)

                position_name = app_data.pop("position_id")
                position = positions_by_name.get(position_name)

                if not position:
                    raise ValueError(
                        f"Unknown demo position: {position_name}"
                    )

                db.add(
                    Application(
                        id=str(uuid.uuid4()),
                        app_date=datetime.utcnow(),
                        position_id=position.id,
                        **app_data
                    )
                )

                applications_created += 1

        # Match the existing demo setup
        positions_by_name["Frontend Engineer"].is_free = False

        db.commit()

        logging.info("Demo data initialized.")

        return {
            "message": "Demo data created successfully.",
            "positions_created": len(demo_positions),
            "applications_created": applications_created
        }

    except Exception:
        db.rollback()
        logging.exception("Error initializing demo data.")

        raise HTTPException(
            status_code=500,
            detail="Unable to initialize demo data."
        )

# ==========================================
# API: RESET DEMO DATA
# ==========================================

def generate_demo_interviews(db: Session, applications: list, tz_offset: float = 0.0):
    logging.info(f"DEBUG: Генерация демо. Получен tz_offset = {tz_offset}")

    if not CALCOM_API_KEY or not CALCOM_EVENT_TYPE:
        logging.warning("Cal.com not configured, skipping demo interviews.")
        return 0

    # Безопасный выбор кандидата (чтобы не выйти за пределы списка, если кандидатов мало)
    def get_app(idx):
        return applications[idx % len(applications)]

    # ЖЕСТКИЙ ГРАФИК: (день от сегодня, час, минута, длительность, индекс_кандидата)
    demo_schedule = [
        # --- Кандидат 1 (Индекс 0): 3 встречи, всего 2.5 часа ---
        (0, 10, 0, 30, 0),   # День 1: 10:00 - 10:30
        (2, 14, 0, 60, 0),   # День 3: 14:00 - 15:00
        (4, 11, 0, 60, 0),   # День 5: 11:00 - 12:00

        # --- Кандидат 2 (Индекс 1): 2 встречи, всего 2 часа (0.5 + 1.5) ---
        (0, 10, 30, 30, 1),  # День 1: 10:30 - 11:00 (Встык к Кандидату 1!)
        (6, 14, 30, 90, 1),  # День 7: 14:30 - 16:00 (1.5 часа)

        # --- Остальные кандидаты: по 1 встрече (максимум 1 час) ---
        (2, 9, 0, 60, 2),    # Кандидат 3, День 3: 09:00 - 10:00 (1 час)
        (4, 15, 0, 30, 3),   # Кандидат 4, День 5: 15:00 - 15:30 (30 мин)
        (6, 9, 0, 60, 4),    # Кандидат 5, День 7: 09:00 - 10:00 (1 час)
        (8, 12, 0, 30, 5),   # Кандидат 6, День 9: 12:00 - 12:30 (30 мин)
    ]

    bookings_created = 0

    def send_booking(attendee, start_dt, end_dt):
        safe_email = attendee.email.replace("example.com", "gmail.com")
        calcom_body = {
            "start": start_dt.strftime("%Y-%m-%dT%H:%M:00.000Z"),
            "eventTypeId": CALCOM_EVENT_TYPE,
            "attendee": {
                "name": attendee.full_name,
                "email": safe_email,
                "timeZone": "UTC",
                "language": "en",
            },
        }
        try:
            r = requests.post(
                "https://api.cal.com/v2/bookings",
                json=calcom_body,
                headers={
                    "Authorization": f"Bearer {CALCOM_API_KEY}",
                    "Content-Type": "application/json",
                    "cal-api-version": "2024-08-13",
                },
                timeout=5
            )
            if r.status_code in (200, 201):
                data = r.json().get("data", {})
                db.add(Interview(
                    application_id=attendee.id,
                    calcom_uid=data.get("uid"),
                    booking_start=start_dt,
                    booking_end=end_dt,
                    attendee_email=safe_email,
                    attendee_name=attendee.full_name,
                    attendee_tz="UTC",
                    status="confirmed"
                ))
                return True
            else:
                logging.error(f"Demo rejected: {r.text}")
                return False
        except Exception as e:
            logging.error(f"Demo booking failed: {e}")
            return False

    base_date = datetime.utcnow().date()
    if datetime.utcnow().hour >= 15:
        base_date += timedelta(days=1)

    # Проходим по нашему жесткому графику
    for day_offset, local_hour, local_minute, duration, app_index in demo_schedule:
        # Пропускаем выходные
        target_date = base_date + timedelta(days=day_offset)
        while target_date.weekday() >= 5:
            target_date += timedelta(days=1)

        # Переводим локальное время в UTC
        utc_hour = local_hour - int(tz_offset)
        start_dt = datetime.combine(target_date, datetime.min.time()) + timedelta(hours=utc_hour, minutes=local_minute)

        # --- ИСПРАВЛЕНИЕ ОШИБКИ 400 (Attempting to book a meeting in the past) ---
        # Если расчетное время (в UTC) уже прошло, мы сдвигаем этот слот на следующий день
        while start_dt < datetime.utcnow():
            target_date += timedelta(days=1)
            while target_date.weekday() >= 5:  # Снова пропускаем выходные
                target_date += timedelta(days=1)
            start_dt = datetime.combine(target_date, datetime.min.time()) + timedelta(hours=utc_hour, minutes=local_minute)
        # ------------------------------------------------------------------------

        end_dt = start_dt + timedelta(minutes=duration)

        # Получаем нужного кандидата по индексу
        attendee = get_app(app_index)

        current_chunk_start = start_dt
        is_success = True

        # Нарезаем длинные встречи на куски по 30 минут для Cal.com
        while current_chunk_start < end_dt:
            next_chunk_end = current_chunk_start + timedelta(minutes=30)
            if next_chunk_end > end_dt:
                next_chunk_end = end_dt

            if not send_booking(attendee, current_chunk_start, next_chunk_end):
                is_success = False
                break

            current_chunk_start = next_chunk_end

        if is_success:
            bookings_created += 1

    db.commit()
    return bookings_created

@router.post(
    "/api/reset-demo",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_api_key)]
)
def reset_demo_data(
    db: Session = Depends(get_db),
    tz_offset: float = 0.0
):
    # <--- ДОБАВИТЬ: проверка, не идет ли уже сброс другим пользователем
    if security.SYSTEM_LOCKED:
        raise HTTPException(
            status_code=503,
            detail="Сброс данных уже выполняется. Пожалуйста, подождите."
        )

    # <--- ДОБАВИТЬ: ВКЛЮЧАЕМ МОНОПОЛЬНЫЙ РЕЖИМ
    security.SYSTEM_LOCKED = True


    """
    0.
    Clears all interviews.
    Очищает бронирование собеседований.
    1.
    Clears all applications.
    Удаляет все отклики.
    2.
    Ensures 3 demo positions exist.
    Создаёт 3 demo должности.
    3.
    Resets position availability.
    Сбрасывает статусы занятости должностей.
    4.
    Seeds 3 demo applications.
    Загружает 3 demo отклика
    5.
    Ensures 6 demo booking slots.
    Создаёт 6 demo бронирований.
    """

    try:

        # Таймаут для тестирования на несколько пользователей
        # time.sleep(15)


        # 0a. Cancel all confirmed bookings...
        confirmed_interviews = db.query(Interview).filter(
            Interview.status == "confirmed"
        ).all()

        cancelled_ok = 0
        cancelled_fail = 0

        for interview in confirmed_interviews:
            if cancel_calcom_booking(interview.calcom_uid):
                cancelled_ok += 1
            else:
                cancelled_fail += 1

        if cancelled_fail:
            logging.warning(
                f"Reset demo: {cancelled_fail} Cal.com bookings "
                f"could not be cancelled (they may still exist)."
            )

        # 0b. Delete interviews locally
        db.query(Interview).delete(synchronize_session=False)

        # 1. Delete existing applications
        db.query(Application).delete(synchronize_session=False)

        # 2. Delete all existing positions
        db.query(Position).delete(synchronize_session=False)

        # ----------------------------------
        # 3. Create 3 demo positions
        # ----------------------------------

        demo_positions = [
            "Senior Backend Developer",
            "Frontend Engineer",
            "HR Manager"
        ]

        for position_name in demo_positions:

            new_position = Position(
                id=str(uuid.uuid4()),
                pos_name=position_name,
                is_free=True
            )

            db.add(new_position)

        db.flush()

        # Retrieve the three demo positions
        positions = []

        for position_name in demo_positions:

            position = db.query(Position).filter(
                Position.pos_name == position_name
            ).first()

            positions.append(position)

        # ----------------------------------
        # 5. Insert demo applications
        # ----------------------------------

        for language in APPLICATION_DEMO_COLLECTION:

            for app_data in APPLICATION_DEMO_COLLECTION[language]:

                app_data = app_data.copy()

                # Remove demo-only metadata
                app_data.pop("lang", None)

                # position_id in demo data contains the position name.
                position_name = app_data.pop("position_id")

                # Find the real database position by name
                position = db.query(Position).filter(
                    Position.pos_name == position_name
                ).first()

                if not position:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Position not found: {position_name}"
                    )

                # Use the real UUID from the database
                new_app = Application(
                    id=str(uuid.uuid4()),
                    app_date=datetime.utcnow(),
                    position_id=position.id,
                    **app_data
                )

                db.add(new_app)

        # ----------------------------------
        # 6. Update hired position
        # ----------------------------------

        positions[1].is_free = False

        db.commit()

        # ----------------------------------
        # 7. Создаем демо-брони на 2 недели
        # ----------------------------------
        new_apps = db.query(Application).filter(Application.status == "New").all()

        created_interviews = 0
        if new_apps:
            # ПЕРЕДАЕМ tz_offset В ФУНКЦИЮ
            created_interviews = generate_demo_interviews(db, new_apps, tz_offset)
            logging.info(f"Created {created_interviews} demo interviews.")

        logging.info("Demo data successfully reset.")

        return {
            "message": "Success",
            "positions_created": len(demo_positions),
            "applications_created": sum(
                len(applications)
                for applications in APPLICATION_DEMO_COLLECTION.values()
            ),
            "interviews_created": created_interviews  # <-- Добавили в ответ
        }

    except Exception as e:
        db.rollback()

        logging.exception(
            f"Error resetting demo data: {e}"
        )

        raise HTTPException(
            status_code=500,
            detail="Internal server error during demo reset."
        )

    # <--- ДОБАВИТЬ: ВЫКЛЮЧАЕМ МОНОПОЛЬНЫЙ РЕЖИМ (сработает в любом случае)
    finally:
        security.SYSTEM_LOCKED = False

@router.get(
        "/api/demo-application",
        dependencies=[Depends(verify_api_key)]
        )
def get_demo_application(lang: str = "en"):

    if lang not in APPLICATION_DEMO_COLLECTION:
        raise HTTPException(
            status_code=400,
            detail="Language must be 'en' or 'ru'."
        )

    return APPLICATION_DEMO_COLLECTION[lang][0]
