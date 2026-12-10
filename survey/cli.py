import csv

import click
from flask import Blueprint

from survey.models import create_participants

bp = Blueprint("participants", __name__, cli_group="participants")


@bp.cli.command("create")
@click.argument("count", type=int)
@click.option("--output", default="access_codes.csv", help="Where to save the codes.")
@click.option(
    "--base-url",
    default="http://127.0.0.1:5000",
    help="The survey's web address, used to build each sign-in link.",
)
def create_command(count, output, base_url):
    """Create COUNT participants and save their codes and sign-in links to a CSV file."""
    created = create_participants(count)
    with open(output, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["participant_id", "access_code", "sign_in_link"])
        for participant_id, code in created:
            # The code is after the "#", so it never reaches a server log.
            link = f"{base_url.rstrip('/')}/start#{code}"
            writer.writerow([participant_id, code, link])
    click.echo(f"Created {count} participants. Codes and links saved to {output}")
