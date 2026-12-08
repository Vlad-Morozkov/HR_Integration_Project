"""Authentication and the existing process-local demo reset guard."""
from fastapi import APIRouter, Depends, HTTPException, Request, Security, status
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from .config import INTERNAL_API_KEY

router = APIRouter()
SYSTEM_LOCKED = False

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

# Функция-проверка
def verify_api_key(api_key: str = Security(api_key_header)):
    if not INTERNAL_API_KEY or api_key != INTERNAL_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API Key"
        )
    return api_key


async def system_lock_middleware(request: Request, call_next):

    # Если система заблокирована и это запрос на изменение данных (POST, PATCH, DELETE)
    if SYSTEM_LOCKED and request.method in ["POST", "PUT", "PATCH", "DELETE"]:
        # Разрешаем только сам эндпоинт сброса, чтобы он не блокировал сам себя
        if request.url.path != "/api/reset-demo":
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "Система обновляется. Другой пользователь выполняет загрузку демо-данных. Пожалуйста, подождите 1 минуту."
                }
            )

    response = await call_next(request)
    return response

# Запрос "Есть ли блокировка?"
@router.get(
        "/api/system-status",
        dependencies=[Depends(verify_api_key)]
        )

def get_system_status():
    """Возвращает статус системы: заблокирована или нет.
    Returns status: blocked or not"""
    return {"locked": SYSTEM_LOCKED}
