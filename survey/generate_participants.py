"""Command-line tool: create participant accounts and a CSV for distribution.

Example:

    uv run python -m survey.generate_participants --batch wave-1 \\
        --base-url https://survey.example.gov.uk

The accounts are saved in the "participants" collection with hashed
passwords. The CSV holds the plaintext passwords, so treat it as secret.
"""

import argparse
import csv
import os
import re
import sys
from pathlib import Path

from survey.auth.participants import generate_participants, sign_in_link, utc_now

COLLECTION = "participants"
DEFAULT_COUNT = 1000
DEFAULT_OUTPUT_DIR = Path("output")
CSV_FIELDS = ["participant_id", "password", "sign_in_link", "batch"]
BATCH_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,50}$")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Create participant accounts and a CSV of sign-in details."
    )
    parser.add_argument(
        "--count",
        type=int,
        default=DEFAULT_COUNT,
        help=f"number of accounts to create (default {DEFAULT_COUNT})",
    )
    parser.add_argument(
        "--batch",
        required=True,
        help="label for this batch, for example wave-1 (letters, digits, - and _)",
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("SURVEY_BASE_URL"),
        help="public URL of the survey app (default: $SURVEY_BASE_URL)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="CSV file to write (default: output/participants-<batch>-<time>.csv)",
    )
    args = parser.parse_args(argv)

    if args.count < 1:
        parser.error("--count must be at least 1")
    if not BATCH_PATTERN.match(args.batch):
        parser.error("--batch must be 1-50 letters, digits, '-' or '_'")
    if not args.base_url:
        parser.error("--base-url is required (or set SURVEY_BASE_URL)")
    if not args.base_url.startswith(("https://", "http://")):
        parser.error("--base-url must start with https:// or http://")
    return args


def write_csv(path: Path, rows) -> None:
    """Write the CSV so that only the file's owner can read it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(path, 0o600)  # also tighten a file that already existed
    with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def get_collection():
    # Imported here so the database is only contacted when the tool runs.
    from survey.database import connect_to_mongodb

    return connect_to_mongodb()[COLLECTION]


def _print_progress(done, total):
    if done % 100 == 0 or done == total:
        print(f"  {done}/{total} accounts generated", file=sys.stderr)


def run(args, collection) -> Path:
    created_at = utc_now()
    output = args.output or DEFAULT_OUTPUT_DIR / (
        f"participants-{args.batch}-{created_at:%Y%m%dT%H%M%SZ}.csv"
    )

    collection.create_index("participant_id", unique=True)
    existing_ids = collection.distinct("participant_id")

    print(f"Generating {args.count} accounts for batch '{args.batch}'...")
    participants = generate_participants(
        args.count, existing_ids, on_progress=_print_progress
    )

    # Write the CSV first. If saving to the database then fails, delete the
    # CSV, so nobody sends out passwords for accounts that don't exist.
    write_csv(
        output,
        (
            {
                "participant_id": p.participant_id,
                "password": p.password,
                "sign_in_link": sign_in_link(args.base_url, p.participant_id),
                "batch": args.batch,
            }
            for p in participants
        ),
    )
    try:
        collection.insert_many(
            [p.to_record(args.batch, created_at) for p in participants]
        )
    except Exception:
        output.unlink(missing_ok=True)
        raise

    print(f"Saved {len(participants)} accounts to the '{COLLECTION}' collection.")
    print(f"Wrote sign-in details to {output}")
    print(
        "This file contains passwords. Share it only through an approved "
        "secure channel, and delete it after use."
    )
    return output


def main(argv=None, collection=None) -> int:
    args = parse_args(argv)
    run(args, collection if collection is not None else get_collection())
    return 0


if __name__ == "__main__":
    sys.exit(main())
