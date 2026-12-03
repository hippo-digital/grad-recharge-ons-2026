import os
from pathlib import Path

from flask import Flask
from jinja2 import ChainableUndefined, ChoiceLoader, FileSystemLoader

DESIGN_SYSTEM_TEMPLATES = Path(__file__).parent / "design_system"


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SURVEY_DEMO_ENABLED"] = os.environ.get("SURVEY_DEMO_ENABLED") == "1"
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
    from survey.demo import init_demo
    from survey.survey_state_cli import survey_state_cli

    app.register_blueprint(routes.bp)
    app.cli.add_command(survey_state_cli)
    # Local-development demonstration only; disabled unless explicitly enabled.
    init_demo(app)

    return app
