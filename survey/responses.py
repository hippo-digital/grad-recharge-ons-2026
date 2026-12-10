"""Saving and reading survey answers.

The answers live on the Participant model in models.py: one row per
participant, with columns q1 to q4 and a status. The questionnaire pages call
these functions, so they don't need to know how the database is set up.
"""

from sqlalchemy import update

from survey.models import Participant, create_participants, db
from survey.questions import QUESTION_COUNT

# Question number -> column, for example 1 -> Participant.q1
ANSWER_COLUMNS = {
    n: getattr(Participant, f"q{n}") for n in range(1, QUESTION_COUNT + 1)
}

# A participant can only answer while their survey is open.
OPEN_STATUSES = ("not_started", "in_progress")


def create_test_participant() -> str:
    """Make a participant for the development login. Returns their ID."""
    participant_id, _code = create_participants(1)[0]
    return participant_id


def get_participant(participant_id: str) -> Participant | None:
    return db.session.get(Participant, participant_id)


def get_answers(participant_id: str) -> dict[int, int]:
    """Return the answers given so far, for example {1: 7, 2: 8}."""
    participant = get_participant(participant_id)
    if participant is None:
        return {}
    answers = {}
    for number in ANSWER_COLUMNS:
        score = getattr(participant, f"q{number}")
        if score is not None:
            answers[number] = score
    return answers


def save_answer(participant_id: str, question_number: int, score: int) -> bool:
    """Save or replace an answer. Returns False if the survey is no longer open."""
    result = db.session.execute(
        update(Participant)
        .where(Participant.id == participant_id, Participant.status.in_(OPEN_STATUSES))
        .values(
            {ANSWER_COLUMNS[question_number]: score, Participant.status: "in_progress"}
        )
    )
    db.session.commit()
    return result.rowcount == 1


def submit(participant_id: str) -> bool:
    """Mark the survey as completed. Returns False unless every question is
    answered and the participant hasn't already submitted."""
    every_question_answered = [
        column.is_not(None) for column in ANSWER_COLUMNS.values()
    ]
    result = db.session.execute(
        update(Participant)
        .where(
            Participant.id == participant_id,
            Participant.status == "in_progress",
            *every_question_answered,
        )
        .values(status="completed")
    )
    db.session.commit()
    return result.rowcount == 1
