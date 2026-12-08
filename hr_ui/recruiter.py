"""Recruiter screen: filters, candidate editing, calendar and demo controls."""
from datetime import datetime, timedelta
import html

import requests
import streamlit as st
import streamlit.components.v1 as components

from api_client import ApiConflictError, ApiLockedError
from validators import has_email_duplicate, is_valid_email, normalize_email
from .notices import show_duplicate_email_notice
from .recruiter_calendar import render_calendar
from .recruiter_panels import (
    render_application_filters,
    render_demo_gate,
    render_positions_and_demo_controls,
    render_selected_interview_summary,
)


def render_recruiter(t, lang, API_URL, HEADERS, api, load_positions,
                     load_all_applications, load_booked_slots):
    # -----------------------------------------------------
    # HELPER: собрать будущие брони кандидата для промпта отмены
    # -----------------------------------------------------

    def _collect_candidate_bookings(application_id: int) -> list:
        try:
            slots = load_booked_slots(API_URL)
        except Exception:
            return []
        return [
            s for s in slots
            if s.get("application_id") == application_id
        ]

    def _schedule_bookings_cancel_prompt(application_id: int, candidate_name: str) -> None:
        """
        Если у кандидата есть будущие брони — сохраняет их в session_state,
        чтобы промпт отрисовался на следующем рендере.
        Ничего не делает, если броней нет.
        """
        bookings = _collect_candidate_bookings(application_id)
        if bookings:
            st.session_state["bookings_to_cancel"] = {
                "name": candidate_name,
                "bookings": bookings,
            }

    def _handle_stale_data_or_lock():
        """
        Вызывается, когда данные на сервере изменились (другой пользователь сделал сброс),
        или когда система заблокирована (монопольный режим).
        Принудительно сбрасывает интерфейс, чтобы HR не нанял "фантомного" кандидата.
        """
        # 1. Полностью очищаем кэш, чтобы при следующем рендере скачались новые данные
        load_all_applications.clear()
        load_positions.clear()
        load_booked_slots.clear()

        # 2. Снимаем выделение со строки таблицы
        st.session_state["selected_row_app_id"] = None
        st.session_state["active_application_id"] = None

        # 3. Очищаем выбранные слоты в календаре
        st.session_state.pop("booking_start", None)
        st.session_state.pop("booking_end", None)
        st.session_state.pop("selected_booking_uid", None)
        st.session_state.pop("selected_booking_start", None)
        st.session_state.pop("selected_booking_end", None)
        st.session_state.pop("selected_booking_name", None)

        # 4. Меняем версию таблицы, чтобы она перерисовалась с нуля
        st.session_state["editor_version"] = st.session_state.get("editor_version", 0) + 1

    render_demo_gate(t, API_URL, HEADERS, load_all_applications, load_positions, load_booked_slots)
    # -----------------------------------------------------
    # HR Header and Refresh
    # -----------------------------------------------------

    header_col, refresh_col = st.columns(
        [0.05, 0.65],
        vertical_alignment="bottom"
    )

    with header_col:
        st.header(t["hr"])


    with refresh_col:
        if st.button(t["refresh"]):
            load_all_applications.clear()
            load_positions.clear()
            load_booked_slots.clear()

            # Очищаем залипшие сообщения
            st.session_state.pop("current_action_message", None)
            st.session_state.pop("current_action_message_type", None)

            st.session_state["editor_version"] = (
                st.session_state.get("editor_version", 0) + 1
            )
            st.rerun()

    render_application_filters(t, API_URL, load_positions)


    # -----------------------------------------------------
    # Support Email
    # -----------------------------------------------------

    if "support_email" not in st.session_state:
        st.session_state["support_email"] = ""

    support_email = st.session_state["support_email"]


    # -----------------------------------------------------
    # Load applications
    # -----------------------------------------------------

    try:
        # Теперь скачиваем ВСЕ заявки один раз и фильтруем на клиенте
        all_applications = load_all_applications(API_URL)

        position_q = st.session_state["position_filter"].strip().casefold()
        full_name_q = st.session_state["full_name_filter"].strip().casefold()
        email_q = st.session_state["email_filter"].strip().casefold()
        status_q = st.session_state["status_filter"].strip()  # <-- Забираем статус

        applications = all_applications

        if position_q:
            applications = [a for a in applications if position_q in str(a.get("position_name", "")).casefold()]
        if full_name_q:
            applications = [a for a in applications if full_name_q in str(a.get("full_name", "")).casefold()]
        if email_q:
            applications = [a for a in applications if email_q in str(a.get("email", "")).casefold()]
        if status_q:
            applications = [a for a in applications if a.get("status") == status_q]

        # =========================================
        # СОРТИРОВКА
        # Сортируем по дате подачи заявки (app_date) от новых к старым.
        # Если даты одинаковые, сортируем по ID (от большего к меньшему).
        # =========================================
        applications = sorted(
            applications,
            key=lambda x: (x.get("app_date", ""), x.get("id", 0)),
            reverse=True
        )

        # -------------------------------------------------
        # No applications
        # -------------------------------------------------

        if not applications:

            st.info(t["no_applications"])


        else:

            # ---------------------------------------------
            # Prepare table data
            # ---------------------------------------------

            display_data = []

            # FIX: single-select — галочка только у сохранённой строки
            _selected_id = st.session_state.get("selected_row_app_id")

            for application in applications:

                display_data.append({
                    "_app_id": application["id"],
                    t["select"]: (application["id"] == _selected_id),  # <-- было: False
                    t["position"]: application["position_name"],
                    t["education"]: application["educ"],
                    t["experience"]: application["experience"],
                    t["full_name"]: application["full_name"],
                    t["email"]: application["email"],
                    t["application_date"]: datetime.fromisoformat(
                        application["app_date"]
                    ).strftime("%d-%m-%Y"),
                    t["status"]: {
                        "New": t["status_new"],
                        "Hired": t["status_hired"],
                        "Canceled": t["status_canceled"]
                    }.get(application["status"], application["status"])
                })



            # ---------------------------------------------
            # Editable applications table
            # ---------------------------------------------


            edited_data = st.data_editor(
                display_data,
                key=f"edited_data_{st.session_state.get('editor_version', 0)}",
                width="stretch",
                hide_index=True,
                disabled=[
                    t["position"],
                    t["education"],
                    t["experience"],
                    t["full_name"],
                    t["application_date"],
                    t["status"]
                ],
                column_config={
                    "_app_id": None,  # <-- ДОБАВИТЬ (скрывает колонку из интерфейса)
                    t["select"]: st.column_config.CheckboxColumn(
                        t["select"],
                        help=t["select_one"]
                    ),
                    t["email"]: st.column_config.TextColumn(
                    t["email"],
                    help=t["email_help"]
                )
                }
            )


            # -------------------------------------------------
            # Deferred duplicate-email notice (shown after rerun)
            # -------------------------------------------------
            if st.session_state.pop("email_duplicate_show", False):
                pending_email = st.session_state.pop("email_duplicate_email", None)
                if pending_email is not None:
                    show_duplicate_email_notice(
                        t["email_duplicate_active"],
                        pending_email,
                        t["cancel_email_changes"],
                        t["email_copied"],
                        t["click_email_to_copy"]
                    )

            # -------------------------------------------------
            # Detect and save changed emails
            # -------------------------------------------------

            email_updated_flag = False
            force_ui_reset = False

            # FIX 1.3:
            # Снимаем блокировку email_duplicate_active в начале каждого запуска.
            # Логика: дубликат обнаруживается в ТЕКУЩЕМ запуске → ставится флаг →
            # st.rerun() → таблица перерисовывается с оригинальными email →
            # на следующем запуске дубликата уже нет, и блокировать кнопки нечем.
            # Флаг при этом выставляется заново только если дубликат снова обнаружен
            # именно в этом запуске (см. блок `if duplicate_exists` ниже).
            # st.session_state.pop("email_duplicate_active", None) # Избыточна

            for row in edited_data:
                app_id = row.get("_app_id")
                if not app_id:
                    continue

                # Находим оригинальную заявку строго по ID
                original_app = next((a for a in applications if a["id"] == app_id), None)
                if not original_app:
                    continue

                original_email = original_app["email"]
                edited_email = row[t["email"]]


                if normalize_email(edited_email) != normalize_email(original_email):

                    # Проверка на валидность формата email
                    if not is_valid_email(edited_email):
                        # Сохраняем структуру данных для кастомного вывода с кликабельными полями
                        st.session_state["current_action_message"] = {
                            "type": "invalid_email",
                            "name": original_app['full_name'],
                            "position": original_app['position_name'],
                            "error_text": t["invalid_email"]
                        }
                        st.session_state["current_action_message_type"] = "error"
                        break # Прерываем цикл, не отправляя запрос на сервер

                    # Проверка на дубликат в этой же должности
                    duplicate_exists = has_email_duplicate(
                        email=edited_email,
                        current_app_id=app_id,
                        applications=all_applications,
                        same_position_only=True,
                        target_position_id=original_app["position_id"],
                    )

                    # if duplicate_exists:
                    #     st.session_state["email_duplicate_active"] = app_id
                    #     show_duplicate_email_notice(
                    #         t["email_duplicate_active"],
                    #         edited_email,
                    #         t["cancel_email_changes"],
                    #         t["email_copied"],
                    #         t["click_email_to_copy"]
                    #     )
                    #     force_ui_reset = True
                    #     break # Выходим из цикла, чтобы не сохранять остальные

                    if duplicate_exists:
                        st.session_state["email_duplicate_email"] = edited_email
                        st.session_state["email_duplicate_show"] = True
                        force_ui_reset = True
                        break

                    st.session_state.pop("email_duplicate_active", None)

                    # Сохраняем в базу
                    try:
                        # 1. Отправляем запрос на сервер
                        api.update_email(app_id, edited_email, original_email)

                        # 2. Если ошибки нет — очищаем кэш и ставим сообщение об успехе
                        load_all_applications.clear()
                        st.session_state["email_updated_message"] = True

                        st.session_state.pop("current_action_message", None)
                        st.session_state.pop("current_action_message_type", None)

                        st.session_state["editor_version"] = st.session_state.get("editor_version", 0) + 1

                        # 3. Принудительно перезапускаем страницу, чтобы обновить таблицу
                        st.rerun()

                    except ApiConflictError as e:
                        if e.code == "EMAIL_CONFLICT":
                            st.session_state["current_action_message"] = {
                                "type": "email_conflict",
                                "name": original_app['full_name'],
                                "position": original_app['position_name'],
                            }
                            st.session_state["current_action_message_type"] = "error"
                        else:
                            st.session_state["email_duplicate_email"] = edited_email
                            st.session_state["email_duplicate_show"] = True
                        force_ui_reset = True
                        break
                    except ApiLockedError:
                        st.session_state["current_action_message"] = t["system_locked_message"]
                        st.session_state["current_action_message_type"] = "error"
                        force_ui_reset = True
                        break
                    except Exception as ex:
                        load_all_applications.clear() # (очищаем кэш при ошибке)
                        st.error(f"Ошибка: {ex}")
                        force_ui_reset = True
                        break

                    # if email_response.status_code == 200:
                    #     load_all_applications.clear() # <-- Очищаем кэш
                    #     email_updated_flag = True

                    # elif email_response.status_code == 409:
                    #     detail = email_response.json().get("detail", t["email_duplicate_active"])
                    #     if "already used for an active application" in detail:
                    #         st.session_state["email_duplicate_email"] = edited_email
                    #         st.session_state["email_duplicate_show"] = True
                    #     else:
                    #         st.error(detail)
                    #     force_ui_reset = True
                    #     break

                    # else:
                    #     detail = email_response.json().get("detail", "")
                    #     st.error(f'{t["email_update_error"]} {detail} (Error code: {email_response.status_code})')
                    #     force_ui_reset = True
                    #     break

            # Если была ошибка (дубликат или сбой) — жестко сбрасываем UI
            if force_ui_reset:
                st.session_state["editor_version"] = (
                    st.session_state.get("editor_version", 0) + 1
                )
                st.rerun()

            # Если успешно сохранили — тоже перезапускаем, чтобы подтянуть чистые данные
            if email_updated_flag:
                st.session_state.pop("current_action_message", None) # <-- Убираем старую ошибку
                st.session_state["email_updated_message"] = True
                st.session_state["editor_version"] = (
                    st.session_state.get("editor_version", 0) + 1
                )
                st.rerun()

            # Показываем отложенное сообщение об успехе
            if st.session_state.pop("email_updated_message", False):
                st.success(t["email_updated"])

            # -------------------------------------------------
            # FIX: single-select.
            # Клик по новой строке автоматически снимает галочку
            # с предыдущей. Никогда не бывает двух отмеченных.
            # -------------------------------------------------
            _checked_ids = [
                row["_app_id"]
                for row in edited_data
                if row.get(t["select"]) and row.get("_app_id") is not None
            ]
            _stored_id = st.session_state.get("selected_row_app_id")

            if len(_checked_ids) == 0:
                _new_id = None
            elif len(_checked_ids) == 1:
                _new_id = _checked_ids[0]
            else:
                # Пользователь кликнул новую строку, старая осталась отмеченной.
                # Оставляем ту, что НЕ совпадает с сохранённой.
                _new_id = next(
                    (i for i in _checked_ids if i != _stored_id),
                    _checked_ids[0]
                )

            if _new_id != _stored_id:
                st.session_state["selected_row_app_id"] = _new_id
                # Меняем ключ виджета, чтобы Streamlit перерисовал таблицу
                # с правильными галочками (без нашего сброса он сохранит
                # старую отмеченную строку визуально).
                st.session_state["editor_version"] = (
                    st.session_state.get("editor_version", 0) + 1
                )
                st.rerun()

            # =========================================
            # Calendar expand/collapse state (default: collapsed)
            # =========================================
            if "calendar_expanded" not in st.session_state:
                st.session_state["calendar_expanded"] = False
            if "calendar_version" not in st.session_state:
                st.session_state["calendar_version"] = 0


            # Определяем локаль
            calendar_locale = "ru" if lang == "ru" else "en"

            # =========================================
            # Find selected rows
            # =========================================
            selected_rows = [
                index
                for index, row
                in enumerate(edited_data)
                if row[t["select"]]
            ]

            # Safe defaults — handlers below always have something to read
            interview_clicked = False
            hire_clicked = False
            reject_clicked = False
            selected_application = None
            selected_application_id = None
            edited_email = None
            email_is_valid = False
            can_process = False
            email_duplicate_for_selected = False
            same_email_hired_app = None    # <-- NEW

            # =========================================
            # Selection state
            # =========================================
            if len(selected_rows) == 0:
                st.info(t["select_one"])

            elif len(selected_rows) > 1:
                st.warning(t["select_only_one"])

            else:
                selected_index = selected_rows[0]
                selected_application = applications[selected_index]
                selected_application_id = selected_application["id"]

                # Блок стирания сооббщения при смене состояния
                if st.session_state.get("last_selected_app_for_hire") != selected_application_id:
                    st.session_state["last_selected_app_for_hire"] = selected_application_id
                    st.session_state["show_hire_warning"] = False
                    st.session_state.pop("pending_hire_app_id", None)

                    # При смене кандидата сбрасываем и same-email warning
                    st.session_state["show_same_email_hire_warning"] = False
                    st.session_state.pop("pending_same_email_app_id", None)
                    st.session_state.pop("pending_same_email_info", None)

                    # Стираем объединенное сообщение при смене кандидата
                    st.session_state.pop("current_action_message", None) # <-- ЗАМЕНА
                    st.session_state.pop("ignore_next_calendar_callback", None)

                # ---------------------------

                # New selection → clear old slot, AUTO-EXPAND calendar
                if st.session_state.get("active_application_id") != selected_application_id:
                    st.session_state["active_application_id"] = selected_application_id
                    st.session_state.pop("booking_start", None)
                    st.session_state.pop("booking_end", None)
                    st.session_state["calendar_expanded"] = True

                edited_email = edited_data[selected_index][t["email"]]
                email_is_valid = is_valid_email(edited_email)

                can_process = selected_application["status"] == "New"

                # FIX 1.3 (robust):
                # Считаем дубликат заново на каждом рендере по актуальным данным.
                # Никаких сохранённых флагов в session_state — только «правда момента».
                # Если редактирование уже откатилось (таблица перерисована с
                # оригинальными email), дубликата не будет → кнопки разблокированы.
                email_duplicate_for_selected = has_email_duplicate(
                    email=edited_email,
                    current_app_id=selected_application_id,
                    applications=all_applications,
                    same_position_only=True,
                    target_position_id=selected_application["position_id"],
                )

                # NEW: тот же email, но Hired на ДРУГОЙ должности
                # (не блокирует кнопки — покажет подтверждение при клике на «Принять»).
                same_email_hired_app = None
                if is_valid_email(edited_email):
                    _norm = normalize_email(edited_email)
                    same_email_hired_app = next(
                        (
                            app for app in all_applications
                            if app["id"] != selected_application_id
                            and app["status"] == "Hired"
                            and normalize_email(app["email"]) == _norm
                        ),
                        None
                    )

                # Needed for Interview button — enabled only if a slot is picked
                slot_selected = bool(
                    st.session_state.get("booking_start")
                    and st.session_state.get("booking_end")
                )

                # -----------------------------------------
                # Action buttons
                # -----------------------------------------
                col1, col2, col3 = st.columns(3)

                with col1:
                    interview_clicked = st.button(
                        t["Interview"],
                        disabled=(
                            not can_process
                            or not email_is_valid
                            or email_duplicate_for_selected
                            or not slot_selected        # <-- NEW: requires a slot
                        )
                    )

                with col2:
                    hire_clicked = st.button(
                        t["hire"],
                        disabled=(
                            not can_process
                            or not email_is_valid
                            or email_duplicate_for_selected
                        )
                    )

                with col3:
                    reject_clicked = st.button(
                        t["reject"],
                        disabled=(
                            not can_process
                            or not email_is_valid
                            or email_duplicate_for_selected
                        )
                    )

                # Предупреждение о занятой позиции — ПРЯМО ПОД КНОПКАМИ.
                # Само сообщение рисуется выше, в блоке «ЕДИНОЕ ОКНО СООБЩЕНИЙ»
                # (красная плашка position_occupied). Здесь — только кнопки,
                # чтобы не дублировать жёлтой полоской st.warning.
                if (
                    st.session_state.get("show_hire_warning")
                    and st.session_state.get("pending_hire_app_id") == selected_application_id
                ):
                    col_yes, col_no = st.columns(2)
                    with col_yes:
                        if st.button(
                            t.get("hire_anyway", "Принять кандидата всё равно"),
                            type="primary"
                        ):
                            st.session_state["force_hire_clicked"] = True
                            st.session_state["show_hire_warning"] = False
                            st.session_state.pop("pending_hire_app_id", None)
                            st.session_state.pop("current_action_message", None)        # ← ДОБАВИТЬ
                            st.session_state.pop("current_action_message_type", None)   # ← ДОБАВИТЬ
                            st.rerun()
                    with col_no:
                        if st.button(t.get("cancel", "Отмена")):
                            st.session_state["show_hire_warning"] = False
                            st.session_state.pop("pending_hire_app_id", None)
                            st.session_state.pop("current_action_message", None)        # ← НОВОЕ
                            st.session_state.pop("current_action_message_type", None)   # ← НОВОЕ
                            st.rerun()

                # NEW: промпт «уже принят на другую должность»
                if (
                    st.session_state.get("show_same_email_hire_warning")
                    and st.session_state.get("pending_same_email_app_id") == selected_application_id
                ):
                    _info = st.session_state.get("pending_same_email_info", {})

                    # 1. Готовим шаблон для HTML-функции: подставляем должности,
                    # но оставляем {email}, чтобы функция сама заменила его на кликабельный
                    _template = t.get(
                        "same_email_hire_prompt",
                        "A candidate with this email {email} is already hired for «{hired_position}». Do you want to hire them again for «{current_position}»?"
                    )
                    _formatted_template = _template.replace(
                        "{hired_position}", _info.get("hired_position", "")
                    ).replace(
                        "{current_position}", _info.get("current_position", "")
                    )

                    # 2. Отрисовываем красивый HTML-блок (как на скриншоте 2)
                    show_duplicate_email_notice(
                        message_template=_formatted_template,
                        email=_info.get("email", ""),
                        cancel_hint="", # В этой функции не используется, но требуется по сигнатуре
                        copied_message=t.get("email_copied", "Скопировано!"),
                        copy_hint=t.get("click_email_to_copy", "Нажмите на email, чтобы скопировать")
                    )

                    # 3. Кнопки под блоком
                    col_yes, col_no = st.columns(2)
                    with col_yes:
                        if st.button(
                            t.get("hire_anyway", "Принять кандидата всё равно"),
                            type="primary",
                            key="same_email_hire_anyway",
                        ):
                            st.session_state["force_hire_clicked"] = True
                            st.session_state["show_same_email_hire_warning"] = False
                            st.session_state.pop("pending_same_email_app_id", None)
                            st.session_state.pop("pending_same_email_info", None)
                            st.session_state.pop("current_action_message", None)        # ← ДОБАВИТЬ
                            st.session_state.pop("current_action_message_type", None)   # ← ДОБАВИТЬ
                            st.rerun()
                    with col_no:
                        if st.button(
                            t.get("cancel", "Отмена"),
                            key="same_email_hire_cancel",
                        ):
                            st.session_state["show_same_email_hire_warning"] = False
                            st.session_state.pop("pending_same_email_app_id", None)
                            st.session_state.pop("pending_same_email_info", None)
                            st.rerun()

            # =========================================
            # ЕДИНОЕ ОКНО СООБЩЕНИЙ (Успех / Ошибки)
            # =========================================

            if st.session_state.pop("application_hired_message", False):
                st.session_state["current_action_message"] = {"type": "success", "key": "application_hired"}
                st.session_state["current_action_message_type"] = "success"
            if st.session_state.pop("application_rejected_message", False):
                st.session_state["current_action_message"] = {"type": "success", "key": "application_rejected"}
                st.session_state["current_action_message_type"] = "success"
            if st.session_state.pop("interview_ready_message", False):
                st.session_state["current_action_message"] = {"type": "success", "key": "interview_ready"}
                st.session_state["current_action_message_type"] = "success"
            if st.session_state.pop("booking_cancelled_message", False):
                st.session_state["current_action_message"] = {"type": "success", "key": "booking_cancelled"}
                st.session_state["current_action_message_type"] = "success"

            if st.session_state.get("current_action_message"):
                _msg_type = st.session_state.get("current_action_message_type", "success")
                _msg_text = st.session_state["current_action_message"]

                if _msg_type == "success":
                    if isinstance(_msg_text, dict) and _msg_text.get("type") == "success":
                        st.success(t.get(_msg_text["key"], "Done"))
                    else:
                        st.success(_msg_text)

                elif _msg_type == "error":
                    # ---------- красная: invalid_email / email_conflict (как было) ----------
                    if isinstance(_msg_text, dict) and _msg_text.get("type") in ["invalid_email", "email_conflict"]:
                        _name = _msg_text["name"]
                        _pos = _msg_text["position"]

                        if _msg_text.get("type") == "email_conflict":
                            _err = t["email_conflict_message"]
                        else:
                            _err = t["invalid_email"]

                        _tpl = t.get("invalid_email_for_candidate", "For {name} ({position}) {error_text}")
                        _hint = t.get("click_value_to_copy", "Click value to copy")

                        _html_msg = _tpl.replace(
                            "{name}",
                            f'<span class="copy-txt" data-copy="{html.escape(_name)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_name)}</span>'
                        ).replace(
                            "{position}",
                            f'<span class="copy-txt" data-copy="{html.escape(_pos)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_pos)}</span>'
                        ).replace(
                            "{error_text}",
                            html.escape(_err)
                        )

                        _html = f"""
                        <div style="background-color: #ffebee; color: #c62828; padding: 0.9rem 1rem; border-radius: 0.5rem; border: 1px solid #ef9a9a; font-family: 'Source Sans Pro', sans-serif; font-size: 16px; line-height: 1.5;">
                            <div style="margin-bottom: 0.4rem;">{_html_msg}</div>
                            <div style="font-style: italic; opacity: 0.75; font-size: 14px;">{html.escape(_hint)}</div>
                        </div>
                        <script>
                            document.querySelectorAll('.copy-txt').forEach(function(el) {{
                                el.addEventListener('click', function() {{
                                    navigator.clipboard.writeText(this.getAttribute('data-copy'));
                                }});
                            }});
                        </script>
                        """
                        components.html(_html, height=110)

                    # ---------- НОВОЕ красное: позиция занята (фронт-проверка) ----------
                    elif isinstance(_msg_text, dict) and _msg_text.get("type") == "position_occupied":
                        _name = _msg_text["name"]
                        _pos = _msg_text["position"]
                        _hint = t.get("click_value_to_copy", "Click value to copy")
                        _text = t["position_occupied_warning"]   # ← используем существующий ключ

                        _html = f"""
                        <div style="background-color: #ffebee; color: #c62828; padding: 0.9rem 1rem; border-radius: 0.5rem; border: 1px solid #ef9a9a; font-family: 'Source Sans Pro', sans-serif; font-size: 16px; line-height: 1.5;">
                            <div style="margin-bottom: 0.4rem;">
                                <span style="font-weight: 700;"> </span> {_text}
                            </div>
                            <div style="font-size: 14px; opacity: 0.85;">
                                <span class="copy-txt" data-copy="{html.escape(_name)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_name)}</span>
                                —
                                <span class="copy-txt" data-copy="{html.escape(_pos)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_pos)}</span>
                            </div>
                        </div>
                        <script>
                            document.querySelectorAll('.copy-txt').forEach(function(el) {{
                                el.addEventListener('click', function() {{
                                    navigator.clipboard.writeText(this.getAttribute('data-copy'));
                                }});
                            }});
                        </script>
                        """
                        components.html(_html, height=110)

                    # ---------- всё остальное — обычный st.error ----------
                    else:
                        st.error(_msg_text)

                elif _msg_type == "warning" and isinstance(_msg_text, dict) and _msg_text.get("type") == "position_occupied":
                    # ---------- жёлтая fallback: раньше сюда попадала и фронт-, и сервер-проверка ----------
                    # По новой логике сюда практически не попадаем — оставлено для совместимости.
                    _name = _msg_text["name"]
                    _pos = _msg_text["position"]
                    _hint = t.get("click_value_to_copy", "Click value to copy")

                    _html = f"""
                    <div style="background-color: #fff3cd; color: #664d03; padding: 0.9rem 1rem; border-radius: 0.5rem; border: 1px solid #ffe69c; font-family: 'Source Sans Pro', sans-serif; font-size: 16px; line-height: 1.5;">
                        <div style="margin-bottom: 0.4rem;">
                            {t["position_occupied_conflict"]}
                        </div>
                        <div style="font-size: 14px; opacity: 0.85;">
                            <span class="copy-txt" data-copy="{html.escape(_name)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_name)}</span>
                            —
                            <span class="copy-txt" data-copy="{html.escape(_pos)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_pos)}</span>
                        </div>
                    </div>
                    <script>
                        document.querySelectorAll('.copy-txt').forEach(function(el) {{
                            el.addEventListener('click', function() {{
                                navigator.clipboard.writeText(this.getAttribute('data-copy'));
                            }});
                        }});
                    </script>
                    """
                    components.html(_html, height=110)

                # ---------- НОВОЕ жёлтое: гонка (сервер-проверка) ----------
                elif _msg_type == "warning" and isinstance(_msg_text, dict) and _msg_text.get("type") == "position_race_condition":
                    _name = _msg_text["name"]
                    _pos = _msg_text["position"]
                    _hint = t.get("click_value_to_copy", "Click value to copy")

                    _html = f"""
                    <div style="background-color: #fff3cd; color: #664d03; padding: 0.9rem 1rem; border-radius: 0.5rem; border: 1px solid #ffe69c; font-family: 'Source Sans Pro', sans-serif; font-size: 16px; line-height: 1.5;">
                        <div style="margin-bottom: 0.4rem;">
                            {t["position_occupied_conflict"]}
                        </div>
                        <div style="font-size: 14px; opacity: 0.85;">
                            <span class="copy-txt" data-copy="{html.escape(_name)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_name)}</span>
                            —
                            <span class="copy-txt" data-copy="{html.escape(_pos)}" style="color: #0d6efd; text-decoration: underline; cursor: pointer; font-weight: 600;" title="{html.escape(_hint)}">{html.escape(_pos)}</span>
                        </div>
                    </div>
                    <script>
                        document.querySelectorAll('.copy-txt').forEach(function(el) {{
                            el.addEventListener('click', function() {{
                                navigator.clipboard.writeText(this.getAttribute('data-copy'));
                            }});
                        }});
                    </script>
                    """
                    components.html(_html, height=110)

            # =========================================
            # Промпт «Отменить брони кандидата»
            # =========================================
            # FIX: перенесено сюда из конца try:, чтобы пользователь видел
            # его сразу под кнопками, а не под календарём.
            # Срабатывает после найма ИЛИ отклонения, если у кандидата
            # были будущие брони.
            if "bookings_to_cancel" in st.session_state:
                prompt_info = st.session_state["bookings_to_cancel"]
                candidate_name = prompt_info["name"]
                bookings_list = prompt_info["bookings"]

                tz_offset = st.session_state.get("user_tz_offset", 0.0)

                # 1. Собираем все интервалы в локальном времени и сортируем их
                intervals = []
                for b in bookings_list:
                    try:
                        s = datetime.fromisoformat(
                            b["start"].replace("Z", "+00:00")
                        ).replace(tzinfo=None) + timedelta(hours=tz_offset)
                        e = datetime.fromisoformat(
                            b["end"].replace("Z", "+00:00")
                        ).replace(tzinfo=None) + timedelta(hours=tz_offset)
                        intervals.append([s, e])
                    except Exception:
                        pass

                intervals.sort(key=lambda x: x[0])

                # 2. Объединяем последовательные слоты (только в один день)
                merged_intervals = []
                for current in intervals:
                    if not merged_intervals:
                        merged_intervals.append(current)
                    else:
                        last = merged_intervals[-1]
                        is_same_day = current[0].date() == last[1].date()
                        is_consecutive = current[0] <= last[1]
                        if is_same_day and is_consecutive:
                            last[1] = max(last[1], current[1])
                        else:
                            merged_intervals.append(current)

                # 3. Форматируем объединенные интервалы в красивую строку
                formatted_times = []
                for s, e in merged_intervals:
                    if s.date() == e.date():
                        formatted_times.append(
                            f"{s.strftime('%H:%M')} → {e.strftime('%H:%M %d.%m.%Y')}"
                        )
                    else:
                        formatted_times.append(
                            f"{s.strftime('%H:%M %d.%m.%Y')} → {e.strftime('%H:%M %d.%m.%Y')}"
                        )

                time_str = ", ".join(formatted_times)

                # Само уведомление
                st.warning(
                    f"⚠️ **{candidate_name}** {t['has_booking_at']} "
                    f"**{time_str}**. {t['cancellation_ask']}"
                )

                # Функции-коллбеки для кнопок
                def _cancel_all_bookings():
                    for b in bookings_list:
                        try:
                            requests.post(
                                f"{API_URL}/api/interviews/{b['booking_uid']}/cancel",
                                headers=HEADERS,
                                timeout=10
                            )
                        except Exception:
                            pass  # одна упавшая бронь не должна блокировать остальные

                    # Сбрасываем кэш, иначе календарь нарисует уже отменённые брони
                    load_booked_slots.clear()
                    load_all_applications.clear()

                    del st.session_state["bookings_to_cancel"]
                    st.session_state["calendar_version"] += 1
                    st.session_state["hired_cancelled_msg"] = True

                def _dismiss_booking_prompt():
                    del st.session_state["bookings_to_cancel"]

                col_btn, col_empty = st.columns([1, 1])
                with col_btn:
                    st.button(
                        t.get("cancel_booking_for_reason", "Cancel booking for candidate"),
                        type="primary",
                        on_click=_cancel_all_bookings
                    )
                with col_empty:
                    st.button(
                        t.get("dismiss", "Dismiss"),
                        on_click=_dismiss_booking_prompt
                    )

            # Показываем сообщение об успешной отмене
            if st.session_state.pop("hired_cancelled_msg", False):
                st.success(t["bookings_cancelled_successfully"])

            render_calendar(t, API_URL, HEADERS, all_applications, calendar_locale, load_all_applications, load_booked_slots, _handle_stale_data_or_lock)


            # =========================================
            # Handlers — only fire when their button was clicked
            # (buttons only render when one app is selected)
            # =========================================

            # ----- Interview -----
            if interview_clicked:
                booking_start = st.session_state.get("booking_start")
                booking_end = st.session_state.get("booking_end")

                if not booking_start or not booking_end:
                    if st.session_state.get("calendar_expanded", False):
                        st.error(t["select_slot_first"])
                else:
                    interview_payload = {
                        "application_id": selected_application_id,
                        "email": edited_email,
                        "full_name": selected_application["full_name"],
                        "booking_start": booking_start,
                        "booking_end": booking_end,
                        "support_email": support_email,
                        "timezone": st.session_state.get("user_tz_name", "UTC"),
                        "language": lang
                    }

                    try:
                        resp = requests.post(
                            f"{API_URL}/api/interviews",
                            json=interview_payload,
                            headers=HEADERS,  # <--- ДОБАВИТЬ
                            timeout=15,
                        )
                    except requests.RequestException as e:
                        st.session_state["current_action_message"] = f"{t['request_failed']}: {e}"
                        st.session_state["current_action_message_type"] = "error"
                        st.rerun()

                    if resp.status_code not in (200, 201):
                        try:
                            detail = resp.json().get("detail", "")
                        except Exception:
                            detail = resp.text[:300]

                        detail_lower = str(detail).lower()

                        if resp.status_code == 409:
                            st.session_state["current_action_message"] = t["slot_unavailable"]
                        elif resp.status_code == 400 and "past" in detail_lower:
                            st.session_state["current_action_message"] = t["slot_in_past"]
                        elif resp.status_code == 503:
                            st.session_state["current_action_message"] = t["system_locked_message"]
                            _handle_stale_data_or_lock()
                        elif resp.status_code == 404:
                            st.session_state["current_action_message"] = t["application_not_found"]
                            _handle_stale_data_or_lock()
                        else:
                            st.session_state["current_action_message"] = detail or f"Error {resp.status_code}"

                        st.session_state["current_action_message_type"] = "error"
                        st.rerun()

                    result = resp.json()
                    load_booked_slots.clear()
                    load_all_applications.clear()
                    st.session_state["interview_booking_uid"] = result.get("booking_uid", "")
                    st.session_state.pop("booking_start", None)
                    st.session_state.pop("booking_end", None)
                    st.session_state["interview_ready_message"] = True
                    st.session_state["calendar_version"] += 1
                    st.rerun()

            # ----- Reject -----
            if reject_clicked:
                try:
                    api.update_status(
                        app_id=selected_application_id,
                        status="Canceled",
                        email=edited_email,
                        support_email=support_email,
                        force=False
                    )
                    load_all_applications.clear()
                    load_positions.clear()
                    st.session_state["application_rejected_message"] = True
                    _schedule_bookings_cancel_prompt(selected_application_id, selected_application["full_name"])
                    st.rerun()
                except ApiConflictError as e:
                    st.session_state["current_action_message"] = e.detail
                    st.session_state["current_action_message_type"] = "error"
                    st.rerun()
                except ApiLockedError:
                    st.session_state["current_action_message"] = t["system_locked_message"]
                    st.session_state["current_action_message_type"] = "error"
                    st.rerun()
                except Exception as e:
                    st.session_state["current_action_message"] = f"{t['request_failed']}: {e}"
                    st.session_state["current_action_message_type"] = "error"
                    st.rerun()

            # ----- Hire -----
            if hire_clicked or st.session_state.get("force_hire_clicked"):
                force_hire = st.session_state.pop("force_hire_clicked", False)

                if not force_hire:
                    # Проверка 1: позиция занята?
                    is_free = True
                    try:
                        positions_list = load_positions(API_URL)
                        pos = next((p for p in positions_list if p["id"] == selected_application["position_id"]), None)
                        if pos:
                            is_free = pos["is_free"]
                    except Exception:
                        pass

                    if not is_free:
                        st.session_state["pending_hire_app_id"] = selected_application_id
                        st.session_state["show_hire_warning"] = True

                        # Сохраняем данные для плашки, чтобы она переводилась
                        st.session_state["current_action_message"] = {
                            "type": "position_occupied",
                            "name": selected_application["full_name"],
                            "position": selected_application["position_name"],
                        }
                        st.session_state["current_action_message_type"] = "error"   # КРАСНОЕ сообщение
                        st.rerun()

                    # Проверка 2: тот же email уже нанят на другую должность?
                    if same_email_hired_app is not None:
                        st.session_state["pending_same_email_app_id"] = selected_application_id
                        st.session_state["pending_same_email_info"] = {
                            "email": same_email_hired_app["email"],
                            "hired_position": same_email_hired_app["position_name"],
                            "current_position": selected_application["position_name"],
                        }
                        st.session_state["show_same_email_hire_warning"] = True
                        st.rerun()

                # Сам процесс найма
                try:
                    with st.spinner(t.get("in_progress", "Please wait...")):
                        api.update_status(
                            app_id=selected_application_id,
                            status="Hired",
                            email=edited_email,
                            support_email=support_email,
                            force=force_hire
                        )
                    load_all_applications.clear()
                    load_positions.clear()
                    st.session_state["application_hired_message"] = True
                    _schedule_bookings_cancel_prompt(selected_application_id, selected_application["full_name"])
                    st.rerun()
                except ApiConflictError as e:
                    if e.code == "POSITION_OCCUPIED":
                        if force_hire:
                            # Пользователь уже нажал "Принять всё равно", но сервер всё равно отказал.
                            # Это не race — это неожиданный отказ сервера. Красная ошибка, без кнопок.
                            st.session_state["current_action_message"] = (
                                e.detail or t["position_occupied_warning"]
                            )
                            st.session_state["current_action_message_type"] = "error"
                        else:
                            # ГОНКА: фронт считал позицию свободной, а другой HR успел первым.
                            # Жёлтая плашка без кнопок; сбрасываем кэш позиций, чтобы
                            # следующий клик уже увидел is_free=False и ушёл в красный сценарий.
                            load_positions.clear()
                            st.session_state["current_action_message"] = {
                                "type": "position_race_condition",
                                "name": selected_application["full_name"],
                                "position": selected_application["position_name"],
                            }
                            st.session_state["current_action_message_type"] = "warning"
                    else:
                        st.session_state["current_action_message"] = e.detail
                        st.session_state["current_action_message_type"] = "error"
                    st.rerun()
                except ApiLockedError:
                    st.session_state["current_action_message"] = t["system_locked_message"]
                    st.session_state["current_action_message_type"] = "error"
                    st.rerun()
                except Exception as e:
                    st.session_state["current_action_message"] = f"{t['request_failed']}: {e}"
                    st.session_state["current_action_message_type"] = "error"
                    st.rerun()

    except requests.RequestException as e:

        st.error(
            f'{t["request_failed"]}: {e}'
        )

    render_selected_interview_summary(t)
    # -----------------------------------------------------
    # Support Email
    # -----------------------------------------------------

    support_email = st.text_input(
        t["support_email"],
        key="support_email"
    )

    render_positions_and_demo_controls(t, API_URL, api, load_positions)
