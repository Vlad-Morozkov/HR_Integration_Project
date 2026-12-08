"""Candidate-side upcoming bookings, refresh, reschedule and cancellation."""
from datetime import datetime, timedelta

import requests
import streamlit as st


def render_candidate_bookings(t, API_URL, HEADERS, load_all_applications, load_booked_slots):
    # =========================================================
    # CANDIDATE BOOKINGS TABLE
    # =========================================================
    st.divider()

    # Создаем две колонки: 85% под заголовок, 15% под кнопку
    col_bookings_head, col_bookings_refresh, col_empty0 = st.columns(
        [0.25, 0.1, 0.75],
        vertical_alignment="bottom"
    )

    with col_bookings_head:
        st.subheader(t.get("my_bookings", "My Bookings"))

    with col_bookings_refresh:
        if st.button(t.get("refresh", "Refresh"), use_container_width=True, key="refresh_candidate_bookings"):
            # Очищаем кэш, чтобы подтянуть актуальные брони
            load_all_applications.clear()
            load_booked_slots.clear()
            st.rerun()

    try:
        # Fetch all applications and booked slots
        all_apps = load_all_applications(API_URL)
        all_slots = load_booked_slots(API_URL)

        # Use the existing timezone offset from your app's session state
        tz_offset = st.session_state.get("user_tz_offset", 0.0)
        now_utc = datetime.utcnow()

        valid_candidates = {}
        candidate_bookings = {}

        # Filter and match applications with upcoming slots
        for slot in all_slots:
            app_id = slot.get("application_id")

            # Parse date safely as UTC
            try:
                s_dt_utc = datetime.fromisoformat(slot["start"].replace("Z", "+00:00")).replace(tzinfo=None)
            except Exception:
                continue

            # Check if booking is in the future
            if s_dt_utc >= now_utc:
                app = next((a for a in all_apps if a["id"] == app_id), None)

                # Check if application status is 'New'
                if app and app["status"] == "New":
                    valid_candidates[app_id] = f"{app['full_name']} ({app['email']}). {app.get('position_name', '')}"
                    if app_id not in candidate_bookings:
                        candidate_bookings[app_id] = []
                    candidate_bookings[app_id].append(slot)

        if not valid_candidates:
            st.info(t.get("no_active_bookings", "No candidates with active upcoming bookings found."))
        else:
            # Dropdown ahead of table
            selected_app_id = st.selectbox(
                t.get("select_candidate_booking", "Select Candidate"),
                options=list(valid_candidates.keys()),
                format_func=lambda x: valid_candidates[x],
                key="candidate_booking_selector"
            )

            if selected_app_id:
                bookings = candidate_bookings[selected_app_id]

                # Prepare table data
                table_data = []
                for b in bookings:
                    try:
                        s_dt_utc = datetime.fromisoformat(b["start"].replace("Z", "+00:00")).replace(tzinfo=None)
                        e_dt_utc = datetime.fromisoformat(b["end"].replace("Z", "+00:00")).replace(tzinfo=None)

                        # Apply the local time offset
                        s_dt_local = s_dt_utc + timedelta(hours=tz_offset)
                        e_dt_local = e_dt_utc + timedelta(hours=tz_offset)
                    except Exception:
                        continue

                    # Select column is first
                    table_data.append({
                        t.get("select_booking", "Select"): False,
                        "_id": b["booking_uid"],
                        t.get("date", "Date"): s_dt_local.strftime("%d-%m-%Y"),
                        t.get("time", "Time"): f"{s_dt_local.strftime('%H:%M')} - {e_dt_local.strftime('%H:%M')}",
                        # Check multiple possible backend keys for links
                        "cancel_url": b.get("cancel_url", b.get("cancel_link", "#")),
                        "reschedule_url": b.get("reschedule_url", b.get("reschedule_link", "#"))
                    })

                # Table with Checkbox
                edited_df = st.data_editor(
                    table_data,
                    hide_index=True,
                    width="stretch",
                    disabled=[
                        "_id",
                        t.get("date", "Date"),
                        t.get("time", "Time"),
                        "cancel_url",
                        "reschedule_url"
                    ],
                    column_config={
                        "_id": None,
                        "cancel_url": None,
                        "reschedule_url": None,
                        t.get("select_booking", "Select"): st.column_config.CheckboxColumn(
                            t.get("select_booking", "Select"),
                            width="small"
                        )
                    },
                    key=f"candidate_booking_table_{selected_app_id}"
                )

                # Safe selection logic for both List and DataFrame (Fixes crash & disabled buttons)
                select_col = t.get("select_booking", "Select")
                if hasattr(edited_df, "iloc"):
                    selected_rows = edited_df[edited_df[select_col] == True].to_dict("records")
                else:
                    selected_rows = [row for row in edited_df if row.get(select_col) is True]

                # Инициализируем значения по умолчанию
                final_cancel_url = "#"
                final_reschedule_url = "#"
                system_locked = False  # <-- Значение по умолчанию (переменная существует ВСЕГДА)

                if len(selected_rows) == 1:
                    final_cancel_url = selected_rows[0].get("cancel_url", "#")
                    final_reschedule_url = selected_rows[0].get("reschedule_url", "#")
                elif len(selected_rows) > 1:
                    st.warning(t.get("select_only_one", "Please select only one booking at a time."))

                # Проверяем статус блокировки на сервере (один раз для обеих кнопок)
                system_locked = False
                try:
                    status_resp = requests.get(
                        f"{API_URL}/api/system-status",
                        headers=HEADERS,  # <--- ДОБАВИТЬ
                        timeout=2
                    )
                    if status_resp.status_code == 200:
                        system_locked = status_resp.json().get("locked", False)
                except Exception:
                    pass

                if system_locked:
                    st.warning(t["system_locked_message"])

                # Buttons under the table
                btn_col1, btn_col2 = st.columns(2)

                with btn_col1:
                    # Используем нативную ссылку-кнопку Streamlit
                    st.link_button(
                        t.get("reschedule_booking", "Reschedule"),
                        url=final_reschedule_url,
                        # Блокируем, если не выбрана строка, нет ссылки или система занята
                        disabled=(len(selected_rows) != 1 or final_reschedule_url == "#" or system_locked),
                        use_container_width=True
                    )

                with btn_col2:
                    st.link_button(
                        t.get("cancel_booking", "Cancel Booking"),
                        url=final_cancel_url,
                        # Блокируем, если не выбрана строка, нет ссылки или система занята
                        disabled=(len(selected_rows) != 1 or final_cancel_url == "#" or system_locked),
                        use_container_width=True
                    )

    except requests.RequestException as e:
        st.error(f"Could not load bookings: {e}")
