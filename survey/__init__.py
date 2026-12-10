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

    By default the signed-in participant comes from the sign-in page
    (survey/auth/identity.py) and draft answers are kept in MongoDB
    (survey/mongo_drafts.py). In testing mode there is no default draft store,
    so tests never connect to MongoDB.
    """
    app = Flask(__name__)
    app.config["SURVEY_DEMO_ENABLED"] = os.environ.get("SURVEY_DEMO_ENABLED") == "1"
    # No defaults: without these the sign-in and questionnaire pages are
    # unavailable.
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
    from survey.auth import routes as auth_routes
    from survey.auth.identity import SessionParticipantIdentity
    from survey.csrf import csrf_token
    from survey.demo import init_demo
    from survey.journey import init_journey
    from survey.mongo_drafts import MongoDraftStore
    from survey.survey_state_cli import survey_state_cli

    if identity is None:
        identity = SessionParticipantIdentity()
    if draft_store is None and not app.testing:
        draft_store = MongoDraftStore()

    init_journey(
        app, survey_service=survey_service, draft_store=draft_store, identity=identity
    )
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.register_blueprint(routes.bp)
    app.register_blueprint(auth_routes.bp)
    app.cli.add_command(survey_state_cli)
    # Local-development demonstration only; disabled unless explicitly enabled.
    init_demo(app)

    return app
