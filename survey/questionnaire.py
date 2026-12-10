"""The survey questionnaire: intro, one page per question, check answers, confirmation.

The server decides which page a participant may see, so they can't skip a
question by changing the URL, and they can't change anything after they submit.
"""

from functools import wraps

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from survey import responses, window
from survey.questions import QUESTIONS, get_question, parse_score

bp = Blueprint("questionnaire", __name__, url_prefix="/survey")


def participant_required(allow_completed: bool = False):
    """Load the signed-in participant. Send a finished participant to the confirmation page."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            participant_id = session.get("participant_id")
            participant = (
                responses.get_participant(participant_id) if participant_id else None
            )
            if participant is None or participant.status == "revoked":
                session.clear()
                return redirect(url_for("survey.sign_in"))
            completed = participant.status == "completed"
            if completed and not allow_completed:
                return redirect(url_for("questionnaire.complete"))
            # Outside the survey window nobody can answer or submit. A finished
            # participant can still see that they have completed it.
            if not completed and not window.is_open():
                return redirect(url_for("survey.closed"))
            g.participant_id = participant.id
            g.completed = completed
            return view(*args, **kwargs)

        return wrapped

    return decorator


def next_unanswered(answers: dict[int, int]) -> int | None:
    for question in QUESTIONS:
        if question.number not in answers:
            return question.number
    return None


def where_to_go_next(answers: dict[int, int]):
    number = next_unanswered(answers)
    if number is None:
        return redirect(url_for("questionnaire.check_answers"))
    return redirect(url_for("questionnaire.question", number=number))


@bp.get("/")
@participant_required()
def intro():
    answers = responses.get_answers(g.participant_id)
    return render_template("intro.html", started=bool(answers))


@bp.get("/continue")
@participant_required()
def resume():
    return where_to_go_next(responses.get_answers(g.participant_id))


@bp.route("/question/<int:number>", methods=["GET", "POST"])
@participant_required()
def question(number: int):
    current = get_question(number)
    if current is None:
        abort(404)

    answers = responses.get_answers(g.participant_id)
    # A participant may see a question they have answered, or the next one.
    # Anything further on would skip a question.
    if number not in answers and number != next_unanswered(answers):
        return where_to_go_next(answers)

    changing = request.args.get("change") == "1"
    error = None
    value = answers.get(number)

    if request.method == "POST":
        score = parse_score(request.form.get("score"))
        if score is None:
            error = "Select a number from 0 to 10"
            value = None
        else:
            responses.save_answer(g.participant_id, number, score)
            answers[number] = score
            if changing:
                return redirect(url_for("questionnaire.check_answers"))
            return where_to_go_next(answers)

    response = render_template(
        "question.html",
        question=current,
        total=len(QUESTIONS),
        value=value,
        error=error,
        changing=changing,
    )
    return response, (400 if error else 200)


@bp.route("/check-answers", methods=["GET", "POST"])
@participant_required()
def check_answers():
    answers = responses.get_answers(g.participant_id)
    if next_unanswered(answers) is not None:
        return where_to_go_next(answers)

    if request.method == "POST":
        if responses.submit(g.participant_id):
            # Show "Thank you" this once. Signing in again clears the session,
            # so a returning participant sees "already completed" instead.
            session["just_submitted"] = True
        return redirect(url_for("questionnaire.complete"))

    return render_template("check_answers.html", questions=QUESTIONS, answers=answers)


@bp.get("/complete")
@participant_required(allow_completed=True)
def complete():
    if not g.completed:
        return redirect(url_for("questionnaire.check_answers"))
    return render_template(
        "complete.html", just_submitted=session.get("just_submitted", False)
    )


# Development only: a stand-in for the access-code login, which is a separate
# ticket. It is registered only when DEV_LOGIN is set (see create_app).
dev_bp = Blueprint("dev", __name__, url_prefix="/dev")


@dev_bp.get("/start")
def dev_start():
    if not current_app.config.get("DEV_LOGIN"):
        abort(404)
    session.clear()
    session["participant_id"] = responses.create_test_participant()
    return redirect(url_for("questionnaire.intro"))
