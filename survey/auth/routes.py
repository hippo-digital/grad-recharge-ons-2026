from flask import Blueprint, render_template, request, session, redirect, url_for
from survey.database import connect_to_mongodb
from survey.auth.services import (
    create_magic_link_token,
    store_magic_link_token,
    send_magic_link_email,
    verify_magic_link_token,
)

bp = Blueprint("auth", __name__)


@bp.get("/sign-in")
def sign_in():
    return render_template("sign_in.html")


@bp.post("/sign-in")
def request_sign_in():
    email = request.form.get("email", "").strip().lower()

    if not email:
        return (
            render_template(
                "sign_in.html",
                error="Please enter your email address.",
            ),
            400,
        )

    db = connect_to_mongodb()
    participant = db["participants"].find_one({"email": email})

    if participant:
        token, token_hash, expires_at = create_magic_link_token()

        store_magic_link_token(email, token_hash, expires_at)

        magic_link = (
            "https://solid-space-meme-jjqrg7p9wxqqh9p4-5000.app.github.dev"
            + "/verify?token="
            + token
        )

        send_magic_link_email(email, magic_link)

    return render_template(
        "sign_in.html",
        message="If your email is registered, you will receive a sign-in link.",
    )


@bp.get("/verify")
def verify():
    token = request.args.get("token", "")

    if not token:
        return (
            render_template(
                "sign_in.html",
                error="This sign-in link is invalid or has expired.",
            ),
            400,
        )

    token_record = verify_magic_link_token(token)

    if not token_record:
        return (
            render_template(
                "sign_in.html",
                error="This sign-in link is invalid, expired or already used.",
            ),
            400,
        )

    db = connect_to_mongodb()

    participant = db["participants"].find_one({"email": token_record["email"]})

    if not participant:
        return (
            render_template(
                "sign_in.html",
                error="Participant account not found.",
            ),
            400,
        )

    session.clear()
    session["participant_id"] = participant["participant_id"]

    return redirect(url_for("survey.index"))
