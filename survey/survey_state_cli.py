"""Trusted-operator commands for opening and closing a survey."""

import click
from flask.cli import AppGroup

from survey.mongo_survey_state import create_mongo_store_from_env
from survey.survey_state import SurveyStorageError

survey_state_cli = AppGroup("survey-state")


@survey_state_cli.command("set")
@click.argument("survey_id")
@click.argument("state", type=click.Choice(["open", "closed"]))
def set_state(survey_id: str, state: str) -> None:
    """Set SURVEY_ID to open or closed."""
    store = None
    try:
        store = create_mongo_store_from_env()
        store.set_open(survey_id, state == "open")
    except SurveyStorageError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        if store is not None:
            store.close()
    click.echo(f"Survey state set to {state}.")
