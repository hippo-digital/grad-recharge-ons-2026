# ONS Well-being Survey

A Flask app that shows a short online version of the ONS personal well-being
questions to recruited participants, using the
[ONS Design System](https://service-manual.ons.gov.uk/design-system).
Participants sign in, answer four questions once, and their answers are saved.

> **Branch `integration/magic-link`: provisional integration candidate.**
> Participants sign in with **Isaac's participant ID and access code**
> (`feature/access-code-sign-in`, `6e200cf`), usually by opening the
> reusable sign-in link the recruitment company sends them. The app never
> asks for an email address. Not deployed. See
> [docs/invitation-integration.md](docs/invitation-integration.md).

## Team contributions

| Contributor | Work in this candidate |
|---|---|
| Isaac | Participant provisioning and sign-in credentials: participant IDs, access codes, Argon2id hashing, `authenticate()`, sign-in links, the generator CLI and its tests (`fb19a12`, `beca47b`, `6e200cf`; taken unchanged). Two-week expiry is in progress. |
| Sadeed | ONS questionnaire frontend: four questions, navigation, *Check your answers* and confirmation (`5f0846d`) |
| Farah | Passwordless authentication groundwork (`db6fb3b`, `a43c56d`, `c50abfa`): the Continue-before-sign-in idea for scanners, generic errors, and the passwordless generator that Isaac's access codes build on. Coordinating authentication with Isaac. |
| Kristina | Survey state, transactional submission and lockout, questionnaire integration, privacy and logging safeguards, sign-out and session revocation, statutory content and accessibility, and this integration (sign-in route on server-side sessions, persistent drafts, configuration, tests) |

## How participants sign in on this candidate

One method only: **participant ID and access code**. There is no email
field and no other sign-in.

1. Isaac's generator gives each participant a random ID (`K7QM-4XRP-9TBD`)
   and a 16-character access code (`8YES-SZEJ-V7M9-4YSE`, about 79 bits).
   Only an Argon2id hash of the code is stored. The recruitment company,
   which keeps names and email addresses, sends each participant their
   details and a sign-in link `<base>/sign-in?participant_id=…&access_code=…`.
2. The link opens the sign-in form **filled in**. Nothing happens until the
   participant selects **Start survey** (a POST with a form token), so link
   previews and email scanners cannot sign anyone in. Participants can also
   type the details; case, spaces and hyphens do not matter.
3. The app checks the code with Isaac's `authenticate()` and starts a
   **server-side session**. The cookie holds only a random reference. The
   session ends after 30 minutes without activity, 2 hours after sign-in, or
   on sign-out. A copied old cookie is refused.
4. The code is **not used up**. The same link signs the participant in again
   later or on another device, each time with a separate session. Unfinished
   answers are on the server, so they appear on every device.
5. The final submission is stored once. Any later attempt, from any device,
   shows *Already completed*. This comes from the submission record, not
   the `survey_completed` flag.

**Two-week expiry is not enforced yet: Isaac is adding it.** When a
participant record has `expires_at`, sign-in is refused after it and the
session never lasts past it. The session limits and the 30-day draft expiry (longer than the two-week
invitation, and the same as Isaac's)
are provisional and not stakeholder-approved
([docs/data-privacy.md](docs/data-privacy.md)).

## Requirements

- [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs the correct Python version for you.
- An internet connection. The pages get the ONS CSS, JavaScript and fonts from the ONS CDN.

## Install

```sh
uv sync
```

## Run the complete demonstration on your computer

The local demonstration needs no database and no secrets. It uses in-memory
storage and three fictional participants (`TEST-PART-AAAA`, `-BBBB`,
`-CCCC`). When the server starts, Isaac's code gives each one an access code
and sign-in link; only the hashes are stored. Everything is lost when the
server stops. No email is sent.

PowerShell:

```powershell
$env:SURVEY_LOCAL_DEMO = "1"
uv run flask --app survey run --debug --host 127.0.0.1 --port 5000
```

Bash:

```sh
SURVEY_LOCAL_DEMO=1 uv run flask --app survey run --debug --host 127.0.0.1 --port 5000
```

Then, in a browser on the same computer:

1. Open <http://127.0.0.1:5000>. A red *Local demonstration* banner shows on
   every page. The welcome page asks for nothing.
2. Select **Open the invitation links** in the banner
   (<http://127.0.0.1:5000/dev/invitations>). This page stands in for the
   recruitment company. Open the link for `TEST-PART-AAAA`: the sign-in form
   is filled in.
3. Select **Start survey**. You are signed in. Select **Start the survey**
   and answer two questions.
4. **Another device:** open the same link in a private window (or another
   browser) and select Start survey. The two answers are there. Answer the
   rest there, then **Submit answers**.
5. **One submission only:** back in the first window, go to *Check your
   answers* and submit: *Already completed* appears. Sign in again in a
   third window: *Already completed*.
6. **Sign out** ends that session only; the link still works.
7. **Wrong code:** change a character of the access code in the form and
   select Start survey: *The participant ID or access code is not correct.*
8. **Isolation:** sign in as `TEST-PART-BBBB`: participant A's answers are
   not shown.
9. **Closure:** on the invitations page select **Close the survey**.
   Participant B sees *Survey closed*; participant A still sees *Already
   completed*. **Open the survey** lets B submit.
10. **Public pages:** the footer links (accessibility statement, privacy
    notice, cookies) work signed in or out and do not change the session.

The demonstration only starts when `SURVEY_LOCAL_DEMO=1`, the app is in debug
mode and it is not running in GitHub Codespaces. The invitations page
answers only requests made directly from this computer, not through a proxy
or port forwarder. To stop it, stop the server and remove the variable
(`Remove-Item Env:SURVEY_LOCAL_DEMO` in PowerShell).

To use another port, also set `SURVEY_BASE_URL=http://127.0.0.1:<port>`.

## Run the app with real storage (isolated test environment)

Outside the demonstration and the tests, the app builds MongoDB-backed
sessions and drafts from the environment the first time they are needed.
Anything missing makes the affected page show *Service temporarily
unavailable*; nothing falls back to memory.

Sign-in checks the `participants` collection in `MONGODB_DATABASE` with
Isaac's `authenticate()`. Create fictional participants there with his
generator by passing that collection (see
[Create participant accounts](#create-participant-accounts)).

Use only an isolated MongoDB (a local replica set, never the shared survey
database), never live credentials.
Copy [.env.example](.env.example) to a file Git ignores, such as
`.env.local-test`, fill it in, and check it is ignored:

```sh
git check-ignore -v .env.local-test
uv run --env-file .env.local-test flask --app survey survey-state set fictional-survey open
uv run --env-file .env.local-test flask --app survey run --host 127.0.0.1 --port 5000
```

| Variable | Purpose |
|---|---|
| `FLASK_SECRET_KEY` | Signs the session cookie. 32+ random characters. |
| `SURVEY_ID` | The survey participants answer. |
| `SURVEY_BASE_URL` | Public HTTPS address used in the local demonstration's sign-in links (Isaac's generator uses `BASE_URL` or `--base-url`), for example `https://survey.example.invalid`. `http://` only for localhost in debug mode. No path. |
| `MONGODB_URI`, `MONGODB_DATABASE` | MongoDB with transactions (replica set). |
| `SURVEY_LOCAL_DEMO`, `SURVEY_DEMO_ENABLED` | Local development only. Never set in a hosted environment. |

This path has **not** been run during this integration: no MongoDB server
was available. It is covered by mocked adapter tests and the
pending real-database tests below.

## GitHub Codespaces

A proposed, untested set-up with MongoDB inside the codespace and private HTTPS forwarded ports is in
[docs/codespaces.md](docs/codespaces.md). It is documentation only: there is
no `.devcontainer/` folder, and nothing has been deployed.

## Run the tests

```sh
uv run pytest
```

The CI workflow (`.github/workflows/python-app.yml`) runs:

```sh
uv run --with flake8 flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics --exclude .venv
uv run --with black black --check .
uv run --with pytest --with pytest-cov pytest --cov=survey --cov-report=term-missing
uv run --with pip-audit pip-audit
```

Without the `SURVEY_TEST_MONGODB_*` variables, the three real MongoDB tests are
skipped, and without `MAGIC_LINK_TEST_MONGODB_*` the two pending session and
draft storage tests are skipped. The remaining tests use mocks, in-memory
stores or Flask rendering; passing them does not verify MongoDB
transactions, TTL deletion, or sign-in against a real `participants` collection.

On Windows, two tests in `tests/test_participants.py` fail: they check POSIX
owner-only permissions on the participant CSV, which Windows does not apply
(see [docs/data-privacy.md](docs/data-privacy.md#credential-csv-protection)).
They pass on Linux.

| Test file | Covers (no live database) |
|---|---|
| `tests/test_invitations.py` | The whole participant journey with Isaac's access codes: reuse across browsers, Argon2id hash only, link format, typed input normalised, missing and wrong details, link fills the form without signing in, form token, `survey_completed` not used for lockout, optional `expires_at` refused and capping the session, drafts across devices and concurrent answering, one submission from two devices (also simultaneous), no email field, sessions (idle, absolute, revocation, replay, fixation), navigation, lockout, closure, storage failures, public pages, logging, caching, no referrer and page structure. |
| `tests/test_participants.py` | Isaac's tests, unchanged: IDs, access codes, hashing, `authenticate()`, the generator CLI. |
| `tests/test_server_sessions.py` | The server-side session identity against the `ParticipantIdentity` contract. |
| `tests/test_mongo_sessions_drafts.py` | MongoDB session and draft adapters against mocks: indexes, expiry queries, per-answer atomic saves, upsert race retry, key and value checks, errors. |
| `tests/test_configuration.py` | `SURVEY_BASE_URL` validation, production composition that connects to nothing until needed, sign-in on the configured database's `participants` collection, fail-closed sign-in without MongoDB, in-memory services refused outside debug or testing. |
| `tests/test_local_demo.py` | The local demonstration: off by default, refused outside debug, in Codespaces, from other addresses and through proxies; the full journey with one link used twice. |
| `tests/test_mongo_auth_safety.py` | Guards for the pending session and draft database tests, using fakes. |
| `tests/test_mongo_auth_integration.py` | **Pending.** Real MongoDB tests of session expiry and concurrent drafts. Skipped until an authorised database exists ([tests/mongo_auth_safety.py](tests/mongo_auth_safety.py)). |
| `tests/test_log_privacy.py` | Request-log redaction, and the real sign-in route logging no access codes, hashes, IDs or session references. |
| `tests/test_survey_state.py` | Status precedence, storage failures, atomic submission through the service. |
| `tests/test_mongo_survey_state.py` | MongoDB adapter against a mocked database: unique index, insert-only submission, no overwrite, duplicate and closed rejection, transaction failure. |
| `tests/test_survey_state_cli.py` | `survey-state set` open/close, invalid input, missing configuration and storage errors, using a store double. |
| `tests/test_status_pages.py` | Already completed and Survey closed pages: status codes, `no-store`, and structural accessibility (language, title, skip link, single `main` and `h1`, assistive panel text, no submission controls). |
| `tests/test_survey_integration.py` | Helper responses and end-to-end lockout journeys with the in-memory store. |
| `tests/test_statutory_pages.py` | Accessibility statement, privacy notice and cookies pages: available without sign-in or storage, ONS layout and heading structure, footer links on every page type, one Sign out control, and no change to the session or draft answers. |
| `tests/test_demo.py` | Demonstration routes: disabled by default and outside development, local only, form token, and every demonstration journey. |
| `tests/test_mongo_safety.py` | Safety guards for the real database tests: exact database name, authorised user and roles, cleanup limits, and the order of checks, using a fake client. |
| `tests/test_mongo_integration.py` | Real MongoDB tests; skipped unless configured. Guarded by `tests/mongo_safety.py`. |

The page accessibility tests are structural only. Before release, also check
the pages manually with a screen reader, keyboard-only navigation and zoom.
[docs/statutory-content.md](docs/statutory-content.md) records the browser
and automated accessibility checks done so far, and what is still missing.

### Real MongoDB integration tests

The three tests in `tests/test_mongo_integration.py` cover persistence, closing
and reopening, unchanged submitted answers, simultaneous duplicate submissions
and closure racing with submission, using fictional IDs such as
`fictional-participant-a`. They do not test the authenticated web journey.

They may only use one authorised database through one authorised user, both set
in `tests/mongo_safety.py`:

| Setting | Value |
|---|---|
| Test database | `survey_state_test_kristina` |
| Test user | `survey-state-tests-kristina` |
| User's only role | `readWrite` on `survey_state_test_kristina` |

**Atlas setup.** In Database Access, create the user
`survey-state-tests-kristina`. Under Specific Privileges, grant only
`readWrite` on `survey_state_test_kristina`, with no built-in roles. Another
developer needs their own database and user, and a reviewed change to the
constants in `tests/mongo_safety.py`.

**Configuration.** Create `.env.test` in the repository root. Git ignores it.
Do not put the application `MONGODB_URI` in it.

```
SURVEY_TEST_MONGODB_URI=mongodb+srv://survey-state-tests-kristina:<password>@<cluster-host>/?retryWrites=true&w=majority
SURVEY_TEST_MONGODB_DATABASE=survey_state_test_kristina
```

**Safety checks.** Each test does the following, in order, and stops with an
error at the first failure:

1. Fails if only one variable is set, if the database name is not exactly
   `survey_state_test_kristina`, if it matches `MONGODB_DATABASE`, or if the
   test URI equals `MONGODB_URI`. Error messages never include the URI.
2. Runs the read-only `connectionStatus` command. Fails unless the only
   connected user is `survey-state-tests-kristina`, its only role is
   `readWrite` on the test database, and every privilege is limited to that
   database.
3. Lists the test database's collections. Fails without dropping anything if
   any collection other than `survey_states` or `survey_submissions` exists.
4. Drops those two collections, runs the test, then checks and drops them
   again. A database is never dropped.

**Atlas role check.** In the Atlas "Add New Database User" form, *Read and
write to any database* may be preselected under Built-in Role. Remove it.
Adding a Specific Privilege does not replace it, so the user would keep
`readWriteAnyDatabase` and could change `ons_wellbeing_survey`. The safety
check refuses that role. Changes to a user's roles can take up to 30 seconds
on Free clusters.

**Preflight (read-only).** Before running any test, check the configuration
and the user's roles and privileges. This only runs `connectionStatus`; it
writes nothing and never prints the URI or password. It prints `OK`, or one
error listing every refused role and privilege:

```sh
uv run --env-file .env.test python -c "import os; from pymongo import MongoClient; from tests.mongo_safety import check_configuration, verify_authorised_user; uri, name = check_configuration(os.environ); c = MongoClient(uri, serverSelectionTimeoutMS=5000); verify_authorised_user(c); print('OK: roles and privileges limited to', name); c.close()"
```

**Run.** pytest and `uv run` do not load `.env` themselves. `--env-file` loads
only `.env.test`. Run the tests only after the preflight prints `OK`, one at a
time, not in parallel:

```sh
git check-ignore -v .env.test
uv run --env-file .env.test pytest tests/test_mongo_integration.py -v -rs -p no:cacheprovider -k persistence
uv run --env-file .env.test pytest tests/test_mongo_integration.py -v -rs -p no:cacheprovider
```

After a run, `survey_state_test_kristina` should contain no collections.

**Verified result.** On 3 December 2026, at commit `62ca823` (before
`origin/main` was merged), with the preflight printing `OK`:

| Check | Result |
|---|---|
| `tests/test_mongo_integration.py` against `survey_state_test_kristina` | 3 passed, 0 skipped |
| Full suite with `.env.test` loaded | 192 passed, 0 failed, 0 skipped |
| Collections left in `survey_state_test_kristina` afterwards | none (`[]`) |

This confirms the adapter's transactions, insert-only submission and
concurrency behaviour against a real Atlas cluster. It does not test the
authenticated web journey, which is not connected yet. Run the real tests again
after changes to `survey/mongo_survey_state.py` or `tests/mongo_safety.py`.

## Survey state demonstration (local development only)

A demonstration of survey state and submission lockout, from before
MongoDB, authentication and the questionnaire were integrated. It is **not** the
participant journey; for that, see
[Run the complete demonstration on your computer](#run-the-complete-demonstration-on-your-computer). It has no sign-in and uses a simplified stand-in
questionnaire. Its three fictional participants and their answers are held in
memory and are lost when the server stops or reloads. It never connects to
MongoDB.

### Launch

PowerShell:

```powershell
$env:SURVEY_DEMO_ENABLED = "1"
uv run flask --app survey run --debug
```

Bash:

```sh
SURVEY_DEMO_ENABLED=1 uv run flask --app survey run --debug
```

Open <http://127.0.0.1:5000/demo/>. Every demonstration page shows a red
"Development demonstration" banner. The homepage at `/` is unchanged.

To turn the demonstration off, stop the server and remove the variable. In
PowerShell, run `Remove-Item Env:SURVEY_DEMO_ENABLED`.

### Safeguards

- The `/demo` routes are only registered when `SURVEY_DEMO_ENABLED` is exactly
  `1` **and** the app is in debug or testing mode. Otherwise they return 404,
  and the app logs a warning if the variable is set without debug mode. Never
  set this variable in a deployed environment.
- Requests from addresses other than `127.0.0.1` or `::1` get a 404, and so
  do requests that came through a proxy or port forwarder (`X-Forwarded-*` or
  `Forwarded` headers) or any request when `CODESPACES=true`.
- Every state-changing action is a POST that needs a random form token, created
  when the server starts. Requests without it get a 400.
- The in-memory store exists only inside the demonstration. The real
  application never falls back to it.

### Demonstration steps

1. **Successful submission:** as Participant A, select *Start the survey as
   Participant A*, keep the sample answers and select *Save and submit*. The
   *Answers submitted* confirmation appears.
2. **Duplicate submission:** select *Back to demonstration controls*, then
   *Submit the same answers again*. *Already completed* appears.
3. **Attempted modification:** select *Try to change the submitted answers*.
   *Already completed* appears, and the stored answers table on the controls
   page still shows the original answers.
4. **Returning completed participant:** act as Participant B, then act as
   Participant A again, and select *Start the survey*. *Already completed*
   appears instead of the questionnaire.
5. **Survey closed:** act as Participant B and select *Close the survey*.
   Select *Start the survey*. *Survey closed* appears (HTTP 403), and
   Participant B stays *Not submitted*.
6. **Completed takes precedence:** with the survey still closed, act as
   Participant A and select *Start the survey*. *Already completed* appears,
   not *Survey closed*.
7. **Reopening:** select *Open the survey*. Participant B can now submit.
   Participant A is still locked.
8. **Reset:** select *Reset demonstration data*. The survey reopens, all
   submissions are removed and Participant A is selected.

Entering a value outside 0 to 10 shows an ONS error panel, and nothing is
submitted.

## Create participant accounts

Isaac's generator (`6e200cf`, unchanged):

```sh
uv run python -m survey.generate_participants --batch wave-1 --base-url https://<survey-address>
```

| Option | Meaning |
|---|---|
| `--batch` | Required. A label for this batch, for example `wave-1`. Letters, digits, `-` and `_`. |
| `--base-url` | The start of the sign-in links. The default is `BASE_URL`. |
| `--count` | The number of accounts. The default is 1000. |
| `--output` | The CSV file to write. The default is `output/participants-<batch>-<time>.csv`. |

It saves `participant_id`, `access_code_hash` (Argon2id), `batch`,
`created_at` and `survey_completed`, and writes a CSV with `participant_id`,
`access_code`, `sign_in_link` and `batch`. **The CSV holds working
credentials**: share it only through an approved channel and delete it after
use. It uses `survey/database.py`, whose database name is fixed
(`ons_wellbeing_survey`): do not run it against the shared database while
testing. Call `main(argv, collection=...)` with an isolated collection
instead.

## Project structure

| Path | Contents |
|---|---|
| `survey/__init__.py` | The app factory, `create_app()`. |
| `survey/routes.py` | The pages and navigation routes of the app. |
| `survey/questions.py` | The fixed questionnaire wording and scale anchors. |
| `survey/survey_state.py` | State outcomes, persistence interface and service. |
| `survey/mongo_survey_state.py` | MongoDB adapter and environment configuration factory. |
| `survey/survey_integration.py` | Status responses and final-questionnaire submission helpers. |
| `survey/survey_state_cli.py` | Registered `survey-state set` operator command. |
| `survey/journey.py` | Wires the participant journey's services and checks its configuration. |
| `survey/participant_identity.py` | Interface for the signed-in participant's ID; fails closed by default. |
| `survey/drafts.py` | Interface for server-side draft answers. |
| `survey/csrf.py` | Form tokens for the questionnaire forms. |
| `survey/log_privacy.py` | Removes query strings, which carry access codes from sign-in links, from request logs. |
| `survey/demo.py` | Local-development demonstration of survey state; disabled by default. |
| `survey/templates/` | The page templates, including the home page and questionnaire flow. |
| `survey/templates/demo/` | Templates used only by the demonstration. |
| `survey/templates/base.html` | The base layout. All pages extend it. |
| `survey/templates/index.html` | The participant welcome page. |
| `survey/templates/already_completed.html` | Completed-participant status page. |
| `survey/templates/survey_closed.html` | Closed-survey status page. |
| `survey/templates/service_unavailable.html` | Service-unavailable page (HTTP 503). |
| `survey/templates/sign_in_required.html` | Shown when nobody is signed in (HTTP 401). |
| `survey/templates/sign_out.html`, `signed_out.html`, `sign_out_failed.html` | Sign-out confirmation, signed-out and failed sign-out pages. |
| `survey/templates/content/` | Draft accessibility statement, privacy notice and cookies pages, linked from the footer. |
| `docs/data-privacy.md` | Participant data, logging, sessions and open privacy decisions. |
| `docs/statutory-content.md` | The statutory pages: decisions that need approval, cookies found, accessibility checks. |
| `survey/design_system/` | The ONS Design System templates. Don't edit these files. |
| `survey/generate_participants.py` | Isaac's generator: accounts with access codes and a CSV of sign-in details. |
| `survey/auth/passwords.py` | Argon2id password hashing from the earlier generator. Not used on this candidate; kept for a credentials-based candidate. |
| `survey/auth/participants.py`, `passwords.py` | Isaac's participant IDs, access codes, Argon2id hashing and `authenticate()` (unchanged from `6e200cf`). |
| `survey/auth/routes.py` | Checkpoint file, not registered; Isaac's version of `/sign-in` is replaced by the integrated route. |
| `survey/invitations.py` | `CredentialVerifier`, `InvitationGrant`, Isaac's `authenticate()` over a collection, and the in-memory participants collection for tests and the demonstration. |
| `survey/invitation_routes.py`, `survey/templates/invitation/sign_in.html` | `/sign-in`: Isaac's form with a form token, starting a server-side session. |
| `survey/server_sessions.py`, `survey/mongo_sessions.py` | Revocable server-side sessions, independent of the sign-in method. |
| `survey/mongo_drafts.py` | Server-side draft answers. |
| `survey/composition.py`, `survey/settings.py` | Production services from the environment; configuration checks. |
| `survey/local_demo.py` | Local demonstration with fictional participants and sign-in links; disabled by default. |
| `docs/invitation-integration.md` | What was taken from Isaac and why, the interface, expiry coordination, findings and outstanding controls. |
| `docs/codespaces.md` | Proposed Codespaces set-up (untested). |
| `scripts/update_design_system.py` | Downloads a different version of the Design System templates. |
| `tests/` | The tests. `conftest.py` has the `app` and `client` fixtures. |
| `.github/workflows/` | CI workflow location; Isaac owns CI integration. |

## Add a page

1. Add a route to `survey/routes.py`.
2. Add a template to `survey/templates/`. The template extends `base.html`, sets `page_title` and puts the page content in the `main` block.
3. Add a test to `tests/`.

## Use the ONS Design System

The Design System components are Jinja macros. Each component has a page in the [Design System documentation](https://service-manual.ons.gov.uk/design-system), with examples. There are also pages which document [patterns](https://service-manual.ons.gov.uk/design-system/patterns) of how components can be used together.

To use a component, import its macro from `components/<name>/_macro.njk`. For example, [`index.html`](survey/templates/index.html) uses the [panel](https://service-manual.ons.gov.uk/design-system/components/panel) component:

```jinja
{% from "components/panel/_macro.njk" import onsPanel %}

{% call onsPanel({ "variant": "info" }) %}
    <p>Some information.</p>
{% endcall %}
```

The documentation shows the examples in Nunjucks. The syntax is almost the same as Jinja, so you can usually copy the examples.

### Change the Design System version

The app uses Design System version 73.13.1. The version is in two places: the templates in `survey/design_system/`, and the CSS and JavaScript from the CDN. The templates set the CDN version, so the two versions are always the same.

To change the version, run this command with a version from the [Design System releases](https://github.com/ONSdigital/design-system/releases):

```sh
uv run python scripts/update_design_system.py <version>
```

Then run the tests and look at the pages. A new version can change the macro parameters.

## Survey state integration

`survey/survey_state.py` defines `SurveyStateService` and the
`SurveyStateStore` persistence interface. `get_status(survey_id, participant_id)`
returns `ELIGIBLE`, `COMPLETED`, `CLOSED`, or `STORAGE_FAILURE`; completed
participants take precedence over a closed survey. This status is for display
only, not authorization to submit. `submit_final_answers(survey_id,
participant_id, answers)` returns `SUBMITTED`, `COMPLETED`, `CLOSED`, or
`STORAGE_FAILURE`.

`MongoSurveyStateStore` implements this persistence interface. It creates a
unique index on `(survey_id, participant_id)` and uses a transaction to check
completion and availability before inserting the answers and a UTC submission
timestamp. The transaction writes the same survey-state document as the
open/close operation so concurrent closure conflicts with submission. Existing
submissions are never updated through this adapter. Completion is represented
by the submitted record, rather than a separate flag to update later.

### MongoDB configuration and lifecycle

The adapter needs MongoDB with transaction support, such as a replica set.
Configure the following environment variables in the process running Flask or
the operator CLI:

| Variable | Purpose |
|---|---|
| `MONGODB_URI` | Shared application connection URI, the same variable `survey/database.py` reads. |
| `MONGODB_DATABASE` | Database name within that connection. Required; there is no default. |
| `FLASK_SECRET_KEY` | Signs the session cookie. At least 32 random characters, for example from `python -c "import secrets; print(secrets.token_hex(32))"`. Required for the questionnaire; there is no default. |
| `SURVEY_ID` | The survey the questionnaire submits to. Required for the questionnaire; there is no default. Use the ID given to `survey-state set`. |
| `SURVEY_TEST_MONGODB_URI` | Separate test connection for `survey-state-tests-kristina`; used only by the real database tests. Never point it at the shared database. |
| `SURVEY_TEST_MONGODB_DATABASE` | Must be exactly `survey_state_test_kristina`. |

Provide credentials through a local `.env` file (ignored by git) or the team's
secrets mechanism; do not commit them or paste credential-bearing URIs into
shared documentation. The `flask` command loads `.env` automatically because
`python-dotenv` is installed, so the operator CLI picks these variables up from
it. The factory reads the process environment directly. Setting Flask config
keys with these names alone does not configure it.

`survey/database.py` currently uses a fixed database name,
`ons_wellbeing_survey`. Until it also reads `MONGODB_DATABASE`, set
`MONGODB_DATABASE=ons_wellbeing_survey` so that both modules use the same
database. Do not put `SURVEY_DEMO_ENABLED` in `.env`. The application account must be
able to create the unique index and read/write the two collections.

The stored records are:

| Collection | Fields |
|---|---|
| `survey_states` | `_id` (survey ID), `is_open` (boolean), `write_version` (transaction guard). |
| `survey_submissions` | `survey_id`, `participant_id`, `answers`, `submitted_at` (plus MongoDB `_id`). |

Once configuration is available, compose the existing components:

```python
from survey.mongo_survey_state import create_mongo_store_from_env
from survey.survey_state import SurveyStateService

store = create_mongo_store_from_env()
service = SurveyStateService(store)
```

The app creates this service from the environment the first time a signed-in
participant needs it, and reuses it for the life of the worker. If construction
raises `SurveyStorageError`, for example because a variable is missing or index
creation fails, the page shows *Service temporarily unavailable* and the next
request tries again. There is no in-memory fallback. In testing mode the app
never creates it; tests pass their own service to `create_app`.

Agree one survey ID across the CLI and both developers' routes. Missing or
invalid survey availability fails with a storage error; it does not default to
open. Create the state using the operator command before serving participants.

### Operator open/close commands

With application database configuration set, a trusted operator can run:

```sh
uv run flask --app survey survey-state set wellbeing closed
uv run flask --app survey survey-state set wellbeing open
uv run flask --app survey survey-state set wellbeing closed
```

Replace `wellbeing` with the agreed survey ID. The first command creates the
state if needed. Reopening does not remove submissions or unlock completed
participants. Access to this command and its database credentials is an
operator responsibility; there is no participant-facing open/close endpoint.

## Differences from the statutory checkpoint (`31f41d4`)

- Sign-in with Isaac's participant ID and access code (`/sign-in`, filled in
  by the sign-in link) on server-side sessions with a form token, and a
  participant welcome page. No email is collected.
- Isaac's participant, access-code and generator code from `6e200cf`,
  unchanged; `survey/auth/tokens.py` and `services.py` removed as on his branch.
- Production implementations of `ParticipantIdentity` (server-side sessions,
  capped at a record's `expires_at`) and `DraftStore` (MongoDB), created from
  the environment on first use.
- A local demonstration with fictional participants and sign-in links;
  `/demo` also refuses proxied requests.
- The draft privacy notice and cookies page describe access-code sign-in,
  with the decisions still marked *Not yet agreed*.
- Unchanged: the questionnaire routes and templates, answer validation, survey
  state, MongoDB submission transaction, lockout, closure, form tokens, log
  redaction, cookie settings, sign-out contract and statutory pages.

## Limitations and decisions still needed

- **Two-week expiry:** not enforced in `6e200cf`; Isaac is adding it. This
  candidate honours a record's `expires_at` if present. Field name and start
  point to agree with Isaac.
- **Isaac's `routes.py`:** not used; agree with Isaac that the integrated
  route replaces it, so `/sign-in` is defined once.
- **Reusable codes are long-lived bearer credentials:** anyone with a
  participant's link or code can open their unfinished answers. There is no
  revocation yet.
- **Retention and lifetimes:** session and draft periods are provisional
  ([docs/data-privacy.md](docs/data-privacy.md)).
- **Not tested for real:** MongoDB sessions and drafts (pending tests),
  sign-in against a real `participants` collection, the Codespaces set-up, and a browser
  accessibility check of the new pages (only structural tests and an HTTP
  check).
- **Outstanding security controls:** proxy configuration, CSP and HSTS
  ([docs/invitation-integration.md](docs/invitation-integration.md#security-review)).
- **CI:** no GitHub Actions run has been made for this branch.

### Farah: authentication handoff

Sign-in is Isaac's access code (`6e200cf`). His `authenticate()` is called
through `CredentialVerifier.verify(participant_id, access_code)`
(survey/invitations.py), and `survey/invitation_routes.py` starts the
session with `ServerSessionIdentity.start_session(participant_id,
not_after=expires_at)`. In any case:

- Supply a stable, trusted `participant_id` after successful sign-in, using
  the same identifier when a participant returns. Agree its string
  representation with the questionnaire and persistence code.
- Obtain the identifier from verified authentication/session state, not a
  submitted form or query parameter. The state helper does not authenticate it.
- Provide it through a `ParticipantIdentity` (see *Participant journey*
  below). The questionnaire routes already call
  `check_participant_status(service, survey_id, participant_id)` on every
  page. Any other protected page should do the same: return a response when
  one is provided; only `None` means the caller should continue.

```python
from survey.survey_integration import check_participant_status

# service, survey_id and participant_id come from the agreed integration.
response = check_participant_status(service, survey_id, participant_id)
if response is not None:
    return response
# Continue the authenticated route.
```

Farah's database handoff must also confirm the connection configuration,
transaction support, access permissions and shared collection/identifier
contract. The adapter's submitted record is the completion lookup source.

### Sadeed: questionnaire handoff

- Use Farah's trusted `participant_id` and the same survey ID and service.
- Own the four fixed question keys, server-side validation of 0–10 responses,
  agreed blank-answer behaviour, and edits to draft answers before final Save.
- On final Save, pass the complete validated answer mapping to
  `submit_questionnaire(service, survey_id, participant_id, answers)`. The
  helper checks exactly four nonempty string keys; it does not validate the
  question identities or response values.
- Use this call as the final persistence boundary. Do not save answers or set
  a separate completion flag before or after it. A prior eligibility check is
  for display and cannot authorize the final write.
- Handle the returned outcome as below. Only show success after `SUBMITTED`.

| Outcome | Route behaviour |
|---|---|
| `SUBMITTED` | Navigate to the questionnaire's confirmation page. |
| `COMPLETED` | Return `status_response(outcome)` to show Already completed. |
| `CLOSED` | Return `status_response(outcome)` to show Survey closed (HTTP 403). |
| `STORAGE_FAILURE` | Return an unavailable response (HTTP 503); preserve draft answers and do not claim success. |

Import `submit_questionnaire` and `status_response` from
`survey.survey_integration`, and `SurveyOutcome` from `survey.survey_state`.
Terminal helper responses use `Cache-Control: no-store`.

A submission storage failure can mean the commit outcome is unknown, not that
the write definitely failed. Do not automatically resubmit, clear answers, or
mark the participant incomplete. Reconcile stored completion after recovery
before deciding what the participant should see next.

### Participant journey (provisional)

`survey/routes.py` connects Sadeed's questionnaire pages to the survey state
service. Each questionnaire page:

1. Shows *Service temporarily unavailable* (HTTP 503) if `FLASK_SECRET_KEY`
   (32 characters or more), `SURVEY_ID`, the draft store or the survey state
   service is unavailable.
2. Shows *Sign in required* (HTTP 401) unless the identity provider returns a
   participant ID.
3. Refuses a form without this session's form token (HTTP 400).
4. Calls `check_participant_status`, so completed participants see *Already
   completed* and everyone else sees *Survey closed* when the survey is closed.

Answers must be a whole number from 0 to 10, sent as `0` to `10`. Anything
else shows the ONS error message with HTTP 400 and saves nothing. Participants
answer the questions in order, can go back and change answers, and review them
on *Check your answers*. *Submit answers* checks all four saved answers again
and passes them to `submit_questionnaire`. Values posted with that form are
ignored. *Your answers have been submitted* appears only once the participant's
submission is stored.

Three parts are interfaces, so the team can decide how they work:

| Part | Interface | Default until agreed |
|---|---|---|
| Who is signed in, and signing out | `ParticipantIdentity` in `survey/participant_identity.py` (`current_participant_id()` and `end_session()`), passed as `create_app(identity=...)` | Access-code candidate: `ServerSessionIdentity` (`survey/server_sessions.py`) with MongoDB sessions. In testing mode: `AuthenticationNotConfigured`, nobody is signed in. |
| Draft answers | `DraftStore` in `survey/drafts.py`, passed as `create_app(draft_store=...)` | Access-code candidate: `MongoDraftStore` (`survey/mongo_drafts.py`). In testing mode: none, so the questionnaire is unavailable. |
| Form tokens | `survey/csrf.py`, no extra dependency | Enabled. Flask-WTF could replace it. |

Draft answers are well-being data, so they are never stored in Flask's session
cookie, which the browser can decode. The cookie holds only the form token.
On the access-code candidate it also holds a random session reference, which
the server looks up on every request. It is `Secure`, `HttpOnly` and
`SameSite=Lax`, and lasts until the browser closes; the server ends the
session itself after the provisional idle and absolute limits.

Questionnaire responses, including redirects and error pages, are sent with
`Cache-Control: no-store`. Storage errors are logged by exception type only,
for example `SurveyStorageError <- OperationFailure`, because driver messages
can quote participant IDs or connection details.

#### Signing out

Every page shown to a signed-in participant, including the homepage and the
status and unavailable pages, shows **Sign out**. The link goes to
`/sign-out`, a confirmation page. Only its form, a POST with the form token,
signs out. Signing out needs only `FLASK_SECRET_KEY` and the identity
provider, not the survey or draft storage. It calls the identity provider's
`end_session()`, which must revoke the session on the server, because
clearing a cookie does not stop a copied cookie being replayed. If
`end_session()` fails, the participant sees *Sign-out could not be completed*,
never *You have signed out*. Drafts are kept after signing out until retention
is agreed. See [docs/data-privacy.md](docs/data-privacy.md).

#### Outstanding privacy requirements for draft answers

The current code deletes a participant's drafts only after a successful
submission. It keeps them after *Survey closed*, *Already completed* and storage
failures, so the participant can retry, and it never expires them. Before
release, the team must agree and implement:

| Requirement | Question to agree |
|---|---|
| Expiry | How long an unfinished draft is kept, for example a fixed period after the last change, and how expiry is enforced (such as a MongoDB TTL index). |
| Deletion after completion | Whether drafts are deleted when submission returns *Already completed*, and whether a failed clear after submission is retried. |
| Deletion on closure | Whether all drafts are deleted when the survey closes, or kept in case it reopens. |
| Deletion on request | How a participant's drafts are found and deleted if they withdraw or ask for their data to be erased. |
| Retention and backups | Whether drafts appear in database backups or exports, and for how long. |
| Access | Which accounts and people can read draft answers, and how access is logged. |
| Session lifetime | How long a signed-in session lasts, and whether drafts outlive it. |

Record the agreed retention in the project's data protection documentation.

The in-memory doubles in `tests/journey_doubles.py` and `FakeStore` in
`tests/conftest.py` are marked `test_only`. `create_app` raises an error if
they are passed without `TESTING`. There is no test sign-in route.

The question keys (`life_satisfaction`, `worthwhile`, `happiness`, `anxiety`)
are provisional and need team agreement.

### Remaining integration verification

Farah owns provisioning and authentication; Sadeed owns the
questionnaire. Their routes and the shared service lifecycle still need to be
connected. The real database tests pass (see *Verified result* above). Next,
verify the authenticated journey, returning completed users,
duplicate Save, closure before Save, and failure recovery. Isaac owns the CI
pipeline; this branch's local test result does not establish the result of an
integrated CI run.

Integration checklist:

1. Farah confirms the replica-set connection, database name, account
   permissions and `participant_id` format, and provides a dedicated test URI.
2. Done on 3 December 2026: the three real MongoDB integration tests passed,
   with none skipped. Run them again after changes to the adapter or guards.
3. Agree the survey ID and create its state with `survey-state set <id> open`
   in each environment.
4. Done provisionally: the app creates one `SurveyStateService` per worker.
5. Provisionally done on `integration/magic-link`: `ServerSessionIdentity`
   behind Isaac's reusable access codes. Two-week expiry is still to come
   from Isaac.
6. Done provisionally: the questionnaire calls `submit_questionnaire` and
   handles every outcome. Agree the question keys and blank-answer behaviour.
7. Provisionally implemented on `integration/magic-link` (`MongoDraftStore`,
   30-minute idle and 2-hour sessions, 30-day draft expiry). Agree the
   lifetimes and the draft privacy requirements above.
8. Verify the journeys in a browser against the test database: first
   submission, returning completed participant, double Save, closure before
   Save, reopening, and database unavailable.
