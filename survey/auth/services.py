"""Services for passwordless participant authentication."""
import os
import smtplib
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone

from survey.auth.tokens import generate_token, hash_token

TOKEN_EXPIRY_MINUTES = 15


def create_magic_link_token():
    """Generate a token, its hash and its expiry time."""
    token = generate_token()
    token_hash = hash_token(token)

    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=TOKEN_EXPIRY_MINUTES
    )

    return token, token_hash, expires_at


def store_magic_link_token(email, token_hash, expires_at):
    """Store a hashed magic-link token in MongoDB."""
    from survey.database import connect_to_mongodb
    db = connect_to_mongodb()

    db["magic_link_tokens"].insert_one({
        "email": email.strip().lower(),
        "token_hash": token_hash,
        "created_at": datetime.now(timezone.utc),
        "expires_at": expires_at,
        "used_at": None,
    })


def verify_magic_link_token(token):
    """Verify and consume a valid magic-link token."""
    from pymongo import ReturnDocument
    from survey.database import connect_to_mongodb

    token_hash = hash_token(token)
    now = datetime.now(timezone.utc)

    db = connect_to_mongodb()

    return db["magic_link_tokens"].find_one_and_update(
        {
            "token_hash": token_hash,
            "expires_at": {"$gt": now},
            "used_at": None,
        },
        {
            "$set": {"used_at": now}
        },
        return_document=ReturnDocument.BEFORE,
    )

def send_magic_link_email(recipient_email, magic_link):
    """Send a participant their passwordless sign-in link."""

    message = EmailMessage()
    message["Subject"] = "Your ONS survey sign-in link"
    message["From"] = os.environ["SMTP_SENDER_EMAIL"]
    message["To"] = recipient_email

    message.set_content(
        f"""Hello,

You requested access to the ONS survey.

Use the link below to sign in:

{magic_link}

This link expires in 15 minutes and can only be used once.

If you did not request this link, you can ignore this email.
"""
    )

    with smtplib.SMTP(
        os.environ["SMTP_SERVER"],
        int(os.environ["SMTP_PORT"]),
    ) as smtp:
        smtp.starttls()
        smtp.login(
            os.environ["SMTP_LOGIN"],
            os.environ["SMTP_PASSWORD"],
        )
        smtp.send_message(message)