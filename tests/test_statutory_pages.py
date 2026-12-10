"""Accessibility statement, privacy notice and cookie information pages.

Checks that anyone can read them without signing in, that they use the ONS
layout, that every page links to them from the footer, and that reading them
never changes a participant's session or unsubmitted answers.

Fictional participants and in-memory doubles only; no database is used.
Browser checks (screen sizes, keyboard, contrast, zoom) are recorded
separately; see docs/statutory-content.md.
"""

import re
import secrets
from types import SimpleNamespace

import pytest

from survey import create_app
from survey.survey_state import SurveyOutcome, SurveyStateService
from tests.conftest import FakeStore
from tests.journey_doubles import (
    PARTICIPANT_A,
    SURVEY_ID,
    InMemoryDraftStore,
    SessionBoundIdentity,
)
from tests.test_status_pages import normalise, parse

STATUTORY_PAGES = {
    "/accessibility-statement": "Accessibility statement",
    "/privacy-notice": "Privacy notice",
    "/cookies": "Cookies",
}
# Each page is linked from the footer with its page title as the link text.
FOOTER_LINKS = STATUTORY_PAGES
SERVICE_NAME = "ONS Well-being Survey"
TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')
FOOTER = re.compile(r"<footer\b.*?</footer>", re.S)
LINK = re.compile(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
HEADING_LEVEL = re.compile(r"h([1-6])")


@pytest.fixture
def journey():
    return SimpleNamespace(
        store=FakeStore(), drafts=InMemoryDraftStore(), identity=SessionBoundIdentity()
    )


def make_app(journey, **config):
    settings = {
        "TESTING": True,
        "SECRET_KEY": secrets.token_hex(32),
        "SURVEY_ID": SURVEY_ID,
    }
    settings.update(config)
    return create_app(
        settings,
        survey_service=SurveyStateService(journey.store),
        draft_store=journey.drafts,
        identity=journey.identity,
    )


@pytest.fixture
def journey_app(journey):
    return make_app(journey)


@pytest.fixture
def participant(journey_app, journey):
    client = journey_app.test_client()
    journey.identity.sign_in_for_test(client, PARTICIPANT_A)
    return client


def token_from(response):
    match = TOKEN.search(response.get_data(as_text=True))
    assert match, "the page has no form token"
    return match.group(1)


def answer(client, number, value):
    url = f"/questions/{number}"
    data = {"csrf_token": token_from(client.get(url)), "answer": value}
    response = client.post(url, data=data)
    assert response.status_code == 302
    return response


def footer_links(page: str) -> dict[str, str]:
    footers = FOOTER.findall(page)
    assert len(footers) == 1, "expected exactly one footer"
    return {
        href: normalise(re.sub(r"<[^>]+>", "", text))
        for href, text in LINK.findall(footers[0])
    }


def session_cookie(client):
    cookie = client.get_cookie("session")
    return cookie.value if cookie else None


# Availability without signing in


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_page_is_available_without_any_configuration(client, url):
    # The default app has no secret key, survey ID or storage at all.
    response = client.get(url)

    assert response.status_code == 200
    assert response.mimetype == "text/html"


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_page_is_available_when_nobody_is_signed_in(journey_app, url):
    response = journey_app.test_client().get(url)

    assert response.status_code == 200
    assert "data-sign-out-link" not in response.get_data(as_text=True)


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_page_does_not_need_survey_or_draft_storage(journey, url):
    class BrokenStore(FakeStore):
        def is_open(self, survey_id):
            raise AssertionError("survey storage must not be used")

        is_completed = is_open

    journey.store = BrokenStore()
    journey.drafts.fail = True
    client = make_app(journey).test_client()
    journey.identity.sign_in_for_test(client, PARTICIPANT_A)

    assert client.get(url).status_code == 200


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_page_is_available_when_the_identity_provider_fails(journey, url):
    class BrokenIdentity(SessionBoundIdentity):
        def current_participant_id(self):
            raise RuntimeError("identity provider down")

    journey.identity = BrokenIdentity()
    response = make_app(journey).test_client().get(url)

    assert response.status_code == 200
    assert "data-sign-out-link" not in response.get_data(as_text=True)


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_page_only_accepts_get(client, url):
    assert client.post(url).status_code == 405


# Layout and structure


@pytest.mark.parametrize(("url", "title"), STATUTORY_PAGES.items())
def test_page_uses_the_ons_layout(client, url, title):
    page = client.get(url).get_data(as_text=True)
    structure = parse(page)

    assert 'class="ons-header' in page
    assert 'class="ons-footer' in page
    assert "cdn.ons.gov.uk/sdc/design-system/" in page
    assert structure.html_lang == "en"
    assert normalise(structure.title) == f"{title} - {SERVICE_NAME}"
    assert structure.main_count == 1
    assert structure.skip_link_targets == ["#main-content"]
    assert "main-content" in structure.ids


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_page_headings_start_at_one_h1_and_skip_no_level(client, url):
    structure = parse(client.get(url).get_data(as_text=True))
    levels = [
        int(HEADING_LEVEL.fullmatch(tag)[1]) for tag, _ in structure.headings_in_main
    ]

    assert levels[0] == 1
    assert levels.count(1) == 1
    for previous, current in zip(levels, levels[1:]):
        assert current <= previous + 1, structure.headings_in_main
    assert all(text for _, text in structure.headings_in_main)


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_page_says_it_is_an_unapproved_prototype(client, url):
    text = normalise(parse(client.get(url).get_data(as_text=True)).main_text)

    assert "This is a training prototype, not a live ONS service." in text
    assert "It has not been reviewed or approved" in text
    assert "Not yet agreed:" in text


# Content guards: no invented decisions or unverified claims


def test_accessibility_statement_states_no_compliance_status(client):
    text = normalise(
        parse(client.get("/accessibility-statement").get_data(as_text=True)).main_text
    )

    assert "does not have a compliance status yet" in text
    for claim in ("is fully compliant", "is partially compliant", "is not compliant"):
        assert claim not in text
    assert "WCAG 2.2 AA" in text
    assert "Equality Advisory and Support Service" in text


def test_privacy_notice_leaves_unagreed_decisions_open(client):
    text = normalise(
        parse(client.get("/privacy-notice").get_data(as_text=True)).main_text
    )

    for decision in (
        "the name and contact details of the organisation responsible",
        "the lawful basis for using your information",
        "how long we keep your answers",
        "who else can see your information",
    ):
        assert f"Not yet agreed: {decision}" in text
    assert "IP address" in text
    assert "cdn.ons.gov.uk" in text
    assert "Information Commissioner’s Office" in text


def test_cookies_page_lists_the_cookies_found_including_the_cdn_cookie(client):
    page = client.get("/cookies").get_data(as_text=True)
    text = normalise(parse(page).main_text)

    assert "session" in text
    assert "__cf_bm" in text
    assert "Cloudflare" in text
    assert (
        "Not yet agreed: whether the cookie set by the CDN is strictly necessary"
        in text
    )
    for claim in (
        "only essential cookies",
        "only uses essential",
        "only strictly necessary",
    ):
        assert claim not in text.lower()


def test_cookie_tables_have_headers_and_labels_for_small_screens(client):
    page = client.get("/cookies").get_data(as_text=True)

    assert page.count('class="ons-table__header ') == 8
    assert page.count("ons-table--responsive") == 2
    for label in ("Name", "Set by", "Purpose", "Expires"):
        assert page.count(f'data-th="{label}"') == 2
    assert page.count("<caption") == 2
    # Each table's scrollable region is a landmark, so it needs its own name.
    assert 'aria-label="Cookies set by the ONS Well-being Survey prototype"' in page
    assert 'aria-label="Cookies set by the ONS content delivery network"' in page


# Footer navigation on every page


@pytest.mark.parametrize("url", ["/", *STATUTORY_PAGES])
def test_footer_links_to_every_statutory_page(client, url):
    links = footer_links(client.get(url).get_data(as_text=True))

    for href, text in FOOTER_LINKS.items():
        assert links.get(href) == text


@pytest.mark.parametrize(
    "url", ["/questions/1", "/check-answers", "/sign-out", *STATUTORY_PAGES]
)
def test_footer_links_on_signed_in_pages(participant, url):
    if url == "/check-answers":
        for number, value in enumerate((7, 8, 6, 3), start=1):
            answer(participant, number, value)
    response = participant.get(url)

    assert response.status_code == 200
    links = footer_links(response.get_data(as_text=True))
    for href, text in FOOTER_LINKS.items():
        assert links.get(href) == text


@pytest.mark.parametrize(
    ("setup", "url", "code"),
    [
        ("signed_out", "/questions/1", 401),
        ("no_survey_id", "/questions/1", 503),
        ("closed", "/questions/1", 403),
        ("completed", "/questions/1", 200),
        ("completed", "/confirmation", 200),
    ],
)
def test_footer_links_on_status_and_error_pages(journey, setup, url, code):
    config = {"SURVEY_ID": None} if setup == "no_survey_id" else {}
    client = make_app(journey, **config).test_client()
    if setup != "signed_out":
        journey.identity.sign_in_for_test(client, PARTICIPANT_A)
    if setup == "closed":
        journey.store.open = False
    if setup == "completed":
        journey.store.submissions[(SURVEY_ID, PARTICIPANT_A)] = {"anxiety": 3}

    response = client.get(url)

    assert response.status_code == code
    links = footer_links(response.get_data(as_text=True))
    assert set(FOOTER_LINKS) <= set(links)


def test_footer_links_on_the_signed_out_page(participant):
    token = token_from(participant.get("/sign-out"))
    participant.post("/sign-out", data={"csrf_token": token})
    response = participant.get("/signed-out")

    assert response.status_code == 200
    assert set(FOOTER_LINKS) <= set(footer_links(response.get_data(as_text=True)))


# The existing sign-out control is unchanged


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_signed_in_participant_sees_exactly_one_sign_out_control(participant, url):
    page = participant.get(url).get_data(as_text=True)
    footer = FOOTER.search(page).group(0)

    assert page.count("data-sign-out-link") == 1
    assert "ons-footer__button-container" not in footer
    assert "/sign-out" not in footer
    assert re.search(r'<a[^>]*href="/sign-out"[^>]*>(?:(?!</a>).)*Sign out', page, re.S)


# Reading the pages never changes the session or the draft answers


def test_reading_the_pages_keeps_the_session_and_draft_answers(journey, participant):
    answer(participant, 1, 7)
    answer(participant, 2, 8)
    token = token_from(participant.get("/questions/3"))
    cookie_before = session_cookie(participant)
    drafts_before = journey.drafts.get_answers(SURVEY_ID, PARTICIPANT_A)
    sessions_before = dict(journey.identity.active)

    for url in STATUTORY_PAGES:
        response = participant.get(url)
        assert response.status_code == 200
        assert "Set-Cookie" not in response.headers, url
        assert "Clear-Site-Data" not in response.headers, url
        assert session_cookie(participant) == cookie_before

    assert journey.drafts.get_answers(SURVEY_ID, PARTICIPANT_A) == drafts_before
    assert drafts_before == {"life_satisfaction": 7, "worthwhile": 8}
    assert journey.identity.active == sessions_before

    # The participant carries on where they left off, with the same form token.
    question = participant.get("/questions/3")
    assert question.status_code == 200
    response = participant.post(
        "/questions/3", data={"csrf_token": token, "answer": "6"}
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/questions/4")


def test_reading_the_pages_before_submitting_keeps_the_answers_to_submit(
    journey, participant
):
    for number, value in enumerate((7, 8, 6, 3), start=1):
        answer(participant, number, value)
    token = token_from(participant.get("/check-answers"))

    for url in STATUTORY_PAGES:
        participant.get(url)

    response = participant.post("/check-answers", data={"csrf_token": token})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/confirmation")
    assert journey.store.submissions[(SURVEY_ID, PARTICIPANT_A)] == {
        "life_satisfaction": 7,
        "worthwhile": 8,
        "happiness": 6,
        "anxiety": 3,
    }
    service = SurveyStateService(journey.store)
    assert service.get_status(SURVEY_ID, PARTICIPANT_A) is SurveyOutcome.COMPLETED


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_reading_a_page_never_starts_a_session(journey_app, url):
    client = journey_app.test_client()
    response = client.get(url)

    assert "Set-Cookie" not in response.headers
    assert session_cookie(client) is None


@pytest.mark.parametrize("url", STATUTORY_PAGES)
def test_reading_a_page_does_not_sign_anyone_out(journey, participant, url):
    participant.get(url)

    assert journey.identity.active  # the server-side session still exists
    assert participant.get("/questions/1").status_code == 200


def test_reading_the_pages_does_not_touch_drafts_when_storage_is_failing(
    journey, participant
):
    answer(participant, 1, 7)
    journey.drafts.fail = True

    for url in STATUTORY_PAGES:
        assert participant.get(url).status_code == 200

    journey.drafts.fail = False
    assert journey.drafts.get_answers(SURVEY_ID, PARTICIPANT_A) == {
        "life_satisfaction": 7
    }
