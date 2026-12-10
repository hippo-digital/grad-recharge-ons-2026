"""Rendering and structural accessibility checks for the survey status pages.

These are automated structural checks only. They do not replace a manual
review with a screen reader, keyboard-only navigation or a colour-contrast tool.
"""

from html.parser import HTMLParser

import pytest
from flask import render_template

from survey.survey_integration import sign_in_required_response, status_response
from survey.survey_state import SurveyOutcome

PAGES = [
    (
        "already_completed.html",
        SurveyOutcome.COMPLETED,
        200,
        "Already completed",
        "You have already submitted this survey. Your answers cannot be changed.",
    ),
    (
        "survey_closed.html",
        SurveyOutcome.CLOSED,
        403,
        "Survey closed",
        "This survey is currently closed. You cannot submit your answers at this time.",
    ),
    (
        "service_unavailable.html",
        SurveyOutcome.STORAGE_FAILURE,
        503,
        "Service temporarily unavailable",
        "we could not confirm that they were received. Do not assume they were saved.",
    ),
]


class PageStructure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.html_lang = None
        self.title = ""
        self.ids: set[str] = set()
        self.skip_link_targets: list[str] = []
        self.main_count = 0
        self.headings_in_main: list[tuple[str, str]] = []
        self.main_text = ""
        self.controls: list[str] = []
        self.images_without_alt: list[dict] = []
        self._in_title = False
        self._in_main = 0
        self._heading: str | None = None
        self._heading_text = ""
        self._svg_depth = 0

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.ids.add(attributes["id"])
        if tag == "html":
            self.html_lang = attributes.get("lang")
        elif tag == "svg":
            self._svg_depth += 1
        elif tag == "title" and not self._svg_depth:
            self._in_title = True
        elif tag == "main":
            self.main_count += 1
            self._in_main += 1
        elif tag == "a" and "ons-skip-to-content" in attributes.get("class", ""):
            self.skip_link_targets.append(attributes.get("href", ""))
        elif tag in ("form", "input", "textarea", "select", "button"):
            self.controls.append(tag)
        elif tag == "img" and "alt" not in attributes:
            self.images_without_alt.append(attributes)
        if self._in_main and tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._heading = tag
            self._heading_text = ""

    def handle_endtag(self, tag):
        if tag == "svg":
            self._svg_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif tag == "main":
            self._in_main -= 1
        elif tag == self._heading:
            self.headings_in_main.append((tag, self._heading_text.strip()))
            self._heading = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_main:
            self.main_text += data
        if self._heading:
            self._heading_text += data


def parse(page: str) -> PageStructure:
    structure = PageStructure()
    structure.feed(page)
    return structure


def normalise(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize(("template", "outcome", "code", "heading", "message"), PAGES)
def test_status_page_served_with_status_code_and_no_store(
    app, template, outcome, code, heading, message
):
    with app.test_request_context():
        response = status_response(outcome)

    assert response.status_code == code
    assert response.mimetype == "text/html"
    assert response.headers["Cache-Control"] == "no-store"
    page = response.get_data(as_text=True)
    assert f"<h1>{heading}</h1>" in page
    assert message in normalise(page)


@pytest.mark.parametrize(("template", "outcome", "code", "heading", "message"), PAGES)
def test_status_page_accessibility_structure(
    app, template, outcome, code, heading, message
):
    with app.test_request_context():
        structure = parse(render_template(template))

    assert structure.html_lang == "en"
    assert normalise(structure.title) == f"{heading} - ONS Well-being Survey"
    assert structure.main_count == 1
    assert "main-content" in structure.ids
    assert structure.skip_link_targets == ["#main-content"]
    assert structure.headings_in_main == [("h1", heading)]
    assert structure.images_without_alt == []


@pytest.mark.parametrize(("template", "outcome", "code", "heading", "message"), PAGES)
def test_status_page_message_is_announced_and_offers_no_submission(
    app, template, outcome, code, heading, message
):
    with app.test_request_context():
        page = render_template(template)
    structure = parse(page)

    # The ONS info panel gives screen-reader users a visually hidden prefix.
    assert "Important information:" in normalise(structure.main_text)
    assert message in normalise(structure.main_text)
    assert structure.controls == []


def test_sign_in_required_page(app):
    with app.test_request_context():
        response = sign_in_required_response()
    structure = parse(response.get_data(as_text=True))

    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"
    assert normalise(structure.title) == "Sign in required - ONS Well-being Survey"
    assert structure.main_count == 1
    assert structure.headings_in_main == [("h1", "Sign in required")]
    assert "Important information:" in normalise(structure.main_text)
    assert structure.controls == []
