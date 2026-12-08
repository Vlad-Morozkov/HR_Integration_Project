import streamlit as st

# 1. САМАЯ ПЕРВАЯ КОМАНДА STREAMLIT (обязательно до всех остальных st.*)
st.set_page_config(
    page_title="HR Hiring System",
    layout="wide"
)

import os
import requests
from datetime import date
from dotenv import load_dotenv
from ui_about import show_about_page

import streamlit.components.v1 as components
from timezone_component import detect_timezone

# 2. Загружаем .env локально
load_dotenv()

from api_client import ApiClient
from hr_ui.candidate import render_candidate
from hr_ui.recruiter import render_recruiter
from translations import TEXTS


# Prod API_URL = https://hr-integration-project-swart.vercel.app
# Local API_URL = http://127.0.0.1:8000

# 3. Умная инициализация URL и Ключа (Облако -> .env -> Дефолт)
try:
    API_URL = st.secrets["API_URL"]
    API_KEY = st.secrets["INTERNAL_API_KEY"]
except (KeyError, FileNotFoundError):
    API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
    API_KEY = os.getenv("INTERNAL_API_KEY", "")

HEADERS = {"X-API-Key": API_KEY}
api = ApiClient(API_URL)

# 4. Кэшируемые загрузки
@st.cache_data(ttl=15, show_spinner=False)
def load_all_applications(api_url: str) -> list:
    response = requests.get(f"{api_url}/api/applications", headers=HEADERS, timeout=10)
    response.raise_for_status()
    return response.json()

@st.cache_data(ttl=30, show_spinner=False)
def load_positions(api_url: str) -> list:
    response = requests.get(f"{api_url}/api/positions", headers=HEADERS, timeout=10)
    response.raise_for_status()
    return response.json()

@st.cache_data(ttl=15, show_spinner=False)
def load_booked_slots(api_url: str) -> list:
    response = requests.get(f"{api_url}/api/interviews/booked-slots", headers=HEADERS, timeout=10)
    response.raise_for_status()
    return response.json()

# 5. Определение часового пояса
timezone_data = detect_timezone()
if timezone_data:
    st.session_state["user_tz_name"] = timezone_data["timezone"]
    st.session_state["user_tz_offset"] = timezone_data["offset"] / 60.0
else:
    st.session_state.setdefault("user_tz_name", "UTC")
    st.session_state.setdefault("user_tz_offset", 0.0)

# =========================================================
# AUTOMATIC TIMEZONE DETECTION
# =========================================================

timezone_data = components.html(
    """
    <script>
        const timezone =
            Intl.DateTimeFormat().resolvedOptions().timeZone;

        const offset =
            new Date().getTimezoneOffset();

        const data = {
            timezone: timezone,
            offset: -offset
        };

        window.parent.postMessage({
            isStreamlitMessage: true,
            type: "streamlit:setComponentValue",
            value: JSON.stringify(data)
        }, "*");
    </script>
    """,
    height=0
)

# =========================================================
# AUTOMATIC LANGUAGE DETECTION
# =========================================================

accept_lang = st.context.headers.get(
    "Accept-Language", "en"
)

browser_lang = "en"

for item in accept_lang.split(","):

    code = item.split(";")[0].strip()
    code = code.split("-")[0].lower()

    if code in ("en", "ru"):
        browser_lang = code
        break

default_index = 1 if browser_lang == "ru" else 0
# =========================================================
# LANGUAGE
# =========================================================

LANGUAGES = ["English", "Русский"]

# Устанавливаем язык по умолчанию на основе браузера
default_index = 1 if browser_lang == "ru" else 0

# Если пользователь еще не трогал селектор, ставим дефолт
if "language_selector" not in st.session_state:
    st.session_state["language_selector"] = LANGUAGES[default_index]

max_language_length = max(
    len(language_name)
    for language_name in LANGUAGES
)

selector_width = max_language_length + 5

st.markdown(
    """
    <style>
    div[data-testid="stSelectbox"] {
        width: 100%;
    }
    </style>
    """,
    unsafe_allow_html=True
)

col_empty, col_language = st.columns(
    [100 - selector_width, selector_width]
)

with col_language:
    language = st.selectbox(
        "Language",
        LANGUAGES,
        label_visibility    ="collapsed",
        key                 ="language_selector"
    )

lang = "ru" if language == "Русский" else "en"


t = TEXTS[lang]


# =========================================================
# TITLE
# =========================================================

st.title(t["title"])


# =========================================================
# MODE
# =========================================================

if "mode" not in st.session_state:
    st.session_state["mode"] = "Candidate"

mode_options = {
    "Candidate": t["candidate"],
    "HR": t["hr"],
    "About": t.get("about", "About")
}

selected_mode = st.radio(
    t["mode"],
    list(mode_options.values()),
    index=(
        0 if st.session_state["mode"] == "Candidate"
        else (1 if st.session_state["mode"] == "HR" else 2)
    ),
    horizontal=True
)

# Определяем выбранный режим
if selected_mode == t["candidate"]:
    st.session_state["mode"] = "Candidate"
elif selected_mode == t["hr"]:
    st.session_state["mode"] = "HR"
else:
    st.session_state["mode"] = "About"

mode = st.session_state["mode"]


# =========================================================
# CANDIDATE FORM STATE (постоянное хранилище введённых данных)
# =========================================================

# Эти ключи НЕ привязаны к виджетам, поэтому Streamlit
# не удаляет их при смене языка или смены формы.
if "store_full_name" not in st.session_state:
    st.session_state["store_full_name"] = ""
if "store_email" not in st.session_state:
    st.session_state["store_email"] = ""
if "store_educ" not in st.session_state:
    st.session_state["store_educ"] = ""
if "store_experience" not in st.session_state:
    st.session_state["store_experience"] = ""
if "store_birth_date" not in st.session_state:
    st.session_state["store_birth_date"] = date.today()
if "bdate_touched" not in st.session_state:          # <-- new
    st.session_state["bdate_touched"] = False        # <-- new
if "store_position_id" not in st.session_state:
    st.session_state["store_position_id"] = None

# Счётчик версии формы: при увеличении все ключи виджетов
# меняются → Streamlit создаёт их заново и берёт значения
# из store_*. Это единственный надёжный способ визуально
# очистить/обновить поля.
if "candidate_form_version" not in st.session_state:
    st.session_state["candidate_form_version"] = 0


# =========================================================
# CANDIDATE MODE
# =========================================================
if mode == t["candidate"]:
    render_candidate(t, lang, API_URL, HEADERS, load_positions,
                     load_all_applications, load_booked_slots)
elif mode == "About":
    show_about_page(t)
else:
    render_recruiter(t, lang, API_URL, HEADERS, api, load_positions,
                     load_all_applications, load_booked_slots)
