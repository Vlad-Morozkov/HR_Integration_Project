"""Contract checks for the candidate screen through Streamlit's widget runner."""
from copy import deepcopy
from datetime import date
from pathlib import Path

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest


POSITION = {
    "id": "d40702a0-b593-44ae-ac3f-c1c779ac2b9f",
    "pos_name": "HR Manager",
    "is_free": True,
}
DEMO = {
    "full_name": "Sample Candidate",
    "email": "candidate@example.test",
    "educ": "College",
    "experience": "3 years",
    "birth_date": "1991-02-13",
    "position_id": "HR Manager",
}


class Response:
    def __init__(self, value, code=200):
        self.value = value
        self.status_code = code

    def json(self):
        return deepcopy(self.value)

    def raise_for_status(self):
        assert self.status_code < 400


@pytest.fixture
def candidate(monkeypatch):
    st.cache_data.clear()
    submissions = []

    def get(url, *args, **kwargs):
        path = url.removeprefix("http://127.0.0.1:41201")
        if path.startswith("/api/demo-application"):
            return Response(DEMO)
        return Response({
            "/api/positions": [POSITION],
            "/api/applications": [],
            "/api/interviews/booked-slots": [],
        }[path])

    def post(url, *, json, **kwargs):
        assert url == "http://127.0.0.1:41201/api/applications"
        submissions.append(json)
        return Response({}, 201)

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "frontend.py")
    app.secrets.update({"API_URL": "http://127.0.0.1:41201", "INTERNAL_API_KEY": "fixture-only"})
    app.run()
    yield app, submissions
    st.cache_data.clear()


def button(app, label):
    return next(x for x in app.button if x.label == label)


def test_candidate_layout_keeps_widget_and_section_order(candidate):
    app, _ = candidate
    assert not app.exception
    visible = [
        x.label if hasattr(x, "label") else x.value
        for x in app
        if x.type in {"title", "radio", "header", "button", "text_input", "selectbox", "date_input", "subheader"}
    ]
    assert visible == [
        "Language", "HR Hiring System", "Select mode", "Candidate",
        "Fill with test data", "Clear fields", "Position", "Full Name",
        "Email", "Education", "Experience", "Birth Date", "Submit Application", "My Bookings", "Refresh",
    ]


def test_fill_clear_edit_and_submit(candidate):
    app, submissions = candidate
    button(app, "Fill with test data").click().run()
    assert app.text_input[0].value == DEMO["full_name"]
    assert app.date_input[0].value == date(1991, 2, 13)
    button(app, "Clear fields").click().run()
    assert app.text_input[0].value == ""
    button(app, "Fill with test data").click().run()
    app.date_input[0].set_value(date(1990, 1, 1)).run()
    button(app, "Submit Application").click().run()
    assert not app.exception
    assert [element.value for element in app.success] == ["Data submitted successfully."]
    assert app.text_input[0].value == ""
    assert app.text_input[1].value == ""
    assert submissions == [{
        "position_id": POSITION["id"],
        "educ": DEMO["educ"],
        "experience": DEMO["experience"],
        "full_name": DEMO["full_name"],
        "email": DEMO["email"],
        "birth_date": "1990-01-01",
    }]


def test_untouched_birth_date_does_not_send(candidate):
    app, submissions = candidate
    button(app, "Submit Application").click().run()
    assert not submissions
    assert button(app, "Submit Application").disabled
