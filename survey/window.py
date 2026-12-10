"""When the survey is open.

A survey administrator opens and closes the survey with configuration, so
nobody can answer or submit outside the survey window:

- SURVEY_OPEN: the switch. Set FLASK_SURVEY_OPEN=false to close the survey at
  once, whatever the dates say. The default is true.
- SURVEY_OPENS_AT and SURVEY_CLOSES_AT: optional dates and times, for example
  FLASK_SURVEY_OPENS_AT=2027-01-11T09:00:00+00:00. Before the first, the survey
  isn't open yet. From the second on, it's closed. Give a time zone, or the
  time is read as UTC.

The questionnaire checks the window on every request, including when a
participant saves an answer or submits, so a survey that closes while someone
is answering stops them on their next Continue.
"""

from datetime import UTC, datetime
from enum import Enum

from flask import current_app


class SurveyState(Enum):
    NOT_OPEN_YET = "not_open_yet"
    OPEN = "open"
    CLOSED = "closed"


def parse_time(value) -> datetime | None:
    """Read a configured date and time. Returns None when it isn't set."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment


def survey_state(now: datetime | None = None) -> SurveyState:
    config = current_app.config
    if not config.get("SURVEY_OPEN", True):
        return SurveyState.CLOSED

    now = now or datetime.now(UTC)
    opens_at = parse_time(config.get("SURVEY_OPENS_AT"))
    closes_at = parse_time(config.get("SURVEY_CLOSES_AT"))
    if opens_at and now < opens_at:
        return SurveyState.NOT_OPEN_YET
    if closes_at and now >= closes_at:
        return SurveyState.CLOSED
    return SurveyState.OPEN


def is_open() -> bool:
    return survey_state() is SurveyState.OPEN


def check_config(config) -> None:
    """Stop the app starting with dates it can't read, or in the wrong order."""
    opens_at = parse_time(config.get("SURVEY_OPENS_AT"))
    closes_at = parse_time(config.get("SURVEY_CLOSES_AT"))
    if opens_at and closes_at and closes_at <= opens_at:
        raise ValueError("SURVEY_CLOSES_AT must be after SURVEY_OPENS_AT")
