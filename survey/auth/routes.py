"""Sign in with a participant ID and access code."""

from flask import Blueprint, redirect, render_template, request, session, url_for

from survey.auth.participants import authenticate

bp = Blueprint("auth", __name__)


def participants_collection():
    # Imported here so the database is only contacted when someone signs in.
    from survey.database import connect_to_mongodb

    return connect_to_mongodb()["participants"]


def render_sign_in(participant_id="", access_code="", error=None, status=200):
    response = render_template(
        "sign_in.html",
        participant_id=participant_id,
        access_code=access_code,
        error=error,
    )
    return (
        response,
        status,
        {
            # The sign-in link holds the access code. Don't send it to other
            # sites in the Referer header, and don't cache the page.
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        },
    )


@bp.get("/sign-in")
def sign_in():
    # The sign-in link fills in the form. The participant still clicks the
    # button, so email link scanners that open links don't sign anyone in.
    return render_sign_in(
        participant_id=request.args.get("participant_id", ""),
        access_code=request.args.get("access_code", ""),
    )


@bp.post("/sign-in")
def submit_sign_in():
    participant_id = request.form.get("participant_id", "").strip()
    access_code = request.form.get("access_code", "").strip()

    if not participant_id or not access_code:
        return render_sign_in(
            participant_id,
            access_code,
            error="Enter your participant ID and access code.",
            status=400,
        )

    participant = authenticate(participants_collection(), participant_id, access_code)
    if not participant:
        return render_sign_in(
            participant_id,
            error="The participant ID or access code is not correct.",
            status=400,
        )

    if participant.get("survey_completed"):
        return render_sign_in(
            error="You have already completed this survey. Thank you for taking part.",
            status=403,
        )

    session.clear()
    session["participant_id"] = participant["participant_id"]
    # Redirect so the access code is no longer in the address bar.
    return redirect(url_for("survey.index"))
