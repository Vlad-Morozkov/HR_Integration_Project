"""Recruiter calendar rendering, selection and cancellation."""
from datetime import datetime, timedelta, timezone

import requests
import streamlit as st
from streamlit_calendar import calendar


def render_calendar(t, API_URL, HEADERS, all_applications, calendar_locale, load_all_applications, load_booked_slots, _handle_stale_data_or_lock):
    # =========================================
    # Calendar toggle + guard
    # =========================================
    if "calendar_version" not in st.session_state:
        st.session_state["calendar_version"] = 0

    def _toggle_cal():
        new_state = not st.session_state.get("calendar_expanded", False)
        st.session_state["calendar_expanded"] = new_state
        if not new_state:
            # Очищаем свободный слот
            st.session_state.pop("booking_start", None)
            st.session_state.pop("booking_end", None)

            # Очищаем выбранную бронь (синюю рамку)
            st.session_state.pop("selected_booking_uid", None)
            st.session_state.pop("selected_booking_start", None)
            st.session_state.pop("selected_booking_end", None)
            st.session_state.pop("selected_booking_name", None)

        st.session_state.pop("ignore_next_calendar_callback", None)

        # Убиваем кэш календаря, чтобы он не вернул старый dateClick
        st.session_state["calendar_version"] += 1

    toggle_label = (
        f"▲ {t.get('collapse_calendar', 'Collapse calendar')}"
        if st.session_state.get("calendar_expanded", False)
        else f"▼ {t.get('expand_calendar', 'Expand calendar')}"
    )

    # Если календарь развернут — показываем две колонки (Развернуть/Свернуть + Отменить)
    if st.session_state.get("calendar_expanded", False):

        col_calendar, col_cancel = st.columns(2)

        with col_calendar:
            st.button(
                toggle_label,
                key="calendar_toggle_button",
                on_click=_toggle_cal
            )

        with col_cancel:
            cancel_booking_clicked = st.button(
                t.get("cancel_booking", "Cancel Booking"),
                key="cancel_booking_button",
                disabled=not bool(
                    st.session_state.get("selected_booking_uid")
                )
            )
    # Если календарь свернут — показываем только кнопку развернуть
    else:
        st.button(
            toggle_label,
            key="calendar_toggle_button",
            on_click=_toggle_cal
        )
        cancel_booking_clicked = False  # Важно! Чтобы код ниже не упал с ошибкой

    # ГАРД (оставляем)
    if not st.session_state.get("calendar_expanded", False):
        st.session_state.pop("booking_start", None)
        st.session_state.pop("booking_end", None)

        # Очищаем выбранную бронь
        st.session_state.pop("selected_booking_uid", None)
        st.session_state.pop("selected_booking_start", None)
        st.session_state.pop("selected_booking_end", None)
        st.session_state.pop("selected_booking_name", None)

    # =========================================
    # Calendar — rendered only when expanded
    # =========================================

    # Берем настройки локализации из словаря t
    cal_locale    = t.get("locale_code", "en")
    cal_today     = t.get("today", "today")
    cal_week      = t.get("week", "week")
    cal_day       = t.get("day", "day")
    cal_all_day   = t.get("all_day", "all-day")


    if st.session_state["calendar_expanded"]:
        calendar_options = {
            "initialView": "timeGridWeek",
            "selectable": True,
            "selectOverlap": False,
            "slotMinTime": "09:00:00",
            "slotMaxTime": "18:00:00",
            "slotDuration": "00:30:00",
            "snapDuration": "00:30:00",
            # Первый день недели: 1 для РФ (Пн), 0 для США (Вс)
            "firstDay": 1 if cal_locale == "ru" else 0,
            # Когда закоменчено можно листать в прошлое
            # "validRange": {
            #     "start": date.today().isoformat()
            # },
            "headerToolbar": {
                "left": "prev,next today",
                "center": "title",
                "right": "timeGridWeek,timeGridDay",
            },
            "height": 500,

            # --- ЛОКАЛИЗАЦИЯ ---
            "buttonText": {
                "today": cal_today,
                "week": cal_week,
                "day": cal_day
            },
            "allDayText": cal_all_day,

            # --- ФОРМАТЫ ОТОБРАЖЕНИЯ ---
            "locale": calendar_locale,
            "titleFormat": {
                "year": "numeric",
                "month": "long"
            },
            "dayHeaderFormat": {
                "weekday": "short",
                "month": "numeric",
                "day": "numeric",
                "omitCommas": True
            },
            "slotLabelFormat": {
                "hour": "2-digit",
                "minute": "2-digit",
                "hour12": False
            },
            "eventTimeFormat": {
                "hour": "2-digit",
                "minute": "2-digit",
                "hour12": False
            },
            # ----------------------
        }

        # Fetch booked slots from backend
        try:
            booked_slots = load_booked_slots(API_URL)
        except Exception as e:
            st.warning(f"Could not load booked slots: {e}")
            booked_slots = []

        # Use no chunks split

        # 1 ver - use no 30 min chunks-------------
        # Build events
        calendar_events = []
        color_palette = [
                        "#e74c3c", "#43abf1", "#08e021", "#f1c40f", "#9b59b6",
                        "#f07000", "#1abc9c", "#004d9a", "#e84393", "#e75c11b6"
                        ]

        app_color_map = {}

        booked_title = t.get("booked", "Booked")
        selected_booking_uid = st.session_state.get("selected_booking_uid")

        # 1. Собираем все уникальные ID заявок, у которых есть брони, и сортируем их
        unique_booked_app_ids = sorted(list({
            slot.get("application_id") for slot in booked_slots
            if slot.get("application_id") is not None
        }))

        # 2. Раздаем цвета строго по порядку (0, 1, 2, 3...)
        # Кандидат с самым маленьким ID получит первый цвет, следующий - второй и т.д.
        app_color_map = {
            app_id: color_palette[idx % len(color_palette)]
            for idx, app_id in enumerate(unique_booked_app_ids)
        }

        for slot in booked_slots:
            app_id = slot.get("application_id", "")
            slot_color = app_color_map.get(app_id, "#cccccc")
            is_selected = (selected_booking_uid == slot["booking_uid"])

            app = next((a for a in all_applications if a["id"] == app_id), None)
            if app:
                candidate_name = f"{app['full_name']} ({app['position_name']})"
            else:
                candidate_name = booked_title

            tz_offset = st.session_state.get("user_tz_offset", 0.0)
            try:
                s_dt = datetime.fromisoformat(slot["start"].replace("Z", "+00:00")).replace(tzinfo=None)
                e_dt = datetime.fromisoformat(slot["end"].replace("Z", "+00:00")).replace(tzinfo=None)

                # Переводим в локальное время
                s_local = s_dt + timedelta(hours=tz_offset)
                e_local = e_dt + timedelta(hours=tz_offset)

                # Форматируем строку БЕЗ Z, чтобы календарь нарисовал ровно это время
                start_local_str = s_local.strftime("%Y-%m-%dT%H:%M:%S")

                end_local_str = e_local.strftime("%Y-%m-%dT%H:%M:%S")

                if app:
                    t_name = app["full_name"]
                    t_pos = app.get("position_name", "No position")
                else:
                    t_name = booked_title
                    t_pos = ""

                time_str = f"{s_local.strftime('%H:%M')} - {e_local.strftime('%H:%M, %d.%m.%Y')}"
                tooltip_text = f"{t_name}\n{t_pos}\n{time_str}"
            except Exception:
                tooltip_text = candidate_name
                start_local_str = slot["start"]
                end_local_str = slot["end"]

            event = {
                "id": slot["booking_uid"],
                "title": candidate_name,
                "start": start_local_str,  # <-- Теперь тут локальное время без Z
                "end": end_local_str,      # <-- Теперь тут локальное время без Z
                "backgroundColor": slot_color,
                "tooltip": tooltip_text,
            }

            if is_selected:
                event["classNames"] = ["selected-booking-frame"]

            calendar_events.append(event)

        # Define the thick CSS frame
        bold_frame_css = """
                .fc-event.selected-booking-frame {
                    border: 3px solid #093445 !important; /* Темно-синяя рамка 3px */
                    box-shadow: 0 0 8px rgba(9, 52, 69, 0.8) !important; /* Свечение в тон рамки */
                    z-index: 10 !important;
                }
                """

        # Call the calendar function
        calendar_result = calendar(
            events=calendar_events,
            options=calendar_options,
            custom_css=bold_frame_css,  # <--- This is the magic line
            key=f"booking_calendar_v{st.session_state['calendar_version']}",
        )
        # ----- Handle drag-select -----
        if calendar_result and calendar_result.get("callback") == "select":
            if st.session_state.pop("ignore_next_calendar_callback", False):
                pass  # Игнорируем старый клик
            else:
                sel = calendar_result["select"]

                # Парсим время, которое прислал календарь (локальное)
                sel_start_local = datetime.fromisoformat(sel["start"].replace("Z", "+00:00"))
                sel_end_local = datetime.fromisoformat(sel["end"].replace("Z", "+00:00"))

                tz_offset = st.session_state.get("user_tz_offset", 0.0)

                # Переводим ЛОКАЛЬНОЕ время обратно в UTC для сохранения и проверки
                if sel_start_local.tzinfo is not None:
                    sel_start_utc = sel_start_local.astimezone(timezone.utc).replace(tzinfo=None)
                    sel_end_utc = sel_end_local.astimezone(timezone.utc).replace(tzinfo=None)
                else:
                    sel_start_utc = sel_start_local - timedelta(hours=tz_offset)
                    sel_end_utc = sel_end_local - timedelta(hours=tz_offset)

                # Проверка "в прошлом" (сравниваем чистый UTC)
                if sel_start_utc < datetime.utcnow():
                    st.warning(t["slot_in_past"])
                else:
                    st.session_state.pop("selected_booking_uid", None)
                    st.session_state.pop("selected_booking_start", None)
                    st.session_state.pop("selected_booking_end", None)

                    # Форматируем в строку UTC для сохранения (с буквой Z на конце)
                    start_iso = sel_start_utc.strftime("%Y-%m-%dT%H:%M:%S.000Z")
                    end_iso = sel_end_utc.strftime("%Y-%m-%dT%H:%M:%S.000Z")

                    if (
                        st.session_state.get("booking_start") != start_iso
                        or st.session_state.get("booking_end") != end_iso
                    ):
                        st.session_state["booking_start"] = start_iso
                        st.session_state["booking_end"] = end_iso
                        st.rerun()

        # ----- Handle single-click -----
        if calendar_result and calendar_result.get("callback") == "dateClick":
            if st.session_state.pop("ignore_next_calendar_callback", False):
                pass
            else:
                date_str = calendar_result["dateClick"]["date"]
                try:
                    # Парсим локальное время (с Z или без)
                    start_dt_local = datetime.fromisoformat(date_str.replace("Z", "+00:00"))

                    tz_offset = st.session_state.get("user_tz_offset", 0.0)

                    # Переводим ЛОКАЛЬНОЕ время обратно в UTC
                    if start_dt_local.tzinfo is not None:
                        start_dt_utc = start_dt_local.astimezone(timezone.utc).replace(tzinfo=None)
                    else:
                        start_dt_utc = start_dt_local - timedelta(hours=tz_offset)

                    end_dt_utc = start_dt_utc + timedelta(minutes=30)

                    # Проверка "в прошлом"
                    if start_dt_utc < datetime.utcnow():
                        st.warning(t["slot_in_past"])
                        st.stop()

                    start_iso = start_dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000Z")
                    end_iso = end_dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000Z")

                    overlaps_booked = any(
                        start_iso < slot["end"] and end_iso > slot["start"]
                        for slot in booked_slots
                    )

                    if overlaps_booked:
                        st.info(t["slot_already_booked"])
                    else:
                        st.session_state.pop("selected_booking_uid", None)
                        st.session_state.pop("selected_booking_start", None)
                        st.session_state.pop("selected_booking_end", None)

                        if (
                            st.session_state.get("booking_start") != start_iso
                            or st.session_state.get("booking_end") != end_iso
                        ):
                            st.session_state["booking_start"] = start_iso
                            st.session_state["booking_end"] = end_iso
                            st.rerun()
                except Exception as e:
                    st.error(f"Could not parse slot: {e}")

        # ----- Handle clicks on booked events -----
        if calendar_result and calendar_result.get("callback") == "eventClick":
            clicked_event = calendar_result["eventClick"]["event"]
            booking_uid = clicked_event.get("id")

            if booking_uid and st.session_state.get("selected_booking_uid") != booking_uid:
                st.session_state["selected_booking_uid"] = booking_uid
                st.session_state["selected_booking_name"] = clicked_event.get("title", "Candidate")
                st.session_state.pop("booking_start", None)
                st.session_state.pop("booking_end", None)

                # ИСПРАВЛЕНИЕ: Берем оригинальное UTC время из booked_slots, а не локальное из календаря
                original_slot = next((s for s in booked_slots if s["booking_uid"] == booking_uid), None)
                if original_slot:
                    st.session_state["selected_booking_start"] = original_slot["start"]
                    st.session_state["selected_booking_end"] = original_slot["end"]
                else:
                    st.session_state["selected_booking_start"] = clicked_event.get("start")
                    st.session_state["selected_booking_end"] = clicked_event.get("end")

                st.rerun()

    # =========================================
    # Cancel interview booking
    # =========================================

    if cancel_booking_clicked:

        booking_uid = st.session_state.get("selected_booking_uid")

        if not booking_uid:
            st.warning("Please select a booked interview first.")

        else:

            try:
                with st.spinner(t["canceling_booking"]):

                    cancel_response = requests.post(
                        f"{API_URL}/api/interviews/{booking_uid}/cancel",
                        headers=HEADERS,  # <--- ДОБАВИТЬ
                        timeout=15
                    )

                if cancel_response.status_code == 200:
                    load_booked_slots.clear() # <-- Очищаем кэш
                    load_all_applications.clear() # <-- Очищаем кэш
                    # Clear selected booking
                    st.session_state.pop("selected_booking_uid", None)
                    st.session_state.pop("selected_booking_start", None)
                    st.session_state.pop("selected_booking_end", None)

                    # Clear free-slot selection too
                    st.session_state.pop("booking_start", None)
                    st.session_state.pop("booking_end", None)

                    # Refresh calendar
                    st.session_state["calendar_version"] += 1

                    st.session_state["booking_cancelled_message"] = True

                    st.rerun()

                else:
                    if cancel_response.status_code == 503:
                        st.session_state["current_action_message"] = t["system_locked_message"]
                        _handle_stale_data_or_lock()
                    else:
                        try:
                            detail = cancel_response.json().get("detail", cancel_response.text)
                        except Exception:
                            detail = cancel_response.text[:300]
                        st.session_state["current_action_message"] = f"Cancellation failed: {detail}"

                    st.session_state["current_action_message_type"] = "error"
                    st.rerun()

                    # Booking no longer active — clear stale selection
                    if cancel_response.status_code in (404, 409):

                        st.session_state.pop("selected_booking_uid", None)
                        st.session_state.pop("selected_booking_start", None)
                        st.session_state.pop("selected_booking_end", None)

                        st.session_state["calendar_version"] += 1
                        st.rerun()

            except requests.RequestException as e:
                st.error(f"Cancellation request failed: {e}")
