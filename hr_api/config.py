"""Environment and .env settings for the FastAPI process."""
import logging
import os

from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)

INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY")
CALCOM_WEBHOOK_SECRET = os.getenv("CALCOM_WEBHOOK_SECRET")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./hr_project.db"
)


CALCOM_API_KEY    = os.getenv("CALCOM_API_KEY")
CALCOM_EVENT_TYPE = os.getenv("CALCOM_EVENT_TYPE")

if CALCOM_EVENT_TYPE:
    try:
        CALCOM_EVENT_TYPE = int(CALCOM_EVENT_TYPE)
    except ValueError:
        logging.warning(
            "CALCOM_EVENT_TYPE must be an integer (e.g. 123456). "
            "Calendar integration will be disabled."
        )
        CALCOM_EVENT_TYPE = None
