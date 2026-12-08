"""Recruiter panels rendered in place by the recruiter screen."""
from datetime import datetime, timedelta
import time

import pandas as pd
import requests
import streamlit as st

from api_client import ApiConflictError, ApiLockedError


def render_demo_gate(t, API_URL, HEADERS, load_all_applications, load_positions, load_booked_slots):
    # =========================================================
    # GLOBAL DEMO LOADING GUARD (Монопольный режим интерфейса)
    # =========================================================
    is_demo_loading = st.query_params.get("demo_loading") == "1"

    if is_demo_loading:
        # Красивый спиннер + текст, который не мигает
        _spinner_html = f"""
        <div style="display: flex; align-items: center; gap: 12px; background-color: #e3f2fd; padding: 0.9rem 1rem; border-radius: 0.5rem; border: 1px solid #90caf9; font-family: 'Source Sans Pro', sans-serif; font-size: 16px; color: #0d47a1;">
            <div style="border: 3px solid rgba(13, 71, 161, 0.2); border-top: 3px solid #0d47a1; border-radius: 50%; width: 20px; height: 20px; animation: spin 1s linear infinite;"></div>
            <span>{t["DemoData&BookingGeneration"]}</span>
        </div>
        <style>
            @keyframes spin {{
                0% {{ transform: rotate(0deg); }}
                100% {{ transform: rotate(360deg); }}
            }}
        </style>
        """
        st.markdown(_spinner_html, unsafe_allow_html=True)

        # 1. Отправляем запрос (если еще не отправляли в этой сессии)
        if not st.session_state.get("demo_post_sent"):
            st.session_state["demo_post_sent"] = True
            tz_offset = st.session_state.get("user_tz_offset", 0.0)
            try:
                # Маленький таймаут. Если сервер занят, он ответит 503.
                requests.post(
                    f"{API_URL}/api/reset-demo",
                    params={"tz_offset": tz_offset},
                    headers=HEADERS,  # <--- ДОБАВИТЬ
                    timeout=1
                )
            except requests.Timeout:
                pass # Запрос ушел в работу (сервер взял 15 секунд)
            except Exception:
                pass # Игнорируем, статус проверим ниже

        # 2. Используем фрагмент для опроса статуса (без мигания всей страницы)
        if st.session_state.get("demo_post_sent"):

            # Проверяем, поддерживает ли твоя версия Streamlit фрагменты
            if hasattr(st, "fragment"):
                @st.fragment(run_every=2)
                def _poll_status():
                    try:
                        status_resp = requests.get(
                            f"{API_URL}/api/system-status",
                            headers=HEADERS,  # <--- ДОБАВИТЬ
                            timeout=2
                        )
                        is_locked = status_resp.json().get("locked", False)
                    except Exception:
                        is_locked = True # Если сервер не отвечает, считаем, что занят

                    if not is_locked:
                        # Сервер освободился! Завершаем
                        load_all_applications.clear()
                        load_positions.clear()
                        load_booked_slots.clear()
                        st.session_state["demo_loaded_message"] = True
                        st.session_state.pop("demo_post_sent", None)
                        st.query_params.pop("demo_loading", None)
                        st.rerun() # Перезапускаем страницу уже без плашки
                    else:
                        pass # Спиннер уже крутится наверху

                _poll_status()
            else:
                # Резервный вариант для старых версий Streamlit
                with st.spinner("Please wait..."):
                    time.sleep(2)
                    st.rerun()

        # 3. ЖЕСТКАЯ ОСТАНОВКА ИНТЕРФЕЙСА
        # Пока идет загрузка, календарь и таблица не рисуются вообще
        st.stop()


def render_application_filters(t, API_URL, load_positions):
    # ---------------------------------------------
    # Applications
    # ---------------------------------------------

    st.subheader(t["applications"])

    # -----------------------------------------------------
    # Filters
    # -----------------------------------------------------

    if "position_filter" not in st.session_state:
        st.session_state["position_filter"] = ""

    if "email_filter" not in st.session_state:
        st.session_state["email_filter"] = ""

    if "full_name_filter" not in st.session_state:
        st.session_state["full_name_filter"] = ""

    if "status_filter" not in st.session_state:
        st.session_state["status_filter"] = ""

    if "selected_row_app_id" not in st.session_state:
        st.session_state["selected_row_app_id"] = None

    filter_header_col, clear_filter_col = st.columns(
        [0.90, 0.10],
        vertical_alignment="center"
    )

    with filter_header_col:
        filters_expanded = st.expander(
            f" **{t['filters']}**",
            expanded=False
        )

    with clear_filter_col:
        if st.button(t["clear_filters"]):
            st.session_state["position_filter"] = ""
            st.session_state["email_filter"] = ""
            st.session_state["full_name_filter"] = ""
            st.session_state["status_filter"] = ""
            st.session_state.pop("email_duplicate_active", None)
            st.session_state["selected_row_app_id"] = None   # Снимает галочку с выделенной в предыдущем действии строки
            st.session_state["editor_version"] = (
                st.session_state.get("editor_version", 0) + 1
            )
            st.rerun()

    with filters_expanded:
        # --- 1. Фильтр по статусу (из прошлого шага) ---
        status_options = ["", "New", "Hired", "Canceled"]

        def _fmt_status(s):
            if s == "": return t.get("status_all", "All")
            if s == "New": return t.get("status_new", "New")
            if s == "Hired": return t.get("status_hired", "Hired")
            if s == "Canceled": return t.get("status_canceled", "Canceled")
            return s

        current_status_idx = status_options.index(st.session_state["status_filter"]) if st.session_state["status_filter"] in status_options else 0
        status_filter_input = st.selectbox(
            t.get("status", "Status"),
            options=status_options,
            index=current_status_idx,
            format_func=_fmt_status
        )

        # --- 2. Фильтр по позиции (умный выпадающий список) ---
        # Загружаем список должностей из кэша (функция load_positions уже есть в коде)
        try:
            _all_positions = load_positions(API_URL)
            pos_names = [p["pos_name"] for p in _all_positions]
        except Exception:
            pos_names = []

        # Чтобы текущий фильтр не терялся, если такой позиции больше нет в базе
        _current_pos = st.session_state["position_filter"]
        if _current_pos and _current_pos not in pos_names:
            pos_names.insert(0, _current_pos)

        _pos_index = pos_names.index(_current_pos) if _current_pos in pos_names else None

        position_filter_input = st.selectbox(
            t["position"],
            options=pos_names,
            index=_pos_index,
            accept_new_options=True,  # Позволяет вводить свои значения
            placeholder="Введите для поиска или выберите...",
        )

        # --- 3. Остальные фильтры ---
        email_filter_input = st.text_input(
            t["email"],
            value=st.session_state["email_filter"]
        )

        full_name_filter_input = st.text_input(
            t["full_name"],
            value=st.session_state["full_name_filter"]
        )

        # --- 4. Применение фильтров ---
        if st.button(t["apply_filters"]):
            # Если пользователь стер все в selectbox, Streamlit присылает None,
            # поэтому заменяем на пустую строку для безопасного сохранения.
            st.session_state["position_filter"] = position_filter_input if position_filter_input else ""
            st.session_state["email_filter"] = email_filter_input
            st.session_state["full_name_filter"] = full_name_filter_input
            st.session_state["status_filter"] = status_filter_input
            st.rerun()


def render_selected_interview_summary(t):
    # =========================================
    # Show current selection (always visible)
    # =========================================
    _bs = st.session_state.get("booking_start")
    _be = st.session_state.get("booking_end")

    _sel_b_start = st.session_state.get("selected_booking_start")
    _sel_b_end = st.session_state.get("selected_booking_end")
    _sel_b_name = st.session_state.get("selected_booking_name")

    if _bs and _be:
        # Это если выбран СВОБОДНЫЙ слот
        try:
            bs_dt = datetime.fromisoformat(_bs.replace("Z", "+00:00")).replace(tzinfo=None)
            be_dt = datetime.fromisoformat(_be.replace("Z", "+00:00")).replace(tzinfo=None)

            tz_offset = st.session_state.get("user_tz_offset", 0.0)
            bs_dt_local = bs_dt + timedelta(hours=tz_offset)
            be_dt_local = be_dt + timedelta(hours=tz_offset)

            if bs_dt_local.date() == be_dt_local.date():
                display_str = f"{bs_dt_local.strftime('%H:%M')} → {be_dt_local.strftime('%H:%M %d.%m.%Y')}"
            else:
                display_str = f"{bs_dt_local.strftime('%H:%M %d.%m.%Y')} → {be_dt_local.strftime('%H:%M %d.%m.%Y')}"
        except Exception:
            display_str = f"{_bs} → {_be}"

        _msg_col, _clear_col = st.columns([6, 1])
        with _msg_col:
            st.success(f"{t['selected_slot']}: {display_str}")
        with _clear_col:
            def _clear_slot():
                st.session_state.pop("booking_start", None)
                st.session_state.pop("booking_end", None)
                st.session_state["calendar_version"] += 1

            st.button("✕", key="clear_slot_btn", on_click=_clear_slot, help=t.get("clear_slot", "Clear selection"))

    elif _sel_b_start and _sel_b_end:
        # Это если выбран ЗАНЯТЫЙ слот (для отмены)
        try:
            bs_dt = datetime.fromisoformat(_sel_b_start.replace("Z", "+00:00")).replace(tzinfo=None)
            be_dt = datetime.fromisoformat(_sel_b_end.replace("Z", "+00:00")).replace(tzinfo=None)

            tz_offset = st.session_state.get("user_tz_offset", 0.0)
            bs_dt_local = bs_dt + timedelta(hours=tz_offset)
            be_dt_local = be_dt + timedelta(hours=tz_offset)

            if bs_dt_local.date() == be_dt_local.date():
                display_str = f"{bs_dt_local.strftime('%H:%M')} → {be_dt_local.strftime('%H:%M %d.%m.%Y')}"
            else:
                display_str = f"{bs_dt_local.strftime('%H:%M %d.%m.%Y')} → {be_dt_local.strftime('%H:%M %d.%m.%Y')}"
        except Exception:
            display_str = f"{_sel_b_start} → {_sel_b_end}"

        _msg_col, _clear_col = st.columns([6, 1])
        with _msg_col:
            # Используем синий цвет (st.info) для занятого слота
            st.info(f"{t.get('selected_booking', 'Selected booking')}: {display_str} - {_sel_b_name}")
        with _clear_col:
            def _clear_booked_slot():
                st.session_state.pop("selected_booking_uid", None)
                st.session_state.pop("selected_booking_start", None)
                st.session_state.pop("selected_booking_end", None)
                st.session_state.pop("selected_booking_name", None)
                st.session_state["calendar_version"] += 1

            st.button("✕", key="clear_booked_slot_btn", on_click=_clear_booked_slot, help=t.get("clear_slot", "Clear selection"))

    else:
        if st.session_state.get("calendar_expanded", False):
            st.info(t["select_slot_first"])


def render_positions_and_demo_controls(t, API_URL, api, load_positions):
    # -----------------------------------------------------
    # Positions
    # -----------------------------------------------------

    st.subheader(t["positions"])

    try:
        positions = load_positions(API_URL)

        if positions:
            positions_data = []

            for position in positions:
                positions_data.append({
                    t["position"]: position["pos_name"],
                    t["available"]: "✔" if position["is_free"] else ""
                })

            df = pd.DataFrame(positions_data)

            available_column = t["available"]


            # old
            #styled_df = df.style.applymap(

            # actual
            styled_df = df.style.map(
                lambda value: (
                    "color: green; font-weight: bold; font-size: 24px;"
                    if value == "✔" else ""
                ),
                subset=[available_column]
            )

            st.dataframe(
                styled_df,
                width="stretch",
                hide_index=True
            )

    except requests.RequestException as e:
        st.error(f"Error loading positions: {e}")

    # -----------------------------------------------------
    # Add position
    # -----------------------------------------------------

    # 1. Функция-колбэк. Срабатывает ДО перерисовки страницы,
    # поэтому может безопасно менять значение текстового поля.
    def _add_position_callback():
        pos_name = st.session_state.get("new_position_input", "").strip()

        if not pos_name:
            st.session_state["position_error_message"] = t["position_empty"]
            return

        try:
            api.create_position(pos_name)
            load_positions.clear()
            st.session_state["position_added_message"] = True
            st.session_state["new_position_input"] = ""
        except ApiConflictError as e:
            if e.code == "POSITION_EXISTS":
                st.session_state["position_error_message"] = "Должность с таким названием уже существует."
            else:
                st.session_state["position_error_message"] = e.detail
        except ApiLockedError:
            st.session_state["position_error_message"] = t["system_locked_message"]
        except Exception as e:
            st.session_state["position_error_message"] = str(e)

    # 2. Текстовое поле с фиксированным ключом
    st.text_input(
        t["new_position"],
        key="new_position_input"
    )

    # 3. Кнопка вызывает колбэк
    st.button(t["add_position"], on_click=_add_position_callback)

    # 4. Вывод сообщений (после кнопки)
    if "position_error_message" in st.session_state:
        st.error(st.session_state.pop("position_error_message"))

    if st.session_state.pop("position_added_message", False):
        st.success(t["position_added"])

    # -----------------------------------------------------
    # Reset demo
    # -----------------------------------------------------

    if st.button(t["reset_demo"]):
        st.query_params["demo_loading"] = "1"
        st.rerun()

    if st.session_state.pop("demo_loaded_message", False):
        st.success(t["demo_loaded"])
