"""The services the participant journey needs, and whether it can run safely.

create_app() calls init_journey() with any injected services. Each request
then calls current_journey(), which raises JourneyUnavailable when essential
configuration is missing, so the routes show the service-unavailable page
instead of continuing without it.

Objects with a true "test_only" attribute (the in-memory doubles in tests/)
are refused unless the app is in testing mode. Objects with a true
"local_demo_only" attribute (the in-memory stores used by survey/local_demo.py)
are refused unless the app is in debug or testing mode.
"""

import atexit
import logging
import threading
from dataclasses import dataclass

from flask import Flask, current_app

from survey.drafts import DraftStore
from survey.mongo_survey_state import create_mongo_store_from_env
from survey.participant_identity import AuthenticationNotConfigured, ParticipantIdentity
from survey.survey_state import SurveyStateService, SurveyStorageError, error_types

logger = logging.getLogger(__name__)

EXTENSION = "survey_journey"
MIN_SECRET_KEY_LENGTH = 32


class JourneyUnavailable(Exception):
    """Essential configuration is missing, so the journey must not run."""


class ParticipantNotSignedIn(Exception):
    """No verified participant; raised before any storage is touched."""


@dataclass(frozen=True)
class Journey:
    service: SurveyStateService
    drafts: DraftStore
    survey_id: str
    participant_id: str


class _JourneyServices:
    def __init__(self, survey_service, draft_store, identity):
        self.survey_service = survey_service
        self.draft_store = draft_store
        self.identity = identity
        self.lock = threading.Lock()


def _is_test_only(component) -> bool:
    return bool(getattr(component, "test_only", False))


def _is_local_demo_only(component) -> bool:
    return bool(getattr(component, "local_demo_only", False))


def init_journey(
    app: Flask,
    *,
    survey_service: SurveyStateService | None,
    draft_store: DraftStore | None,
    identity: ParticipantIdentity | None,
) -> None:
    components = [
        survey_service,
        survey_service.store if survey_service is not None else None,
        draft_store,
        identity,
    ]
    if not (app.testing or app.debug):
        refuse_local_demo_components(components)
    if not app.testing:
        if any(_is_test_only(component) for component in components):
            raise RuntimeError(
                "Test-only survey services can only be used when TESTING is set"
            )
        if not app.config.get("SECRET_KEY"):
            logger.warning(
                "FLASK_SECRET_KEY is not set; questionnaire pages are unavailable"
            )

    app.extensions[EXTENSION] = _JourneyServices(
        survey_service,
        draft_store,
        identity if identity is not None else AuthenticationNotConfigured(),
    )


def refuse_local_demo_components(components) -> None:
    if any(_is_local_demo_only(component) for component in components):
        raise RuntimeError(
            "In-memory demonstration services can only be used in debug or "
            "testing mode"
        )


def _survey_service(app: Flask, services: _JourneyServices) -> SurveyStateService:
    if services.survey_service is not None:
        return services.survey_service
    if app.testing:
        # Tests inject a service; they never connect to MongoDB by default.
        raise JourneyUnavailable("No survey state service was injected")
    with services.lock:
        if services.survey_service is None:
            try:
                store = create_mongo_store_from_env()
            except SurveyStorageError as exc:
                raise JourneyUnavailable("Survey state storage is unavailable") from exc
            atexit.register(store.close)
            services.survey_service = SurveyStateService(store)
    return services.survey_service


def _signed_in_participant(identity: ParticipantIdentity) -> str | None:
    """Ask the identity provider who is signed in; None for nobody.

    If the provider fails, log the exception types only and raise
    JourneyUnavailable without chaining, so Flask's default error handler
    never logs the provider's message, which could quote a participant ID,
    session reference or credential.
    """
    try:
        participant_id = identity.current_participant_id()
    except Exception as exc:
        logger.error("Identity provider failed (%s)", error_types(exc))
        raise JourneyUnavailable("Identity provider failed") from None
    if not isinstance(participant_id, str) or not participant_id:
        return None
    return participant_id


def current_journey() -> Journey:
    """Return this request's services and signed-in participant.

    Checks run in this order, so a request that is refused never touches
    storage: configuration (JourneyUnavailable), then sign-in
    (ParticipantNotSignedIn), and only then the survey state service, which
    may connect to MongoDB the first time (JourneyUnavailable on failure).
    """
    app = current_app._get_current_object()
    services: _JourneyServices = app.extensions[EXTENSION]

    secret_key = app.config.get("SECRET_KEY")
    if not isinstance(secret_key, str) or len(secret_key) < MIN_SECRET_KEY_LENGTH:
        raise JourneyUnavailable("SECRET_KEY is missing or too short")
    survey_id = app.config.get("SURVEY_ID")
    if not isinstance(survey_id, str) or not survey_id:
        raise JourneyUnavailable("SURVEY_ID is not configured")
    if services.draft_store is None:
        raise JourneyUnavailable("No draft answer store is configured")

    participant_id = _signed_in_participant(services.identity)
    if participant_id is None:
        raise ParticipantNotSignedIn()

    return Journey(
        service=_survey_service(app, services),
        drafts=services.draft_store,
        survey_id=survey_id,
        participant_id=participant_id,
    )


def session_identity() -> tuple[ParticipantIdentity, str | None]:
    """Return the identity provider and the signed-in participant, if any.

    For sign-out, which needs only a usable session (SECRET_KEY), not the
    survey's storage. Raises JourneyUnavailable without a usable SECRET_KEY,
    or if the identity provider fails.
    """
    app = current_app._get_current_object()
    secret_key = app.config.get("SECRET_KEY")
    if not isinstance(secret_key, str) or len(secret_key) < MIN_SECRET_KEY_LENGTH:
        raise JourneyUnavailable("SECRET_KEY is missing or too short")
    identity = app.extensions[EXTENSION].identity
    return identity, _signed_in_participant(identity)


def current_identity() -> ParticipantIdentity:
    """Return the identity provider, for sign-in routes that start a session.

    Raises JourneyUnavailable without a usable SECRET_KEY, because a session
    cannot be held without one.
    """
    app = current_app._get_current_object()
    secret_key = app.config.get("SECRET_KEY")
    if not isinstance(secret_key, str) or len(secret_key) < MIN_SECRET_KEY_LENGTH:
        raise JourneyUnavailable("SECRET_KEY is missing or too short")
    return app.extensions[EXTENSION].identity
