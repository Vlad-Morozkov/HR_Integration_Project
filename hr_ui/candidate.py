"""Candidate form and upcoming interviews, in their original render order."""
from datetime import date

import requests
import streamlit as st

from validators import is_valid_birth_date, is_valid_email
from .candidate_bookings import render_candidate_bookings


def render_candidate(t, lang, API_URL, HEADERS, load_positions,
                     load_all_applications, load_booked_slots):

    st.header(t["candidate"])


    form_version = st.session_state["candidate_form_version"]

    # -----------------------------------------------------
    # Fill demo data + Clear fields
    # -----------------------------------------------------

    col_fill, col_clear = st.columns(
        [0.2, 0.8],
        vertical_alignment="bottom"
    )

    with col_fill:
        fill_clicked = st.button(
            t["fill_test_data"],
            key="fill_demo_candidate"
        )

    with col_clear:
        clear_label = (t["clear_fields"])
        clear_clicked = st.button(
            clear_label,
            key="clear_candidate_fields"
        )

    if clear_clicked:

        # Очистка постоянного хранилища (должность НЕ трогаем)
        st.session_state["store_full_name"] = ""
        st.session_state["store_email"] = ""
        st.session_state["store_educ"] = ""
        st.session_state["store_experience"] = ""
        st.session_state["store_birth_date"] = date.today()
        st.session_state["bdate_touched"] = False            # <-- new

        # Новая версия формы — все виджеты создаются заново
        st.session_state["candidate_form_version"] += 1

        st.rerun()

    if fill_clicked:

        response = requests.get(
            f"{API_URL}/api/demo-application",
            params={"lang": lang},
            headers=HEADERS,  # <--- ДОБАВИТЬ
            timeout=5
        )

        if response.status_code == 200:

            demo_data = response.json()

            st.session_state["store_full_name"] = demo_data["full_name"]
            st.session_state["store_email"] = demo_data["email"]
            st.session_state["store_educ"] = demo_data["educ"]
            st.session_state["store_experience"] = demo_data["experience"]
            st.session_state["store_birth_date"] = date.fromisoformat(
                demo_data["birth_date"]
            )

            st.session_state["bdate_touched"] = True              # <-- new

            # Новая версия формы — виджеты подхватят демо-данные
            st.session_state["candidate_form_version"] += 1

            st.rerun()

        else:

            st.error(
                f"Could not load test data. "
                f"Error code: {response.status_code}"
            )

    # -----------------------------------------------------
    # Load positions
    # -----------------------------------------------------

    try:
        positions = load_positions(API_URL)

        if not positions:

            st.warning(t["empty_db"])

            if st.button(t["fill_test_data"], key="initialize_demo"):

                try:
                    init_response = requests.post(
                        f"{API_URL}/api/initialize-demo",
                        headers=HEADERS,  # <--- ДОБАВИТЬ
                        timeout=15
                    )

                    init_response.raise_for_status()

                    st.success(t["demo_loaded"])

                    st.rerun()

                except requests.RequestException:
                    st.error(
                        t["demo_load_error"] + " "
                        + t["demo_load_error_check_connection"]
                    )

        else:

            # Берем только свободные позиции и сортируем по названию (pos_name)
            available_positions = sorted(
                [
                    position
                    for position in positions
                    if position["is_free"]
                ],
                key=lambda p: p["pos_name"].lower()  # .lower() чтобы регистр не влиял (А и а)
            )

            if not available_positions:

                st.warning(t["no_positions"])

            else:

                # Индекс сохранённой должности в текущем списке
                position_ids = [p["id"] for p in available_positions]

                if st.session_state["store_position_id"] in position_ids:
                    pos_index = position_ids.index(
                        st.session_state["store_position_id"]
                    )
                else:
                    pos_index = 0

                # Ключ должности — БЕЗ версии: должность не сбрасывается
                selected_position = st.selectbox(
                    t["position"],
                    available_positions,
                    index=pos_index,
                    format_func=lambda position: position["pos_name"],
                    key=f"widget_position_{lang}"
                )

                selected_position_id = selected_position["id"]
                st.session_state["store_position_id"] = selected_position_id

                # -----------------------------------------
                # Поля формы (ключи с версией формы)
                # -----------------------------------------

                st.text_input(
                    t["full_name"],
                    value=st.session_state["store_full_name"],
                    key=f"widget_full_name_{lang}_{form_version}"
                )
                st.session_state["store_full_name"] = st.session_state[
                    f"widget_full_name_{lang}_{form_version}"
                ]

                st.text_input(
                    t["email"],
                    value=st.session_state["store_email"],
                    key=f"widget_email_{lang}_{form_version}"
                )
                st.session_state["store_email"] = st.session_state[
                    f"widget_email_{lang}_{form_version}"
                ]

                st.text_input(
                    t["education"],
                    value=st.session_state["store_educ"],
                    key=f"widget_educ_{lang}_{form_version}"
                )
                st.session_state["store_educ"] = st.session_state[
                    f"widget_educ_{lang}_{form_version}"
                ]

                st.text_input(
                    t["experience"],
                    value=st.session_state["store_experience"],
                    key=f"widget_experience_{lang}_{form_version}"
                )
                st.session_state["store_experience"] = st.session_state[
                    f"widget_experience_{lang}_{form_version}"
                ]

                birth_date_widget_key = (
                    f"widget_birth_date_{lang}_{form_version}"
                )

                if birth_date_widget_key not in st.session_state:
                    st.session_state[birth_date_widget_key] = (
                        st.session_state["store_birth_date"]
                    )

                def _sync_birth_date():
                    st.session_state["store_birth_date"] = (
                        st.session_state[birth_date_widget_key]
                    )
                    st.session_state["bdate_touched"] = True          # <-- new

                st.date_input(
                    t["birth_date"],
                    key=birth_date_widget_key,
                    on_change=_sync_birth_date,
                    format="DD/MM/YYYY",
                    min_value=date(1900, 1, 1)   # нижняя граница
                    # max_value=date.today()        # будущие даты выбрать нельзя
                )

                # -----------------------------------------
                # Birth date validation (only after the user touched it)
                # -----------------------------------------

                birth_date_invalid = not is_valid_birth_date(st.session_state["store_birth_date"])

                show_bdate_error = (
                    st.session_state["bdate_touched"] and birth_date_invalid
                )

                if show_bdate_error:

                    if st.session_state["store_birth_date"] is None:

                        st.error(t["empty_bdate_field"])

                    else:

                        st.markdown(
                            f'<p style="color:red;">'
                            f'{t["birth_date_error"]}'
                            f'</p>',
                            unsafe_allow_html=True
                        )

                # -----------------------------------------
                # Submit application
                # -----------------------------------------

                if st.button(
                    t["submit_application"],
                    disabled=show_bdate_error
                ):

                    # If the user is submitting an untouched (still default) invalid
                    # birth date, mark it touched and re-render so the error appears.
                    st.session_state["bdate_touched"] = True

                    if birth_date_invalid:
                        st.rerun()

                    required_fields = {
                        "store_full_name": t["full_name"],
                        "store_email": t["email"],
                        "store_educ": t["education"],
                        "store_experience": t["experience"],
                    }

                    validation_error = None

                    for field_key, field_name in required_fields.items():
                        field_value = st.session_state[field_key].strip()

                        # 1. Проверка на пустоту
                        if not field_value:
                            validation_error = t["fill_field"].format(field_name=field_name)
                            break

                        # 2. Проверка email сразу после того, как убедились, что он не пустой
                        if field_key == "store_email" and not is_valid_email(field_value):
                            validation_error = t["invalid_email"]
                            break

                    if validation_error:
                        st.error(validation_error)

                    else:

                        application_data = {
                            "position_id": selected_position_id,
                            "educ": st.session_state["store_educ"],
                            "experience": st.session_state["store_experience"],
                            "full_name": st.session_state["store_full_name"],
                            "email": st.session_state["store_email"],
                            "birth_date": st.session_state[
                                "store_birth_date"
                            ].isoformat()
                        }

                        response = requests.post(
                            f"{API_URL}/api/applications",
                            json=application_data,
                            headers=HEADERS,  # <--- ДОБАВИТЬ
                            timeout=5
                        )

                        if response.status_code == 201:
                            load_all_applications.clear() # <-- Очищаем кэш
                            st.session_state["show_success"] = True

                            # Очистка постоянного хранилища
                            st.session_state["store_full_name"] = ""
                            st.session_state["store_email"] = ""
                            st.session_state["store_educ"] = ""
                            st.session_state["store_experience"] = ""
                            st.session_state["store_birth_date"] = date.today()
                            st.session_state["bdate_touched"] = False            # <-- new

                            # Новая версия формы — поля визуально очистятся
                            st.session_state["candidate_form_version"] += 1

                            st.rerun()

                        elif response.status_code == 409:
                            st.error(t["duplicate_application"])
                        elif response.status_code == 422:
                            st.error(t["submit_error"])
                        elif response.status_code == 503:
                            # <-- ДОБАВИТЬ ЭТО
                            st.error(t["system_locked_message"])
                        else:
                            st.error(
                                f'{t["submit_error"]} '
                                f'Error code: {response.status_code}.'
                            )

                if st.session_state.pop("show_success", False):
                    st.success(t["success"])

    except requests.RequestException:

        st.error(t["connection_error"])

    render_candidate_bookings(t, API_URL, HEADERS, load_all_applications, load_booked_slots)
