from flask import Blueprint, abort, redirect, render_template, request, url_for

from survey.questions import QUESTIONS

bp = Blueprint("survey", __name__)


@bp.get("/")
def index():
    return render_template("index.html")


@bp.route("/questions/<int:number>", methods=["GET", "POST"])
def question(number):
    if number < 1 or number > len(QUESTIONS):
        abort(404)

    if request.method == "POST":
        if number == len(QUESTIONS):
            return redirect(url_for("survey.check_answers"))
        return redirect(url_for("survey.question", number=number + 1))

    question_data = QUESTIONS[number - 1]
    radios = [
        {
            "id": f"answer-{value}",
            "value": value,
            "label": {
                "text": (
                    f"0 – {question_data['low']}"
                    if value == 0
                    else f"10 – {question_data['high']}" if value == 10 else str(value)
                )
            },
        }
        for value in range(11)
    ]
    has_error = request.args.get("error") == "1"

    return render_template(
        "question.html",
        question=question_data,
        number=number,
        radios=radios,
        has_error=has_error,
    )


@bp.route("/check-answers", methods=["GET", "POST"])
def check_answers():
    if request.method == "POST":
        return redirect(url_for("survey.confirmation"))

    groups = [
        {
            "rows": [
                {
                    "itemsList": [
                        {
                            "title": question_data["text"],
                            "valueList": [{"text": "–"}],
                            "actions": [
                                {
                                    "url": url_for("survey.question", number=number),
                                    "text": "Change",
                                }
                            ],
                        }
                    ]
                }
            ]
        }
        for number, question_data in enumerate(QUESTIONS, start=1)
    ]
    return render_template(
        "check_answers.html",
        summaries=[{"groups": groups}],
    )


@bp.get("/confirmation")
def confirmation():
    return render_template("confirmation.html")
