import os
from pathlib import Path

from flask import Flask
from jinja2 import ChainableUndefined, ChoiceLoader, FileSystemLoader

DESIGN_SYSTEM_TEMPLATES = Path(__file__).parent / "design_system"


def create_app(
    config: dict | None = None,
    *,
    survey_service=None,
    draft_store=None,
    identity=None,
) -> Flask:
    """Create the app.

    survey_service, draft_store and identity replace the participant journey's
    services, for example with the test doubles in tests/. See survey/journey.py.
    """
    app = Flask(__name__)
    app.config["SURVEY_DEMO_ENABLED"] = os.environ.get("SURVEY_DEMO_ENABLED") == "1"
    # No defaults: without these the questionnaire pages are unavailable.
    app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY")
    app.config["SURVEY_ID"] = os.environ.get("SURVEY_ID")
    app.config["SESSION_COOKIE_SECURE"] = True
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if config:
        app.config.update(config)

    # The app's own templates come first. Then Jinja looks in the
    # ONS Design System templates, for example "components/button/_macro.njk".
    app.jinja_loader = ChoiceLoader(
        [app.jinja_loader, FileSystemLoader(DESIGN_SYSTEM_TEMPLATES)]
    )
    # The Design System macros read optional parameters that can be missing,
    # for example "params.button.url". ChainableUndefined lets them do this.
    app.jinja_env.undefined = ChainableUndefined
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    from survey import routes
    from survey.csrf import csrf_token
    from survey.demo import init_demo
    from survey.journey import init_journey
    from survey.log_privacy import install_request_log_redaction
    from survey.survey_state_cli import survey_state_cli

    init_journey(
        app, survey_service=survey_service, draft_store=draft_store, identity=identity
    )
    # Request logs keep the method, path and status but not query strings,
    # which can carry participant IDs from sign-in links.
    install_request_log_redaction()

    @app.after_request
    def no_referrer(response):
        # Pages load CSS, JavaScript and fonts from the ONS CDN. Without this,
        # browsers may send the page URL to it in the Referer header.
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.register_blueprint(routes.bp)
    app.cli.add_command(survey_state_cli)
    # Local-development demonstration only; disabled unless explicitly enabled.
    init_demo(app)

    return app
