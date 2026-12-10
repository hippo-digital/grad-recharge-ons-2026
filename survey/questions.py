"""The survey questions.

These are the ONS personal well-being questions (ONS4). Every question uses
the same 0 to 10 scale. The wording still needs to be confirmed by the
Survey Product Owner (Bob).
"""

from dataclasses import dataclass

MIN_SCORE = 0
MAX_SCORE = 10


@dataclass(frozen=True)
class Question:
    number: int
    text: str
    low_label: str = "Not at all"
    high_label: str = "Completely"


QUESTIONS = (
    Question(1, "Overall, how satisfied are you with your life nowadays?"),
    Question(
        2,
        "Overall, to what extent do you feel that the things you do in your life are worthwhile?",
    ),
    Question(3, "Overall, how happy did you feel yesterday?"),
    Question(4, "Overall, how anxious did you feel yesterday?"),
)

QUESTION_COUNT = len(QUESTIONS)


def get_question(number: int) -> Question | None:
    if 1 <= number <= QUESTION_COUNT:
        return QUESTIONS[number - 1]
    return None


def parse_score(raw: str | None) -> int | None:
    """Return the score as an int, or None if it isn't a whole number from 0 to 10."""
    if raw is None or not raw.strip().isdecimal():
        return None
    score = int(raw)
    if MIN_SCORE <= score <= MAX_SCORE:
        return score
    return None
