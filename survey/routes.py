
from flask import Blueprint, render_template, session, redirect, url_for

bp = Blueprint("survey", __name__)


@bp.get("/")
def index():
    if "participant_id" not in session:
        return redirect(url_for("auth.sign_in"))

    return render_template("index.html")
