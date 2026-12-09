from flask import Blueprint, render_template

bp = Blueprint("auth", __name__)


@bp.get("/sign-in")
def sign_in():
    return render_template("sign_in.html")
