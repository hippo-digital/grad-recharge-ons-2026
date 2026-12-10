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
    invitation_verifier=None,
) -> Flask:
    """Create the app.

    survey_service, draft_store, identity and invitation_verifier replace the
    participant journey's services, for example with the test doubles in
    tests/. See survey/journey.py.

    Without them:

    - In testing mode nothing is created: tests inject what they need, and
      the app never connects to MongoDB by itself.
    - With SURVEY_LOCAL_DEMO=1 in debug mode, in-memory services and fictional
      participants with invitation links are used (survey/local_demo.py).
    - Otherwise MongoDB-backed sessions, drafts and the participant lookup
      for sign-in are created from the environment when first needed
      (survey/composition.py).
    """
    app = Flask(__name__)
    app.config["SURVEY_DEMO_ENABLED"] = os.environ.get("SURVEY_DEMO_ENABLED") == "1"
    app.config["SURVEY_LOCAL_DEMO"] = os.environ.get("SURVEY_LOCAL_DEMO") == "1"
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
    from survey import invitation_routes
    from survey.csrf import csrf_token
    from survey.demo import init_demo
    from survey.journey import init_journey, refuse_local_demo_components
    from survey.local_demo import init_local_demo
    from survey.log_privacy import install_request_log_redaction
    from survey.survey_state_cli import survey_state_cli

    local_demo = init_local_demo(app)
    if local_demo is not None:
        survey_service = survey_service or local_demo.survey_service
        draft_store = draft_store or local_demo.drafts
        identity = identity or local_demo.identity
        invitation_verifier = invitation_verifier or local_demo.invitations
    elif not app.testing:
        from survey.composition import ProductionServices

        production = ProductionServices(app)
        draft_store = draft_store or production.draft_store
        identity = identity or production.identity
        invitation_verifier = invitation_verifier or production.invitation_verifier

    init_journey(
        app, survey_service=survey_service, draft_store=draft_store, identity=identity
    )
    if invitation_verifier is not None:
        if not (app.testing or app.debug):
            refuse_local_demo_components([invitation_verifier])
        if not app.testing and getattr(invitation_verifier, "test_only", False):
            raise RuntimeError("Test-only invitation verifiers need TESTING")
        # A ready verifier is wrapped; a lazy provider is used as it is.
        app.extensions[invitation_routes.EXTENSION] = (
            invitation_verifier
            if callable(invitation_verifier)
            and not hasattr(invitation_verifier, "verify")
            else (lambda: invitation_verifier)
        )
    # Request logs keep the method, path and status but not query strings,
    # which carry invitation tokens.
    install_request_log_redaction()

    @app.after_request
    def no_referrer(response):
        # Pages load CSS, JavaScript and fonts from the ONS CDN. Without this,
        # browsers may send the page URL to it in the Referer header.
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.register_blueprint(routes.bp)
    app.register_blueprint(invitation_routes.bp)
    app.cli.add_command(survey_state_cli)
    # Local-development demonstration only; disabled unless explicitly enabled.
    init_demo(app)

    return app
