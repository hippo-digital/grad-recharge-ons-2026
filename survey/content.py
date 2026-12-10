"""The statutory content pages: privacy notice, cookies and accessibility statement.

Public sector websites must have an accessibility statement (the Public Sector
Bodies Accessibility Regulations 2018). A service that collects personal data
must have a privacy notice (UK GDPR), and one that sets cookies must say which
(PECR). The footer on every page links to all three. They don't need sign-in,
and they work while the survey is closed.

Some facts are for the survey team to confirm. Set them with FLASK_* variables;
see the README.
"""

from flask import Blueprint, render_template

bp = Blueprint("content", __name__)

# Shown until the survey team gives the real value.
TO_CONFIRM = "[to be confirmed by the survey team]"


@bp.app_context_processor
def footer_links():
    # base.html puts these in the footer of every page.
    return {
        "footer_links": [
            ("Privacy notice", "content.privacy"),
            ("Cookies", "content.cookies"),
            ("Accessibility statement", "content.accessibility"),
        ],
        "to_confirm": TO_CONFIRM,
    }


@bp.get("/privacy")
def privacy():
    return render_template("privacy.html")


@bp.get("/cookies")
def cookies():
    return render_template("cookies.html")


@bp.get("/accessibility-statement")
def accessibility():
    return render_template("accessibility_statement.html")
