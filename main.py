"""FastAPI entry point; keep running it with uvicorn main:app."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from hr_api.routes import application_changes, application_reads, demo, interviews, positions, webhook
from hr_api.security import router as security_router, system_lock_middleware

app = FastAPI(
    title="HR Hiring System API",
    version="1.1.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # Для пет-проекта можно разрешить все. Для продакшена лучше указать точный URL Streamlit-приложения.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.middleware("http")(system_lock_middleware)

# Preserve the original registration order, including the public /docs view.
for router in (
    security_router,
    webhook.router,
    application_changes.router,
    interviews.router,
    demo.router,
    positions.router,
    application_reads.router,
):
    app.include_router(router)
