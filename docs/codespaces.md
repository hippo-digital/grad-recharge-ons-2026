# GitHub Codespaces demonstration (proposal, untested)

**Status: proposal.** Nothing here has been run in Codespaces, and there is
no `.devcontainer/` folder in the repository, so opening a codespace does not
use it. Review it, then copy the two files into `.devcontainer/` on a branch
to try it. Never point it at the shared survey database or real SMTP.

> **Partly superseded on 10 December 2026.** This proposal was written for
> email magic-link sign-in. With Isaac's access-code sign-in:
>
> - Remove the `mailpit` service, port 8025, `PARTICIPANT_EMAIL_LOOKUP_KEY`
>   and every `SMTP_*` setting: the app sends no email.
> - Replace the `survey.participant_email` steps (that module was removed)
>   with Isaac's generator, passing the codespace database's `participants`
>   collection and `--base-url` set to the forwarded address.
> - The local demonstration is deliberately refused in Codespaces; use it
>   on your own computer for the showcase (see the README).
>
> The rest (private HTTPS ports, MongoDB on localhost, no `--debug`) still
> applies.

## Design

- One codespace runs three containers that share one network namespace, so
  every service is on `localhost` and nothing listens on a public interface:
  - `app`: Python and uv; the Flask app on 127.0.0.1:5000.
  - `mongo`: a single-node MongoDB replica set (transactions need one), on
    localhost:27017, with fictional data only.
  - `mailpit`: a local mail catcher. SMTP on localhost:1025 accepts the
    sign-in emails, and a web inbox on 8025 shows them. No mail leaves the
    codespace. `SMTP_SECURITY=none` is allowed because the server is on
    localhost; the app refuses it for any other host.
- Codespaces forwards ports 5000 and 8025 over **HTTPS** on
  `https://<codespace>-<port>.app.github.dev`. Forwarded ports are **private**
  by default: only the codespace owner, signed in to GitHub, can open them.
  Do not change them to *Public* or *Organisation*.
- The app runs **without** `--debug`. In Codespaces the local demonstration
  (`SURVEY_LOCAL_DEMO`) and the `/demo` routes are refused, because the port
  forwarder delivers remote requests from 127.0.0.1.
- The session cookie is `Secure`, which works because the forwarded URL is
  HTTPS. `SURVEY_BASE_URL` is the forwarded HTTPS address, so links in emails
  point at the codespace, never at a Host header.

## Proposed `.devcontainer/devcontainer.json`

```json
{
  "name": "ONS well-being survey (integration candidate)",
  "dockerComposeFile": "docker-compose.yml",
  "service": "app",
  "workspaceFolder": "/workspaces/${localWorkspaceFolderBasename}",
  "features": {
    "ghcr.io/va-h/devcontainers-features/uv:1": {}
  },
  "forwardPorts": [5000, 8025],
  "portsAttributes": {
    "5000": { "label": "Survey app", "onAutoForward": "notify" },
    "8025": { "label": "Mailpit inbox (fictional emails)", "onAutoForward": "silent" }
  },
  "otherPortsAttributes": { "onAutoForward": "ignore" },
  "postCreateCommand": "uv sync"
}
```

## Proposed `.devcontainer/docker-compose.yml`

```yaml
services:
  app:
    image: mcr.microsoft.com/devcontainers/python:3-bookworm
    volumes:
      - ../..:/workspaces:cached
    command: sleep infinity

  mongo:
    image: mongo:8
    network_mode: service:app
    command: ["--replSet", "rs0", "--bind_ip", "127.0.0.1"]
    healthcheck:
      test: >
        mongosh --quiet --eval "try { rs.status().ok }
        catch (e) { rs.initiate({_id: 'rs0', members: [{_id: 0, host: '127.0.0.1:27017'}]}).ok }"
      interval: 5s
      retries: 20

  mailpit:
    image: axllent/mailpit
    network_mode: service:app
```

Check the Python image provides 3.14 (`.python-version`); otherwise let uv
install it (`uv python install`).

## Launch steps (after copying the files and rebuilding the codespace)

In the codespace terminal (Bash). The keys are generated inside the codespace
and never leave it; `.env.codespace` is ignored by git (`.env.*`).

```sh
cat > .env.codespace <<EOF
FLASK_SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
PARTICIPANT_EMAIL_LOOKUP_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
SURVEY_ID=codespace-demo
SURVEY_BASE_URL=https://${CODESPACE_NAME}-5000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}
MONGODB_URI=mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true
MONGODB_DATABASE=codespace_demo
SMTP_SERVER=localhost
SMTP_PORT=1025
SMTP_SECURITY=none
SMTP_SENDER_EMAIL=survey@example.invalid
EOF
git check-ignore -v .env.codespace

# Open the survey and create two fictional participants.
uv run --env-file .env.codespace flask --app survey survey-state set codespace-demo open
uv run --env-file .env.codespace python -c "
import os, sys; from pymongo import MongoClient
from survey import generate_participants as g
c = MongoClient(os.environ['MONGODB_URI'])[os.environ['MONGODB_DATABASE']]['participants']
g.main(['--count', '2', '--batch', 'codespace', '--output', 'output/codespace.csv'], collection=c)"
# Use the two IDs from output/codespace.csv:
uv run --env-file .env.codespace python -m survey.participant_email --participant-id <ID-1> --email participant.a@example.test
uv run --env-file .env.codespace python -m survey.participant_email --participant-id <ID-2> --email participant.b@example.test

# Run the app (no --debug).
uv run --env-file .env.codespace flask --app survey run --host 127.0.0.1 --port 5000
```

Open the **Ports** tab, check both ports show *Private*, open port 5000, sign
in as `participant.a@example.test`, and open port 8025 to read the email.

`generate_participants.py` normally writes to the fixed database name in
`survey/database.py` (`ons_wellbeing_survey`). The command above passes its
own collection instead, so the codespace database is used.

## Not covered

- Not run: the container images, replica-set initialisation, uv feature and
  port behaviour are unverified.
- GitHub Actions does not run these steps.
- The Flask development server is used. A shared or longer-lived
  deployment needs a production WSGI server, `ProxyFix`, and the outstanding
  controls in [invitation-integration.md](invitation-integration.md#security-review).
