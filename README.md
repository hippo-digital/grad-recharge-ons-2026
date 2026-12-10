# ONS Well-being Survey

This is a small Flask app for the ONS Well-being Survey project. It uses the page layout of the [ONS Design System](https://service-manual.ons.gov.uk/design-system).

The app contains:

- A Flask app factory.
- The ONS Design System page layout, with a header and footer.
- A questionnaire flow with four questions, an answer summary and a confirmation page.
- Survey state decisions, status templates and authentication/questionnaire integration helpers.
- A MongoDB adapter for final submissions and an operator CLI for opening and closing a survey.
- Unit and rendering tests, plus optional real MongoDB integration tests.

The web app serves the sign-in page, the questionnaire and the example home
page. Participants sign in with a participant ID and access code, answer the
four questions, and submit once. Draft answers are kept in MongoDB until they
submit. See [How participants sign in](#how-participants-sign-in) and
[Participant journey (provisional)](#participant-journey-provisional).

## Requirements

- [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs the correct Python version for you.
- An internet connection. The pages get the ONS CSS, JavaScript and fonts from the ONS CDN.

## Install

```sh
uv sync
```

## Run the app

```sh
uv run flask --app survey run --debug
```

Open <http://127.0.0.1:5000> in a browser.

The `--debug` option reloads the app when you change the code. Use it only on your computer.

## Run the tests

```sh
uv run pytest
```

Without the `SURVEY_TEST_MONGODB_*` variables, the three real MongoDB tests are
skipped.
The remaining tests use mocks, an in-memory fake, or Flask rendering; passing
them does not verify MongoDB transactions or concurrent submissions.

| Test file | Covers (no live database) |
|---|---|
| `tests/test_survey_state.py` | Status precedence, storage failures, atomic submission through the service. |
| `tests/test_mongo_survey_state.py` | MongoDB adapter against a mocked database: unique index, insert-only submission, no overwrite, duplicate and closed rejection, transaction failure. |
| `tests/test_survey_state_cli.py` | `survey-state set` open/close, invalid input, missing configuration and storage errors, using a store double. |
| `tests/test_status_pages.py` | Already completed and Survey closed pages: status codes, `no-store`, and structural accessibility (language, title, skip link, single `main` and `h1`, assistive panel text, no submission controls). |
| `tests/test_survey_integration.py` | Helper responses and end-to-end lockout journeys with the in-memory store. |
| `tests/test_demo.py` | Demonstration routes: disabled by default and outside development, local only, form token, and every demonstration journey. |
| `tests/test_mongo_safety.py` | Safety guards for the real database tests: exact database name, authorised user and roles, cleanup limits, and the order of checks, using a fake client. |
| `tests/test_mongo_integration.py` | Real MongoDB tests; skipped unless configured. Guarded by `tests/mongo_safety.py`. |

The page accessibility tests are structural only. Before release, also check
the pages manually with a screen reader, keyboard-only navigation and zoom.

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

A demonstration of survey state and submission lockout, for use before
MongoDB, authentication and the questionnaire are integrated. It is **not** the
participant journey. It has no sign-in and uses a simplified stand-in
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
- Requests from addresses other than `127.0.0.1` or `::1` get a 404.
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

## Settings

Put these in a `.env` file in the project folder. Git ignores it, so it is never committed.

| Setting | Example | Used for |
|---|---|---|
| `MONGODB_URI` | `mongodb+srv://user:pass@cluster.mongodb.net/` | The database connection |
| `MONGODB_DATABASE` | `ons_wellbeing_survey` | The database name. Participants, survey state and draft answers all use it. |
| `FLASK_SECRET_KEY` | 64 random characters | Signs the session cookie. At least 32 characters: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `SURVEY_ID` | `wellbeing` | Which survey the questionnaire submits to. Open it once with `uv run flask --app survey survey-state set wellbeing open`. |
| `BASE_URL` | `http://localhost:5000` | The start of each sign-in link. In Codespaces, use the forwarded address, for example `https://<name>-5000.app.github.dev`. In production, use the real address. |

Without `FLASK_SECRET_KEY`, `SURVEY_ID`, `MONGODB_DATABASE` or an open survey, the sign-in and question pages show *Service temporarily unavailable*.


## Create participant accounts

The survey operations team creates participant accounts in batches. The recruitment team then emails each participant their sign-in details. The app stores no email addresses.

```sh
uv run python -m survey.generate_participants --batch wave-1
```

| Option | Meaning |
|---|---|
| `--batch` | Required. A label for this batch, for example `wave-1`. Letters, digits, `-` and `_`. |
| `--base-url` | The start of the sign-in links. The default is `BASE_URL` from `.env`. |
| `--count` | The number of accounts. The default is 1000. |
| `--output` | The CSV file to write. The default is `output/participants-<batch>-<time>.csv`. |

The tool:

- Gives each participant a random participant ID, for example `K7QM-4XRP-9TBD`, and a random access code, for example `8YES-SZEJ-V7M9-4YSE`. They do not use characters that are easy to confuse (`0`/`O`, `1`/`I`/`L`).
- Saves each account in the `participants` collection: `participant_id`, `access_code_hash` (Argon2id), `batch` and `created_at`. The database never holds a plaintext access code. Whether a participant has submitted is kept in `survey_submissions`, not here.
- Writes a CSV with the columns `participant_id`, `access_code`, `sign_in_link` and `batch`.

Each run adds a new batch. It does not change existing accounts. 1000 accounts take about 40 seconds.

**The CSV contains access codes, and each sign-in link contains one.** Anyone with a link can sign in as that participant. Only the file's owner can read it, and `output/` is in `.gitignore`. Share it only through an approved secure channel, and delete it after use. If you lose it, you cannot get the codes back from the database. Create a new batch instead.

## How participants sign in

1. The participant opens their sign-in link. The sign-in page opens with the participant ID and access code filled in.
2. They select **Start survey**. If the link doesn't work, they can type the ID and code from the email instead. Lower case, spaces and missing hyphens are fine.
3. The app checks the code against the hash, starts a new session and goes to the first question.

A participant can sign in again to finish later: their answers so far are kept. After they submit, the questions show *Already completed*. If the survey is closed, they show *Survey closed*.

The sign-in form uses the same form token as the questionnaire (`survey/csrf.py`). The session cookie is `Secure`, so use the `https://` Codespaces address, or `http://localhost:5000`, which browsers treat as secure.

Before the first participant signs in, open the survey once:

```sh
uv run flask --app survey survey-state set wellbeing open
```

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
| `survey/auth/identity.py` | The signed-in participant's ID, from the session the sign-in page created. |
| `survey/auth/routes.py` | The sign-in page. |
| `survey/drafts.py` | Interface for server-side draft answers. |
| `survey/mongo_drafts.py` | Draft answers in MongoDB, deleted after submission or after 30 days unchanged. |
| `survey/csrf.py` | Form tokens for the questionnaire forms. |
| `survey/demo.py` | Local-development demonstration of survey state; disabled by default. |
| `survey/templates/` | The page templates, including the home page and questionnaire flow. |
| `survey/templates/demo/` | Templates used only by the demonstration. |
| `survey/templates/base.html` | The base layout. All pages extend it. |
| `survey/templates/index.html` | The example page. |
| `survey/templates/already_completed.html` | Completed-participant status page. |
| `survey/templates/survey_closed.html` | Closed-survey status page. |
| `survey/templates/service_unavailable.html` | Service-unavailable page (HTTP 503). |
| `survey/templates/sign_in_required.html` | Shown when nobody is signed in (HTTP 401). |
| `survey/design_system/` | The ONS Design System templates. Don't edit these files. |
| `survey/generate_participants.py` | The tool that creates participant accounts and the CSV of sign-in details. |
| `survey/auth/participants.py` | Generates participant IDs, access codes and sign-in links, and checks codes at sign-in. |
| `survey/auth/passwords.py` | Hashes and checks access codes with Argon2id. |
| `survey/auth/routes.py` | The sign-in page. |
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

### Farah: authentication handoff

Done: participants sign in with a participant ID and access code
(`survey/auth/routes.py`), and `SessionParticipantIdentity`
(`survey/auth/identity.py`) is the app's default `ParticipantIdentity`. It
follows the points below:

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
| Who is signed in | `ParticipantIdentity` in `survey/participant_identity.py`, passed as `create_app(identity=...)` | `SessionParticipantIdentity`: the participant the sign-in page verified. |
| Draft answers | `DraftStore` in `survey/drafts.py`, passed as `create_app(draft_store=...)` | `MongoDraftStore` (`survey_drafts` collection). In testing mode, none: tests inject a double. |
| Form tokens | `survey/csrf.py`, no extra dependency | Enabled. Flask-WTF could replace it. |

Draft answers are well-being data, so they are never stored in Flask's session
cookie, which the browser can decode. The cookie holds only the form token.
It is `Secure`, `HttpOnly` and `SameSite=Lax`. Its lifetime is Flask's default
(until the browser closes) until the team agrees one.

Questionnaire responses, including redirects and error pages, are sent with
`Cache-Control: no-store`. Storage errors are logged by exception type only,
for example `SurveyStorageError <- OperationFailure`, because driver messages
can quote participant IDs or connection details.

#### Outstanding privacy requirements for draft answers

The current code deletes a participant's drafts only after a successful
submission. It keeps them after *Survey closed*, *Already completed* and storage
failures, so the participant can retry. MongoDB deletes any draft not changed
for 30 days (`DRAFT_EXPIRY_DAYS` in `survey/mongo_drafts.py`); this is a
provisional default. Before release, the team must agree and implement:

| Requirement | Question to agree |
|---|---|
| Expiry | Provisionally 30 days after the last change, through a MongoDB TTL index. Agree the period. |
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
5. Done: `SessionParticipantIdentity` reads the participant the sign-in page verified.
6. Done provisionally: the questionnaire calls `submit_questionnaire` and
   handles every outcome. Agree the question keys and blank-answer behaviour.
7. Done provisionally: `MongoDraftStore` keeps drafts in `survey_drafts`,
   deletes them after submission, and lets MongoDB delete any draft not
   changed for 30 days. Still to agree: the session lifetime and the other
   draft privacy requirements above.
8. Verify the journeys in a browser against the test database: first
   submission, returning completed participant, double Save, closure before
   Save, reopening, and database unavailable.
