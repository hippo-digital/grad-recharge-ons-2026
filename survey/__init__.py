import os
from pathlib import Path
from flask import Flask
from jinja2 import ChainableUndefined, ChoiceLoader, FileSystemLoader

DESIGN_SYSTEM_TEMPLATES = Path(__file__).parent / "design_system"


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY")
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"]:
        raise RuntimeError("FLASK_SECRET_KEY is not set. Add it to your .env file.")

    # The app's own templates come first. Then Jinja looks in the
    # ONS Design System templates, for example "components/button/_macro.njk".
    app.jinja_loader = ChoiceLoader(
        [app.jinja_loader, FileSystemLoader(DESIGN_SYSTEM_TEMPLATES)]
    )

    # The Design System macros read optional parameters that can be missing.
    app.jinja_env.undefined = ChainableUndefined
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    from survey import routes
    from survey.auth import routes as auth_routes

    app.register_blueprint(routes.bp)
    app.register_blueprint(auth_routes.bp)

    return app
