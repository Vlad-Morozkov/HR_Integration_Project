"""Request and response models for the unchanged HTTP contract."""
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, field_validator

class CalcomWebhookPayload(BaseModel):
    triggerEvent: str
    payload: dict


class InterviewResponse(BaseModel):
    id:             str
    application_id: str
    calcom_uid:     str
    booking_start:  datetime
    booking_end:    datetime
    attendee_email: str
    attendee_name:  str
    attendee_tz:    str
    support_email:  str
    status:         str
    created_at:     datetime

    class Config:
        from_attributes = True


class BookedSlotResponse(BaseModel):
    start:          str
    end:            str
    booking_uid:    str
    application_id: str
    cancel_url:     str
    reschedule_url: str


class PositionResponse(BaseModel):
    id: str
    pos_name: str
    is_free: bool

    class Config:
        from_attributes = True


class ApplicationResponse(BaseModel):
    id: str
    position_id: str
    position_name: str
    app_date: datetime
    educ: str
    experience: str
    full_name: str
    email: str
    birth_date: date
    status: str

    class Config:
        from_attributes = True

class PositionCreate(BaseModel):
    pos_name: str
    is_free: bool = True

class ApplicationCreate(BaseModel):
    position_id: UUID
    educ: str
    experience: str
    full_name: str
    email: str
    birth_date: date

    @field_validator(
        "educ",
        "experience",
        "full_name",
        "email"
    )

    # Сначала объявляется список полей "@field_validator" для которых нужна проверка,
    # а сразу после пишется сама проверка, т.к. она идёт сразу после значит это прверка
    # (метод/функця) предназначена для полей выше. Проходит построчно: сначала "educ",
    # потом "experience" и т.д.

    @classmethod
    def field_must_not_be_empty(cls, value: str) -> str:
        # "-> str" подсказывает программе, что раз в "value" пришёл ": str", то и на выходе будет "str".
        # Это не ограничение, а подсказка, если в итоге будет число, то прога просто подчеркнёт красным,
        # код при этом не обязательно сломается - питон гибкий) Так же подсказка "->" нужна чтоб
        # IDE подсказывал какие методы можно использоавть для этого типа данных.
        value = value.strip()

        if not value:
            raise ValueError("Field cannot be empty.")

        return value

    # Из особенностей: обычно функции работают с уже существующими экземплярами класса,
    # а тут проверка: "можно ли вообще создать экз.?" поэтому в метод @classmethod
    # передаётся "cls", это означает, что нужно сметреть состав атрибутов
    # класса "ApplicationCreate", а не конкретного экземпляра (которог ещё и нет).

    @field_validator("email")
    @classmethod
    def email_must_be_valid(cls, value: str) -> str:
        value = value.strip()

        if "@" not in value:
            raise ValueError("Invalid email address.")

        return value


class StatusUpdateRequest(BaseModel):
    status: str
    email: str
    support_email: str = ""
    force: bool = False


class EmailUpdateRequest(BaseModel):
    email: str
    expected_email: str | None = None


class InterviewRequest(BaseModel):
    application_id: str
    email:          str
    full_name:      str
    booking_start:  str          # ISO 8601, e.g. "2026-10-30T04:00:00.000Z"
    booking_end:    str          # ISO 8601
    support_email:  str = ""
    timezone:       str = "UTC"  # TODO: populate from browser detection later
    language:       str = "en"   # TODO: populate from browser detection later
