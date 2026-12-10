"""Statutory content pages, the footer, and the page layout on every page."""

import re

import pytest

from survey import create_app

CONTENT_PAGES = {
    "/privacy": "Privacy notice",
    "/cookies": "Cookies",
    "/accessibility-statement": "Accessibility statement for the ONS Well-being Survey",
}
FOOTER_LINKS = ["/privacy", "/cookies", "/accessibility-statement"]


def text(response):
    return response.get_data(as_text=True)


def footer(html):
    return html[html.index("<footer") :]


def every_page(client):
    """Every kind of page, signed out and signed in. Returns {url: html}."""
    pages = {}
    for url in ["/sign-in", "/sign-in/help", *CONTENT_PAGES]:
        pages[url] = text(client.get(url))

    client.get("/dev/start")
    for url in ["/survey/", "/survey/question/1"]:
        pages[url] = text(client.get(url))
    for number, score in enumerate((7, 8, 6, 2), start=1):
        client.post(f"/survey/question/{number}", data={"score": str(score)})
    pages["/survey/check-answers"] = text(client.get("/survey/check-answers"))
    client.post("/survey/check-answers")
    pages["/survey/complete"] = text(client.get("/survey/complete"))
    return pages


# The content pages


@pytest.mark.parametrize("url, heading", CONTENT_PAGES.items())
def test_content_pages_work_without_signing_in(client, url, heading):
    response = client.get(url)
    assert response.status_code == 200
    assert f"<h1>{heading}</h1>" in text(response)


@pytest.mark.parametrize("url", CONTENT_PAGES)
def test_content_pages_work_while_the_survey_is_closed(tmp_path, url):
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "t.db").as_posix(),
            "SURVEY_OPEN": False,
        }
    )
    assert app.test_client().get(url).status_code == 200


def test_privacy_notice_says_what_is_stored_and_that_it_is_not_anonymous(client):
    page = text(client.get("/privacy"))
    assert "random ID" in page
    assert "We don't store your access code itself" in page
    assert "Your answers are not anonymous" in page
    assert "ico.org.uk" in page


def test_privacy_notice_shows_what_is_still_to_be_confirmed(client):
    assert "to be confirmed" in text(client.get("/privacy"))


def test_privacy_notice_uses_the_configured_facts(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "t.db").as_posix(),
            "LAWFUL_BASIS": "public task",
            "DATA_RETENTION": "We delete your answers 12 months after the survey closes.",
            "DATA_LOCATION": "Your data is stored in the UK.",
        }
    )
    page = text(app.test_client().get("/privacy"))
    assert "public task" in page
    assert "12 months after the survey closes" in page
    assert "stored in the UK" in page
    assert "to be confirmed" not in page


def test_cookies_page_lists_the_session_cookie(app, client):
    page = text(client.get("/cookies"))
    assert app.config["SESSION_COOKIE_NAME"] in page
    assert "We don't use cookies to measure how you use the service" in page


def test_accessibility_statement_has_the_required_sections(client):
    page = text(client.get("/accessibility-statement"))
    for heading in [
        "How accessible this service is",
        "Feedback and contact information",
        "Enforcement procedure",
        "Compliance status",
        "Preparation of this accessibility statement",
    ]:
        assert heading in page


def test_intro_no_longer_calls_the_answers_anonymous(client):
    client.get("/dev/start")
    page = text(client.get("/survey/"))
    assert "anonymous" not in page
    assert 'href="/privacy"' in page


# Every page


def test_every_page_links_to_the_content_pages_from_the_footer(client):
    for url, html in every_page(client).items():
        links = re.findall(r'href="([^"]+)"', footer(html))
        for link in FOOTER_LINKS:
            assert link in links, f"{url} has no footer link to {link}"


def test_every_page_uses_the_ons_layout_and_is_accessible(client):
    for url, html in every_page(client).items():
        assert '<html lang="en">' in html, url
        assert (
            'name="viewport" content="width=device-width, initial-scale=1"' in html
        ), url
        assert 'href="#main-content"' in html, f"{url} has no skip link"
        assert '<main id="main-content"' in html, url
        assert "<header" in html and "<footer" in html, url
        assert "cdn.ons.gov.uk" in html, f"{url} doesn't load the ONS styles"
        assert len(re.findall(r"<h1[\s>]", html)) == 1, f"{url} should have one h1"
        title = re.search(r"<title>(.*?)</title>", html, re.DOTALL).group(1).strip()
        assert title.endswith("ONS Well-being Survey"), url


def test_every_page_has_its_own_title(client):
    titles = {}
    for url, html in every_page(client).items():
        title = re.search(r"<title>(.*?)</title>", html, re.DOTALL).group(1).strip()
        assert title not in titles, f"{url} has the same title as {titles.get(title)}"
        titles[title] = url


def test_no_page_sets_a_fixed_width(client):
    # Fixed widths break the layout on small screens. Use the Design System grid.
    for url, html in every_page(client).items():
        main = html[html.index("<main") : html.index("</main>")]
        assert not re.search(r"width:\s*\d+px", main), url
