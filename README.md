# ONS Well-being Survey

This is a starter template for the ONS Well-being Survey project. It is a small Flask app. It uses the page layout of the [ONS Design System](https://service-manual.ons.gov.uk/design-system).

The template contains:

- A Flask app factory.
- The ONS Design System page layout, with a header and a footer.
- One test.

Change this README as you build your app. A new developer must be able to use it to install, run and test the app.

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

### Try the survey without an access code

In development, you can sign in as a new test participant without making a code first:

```sh
FLASK_DEV_LOGIN=1 uv run flask --app survey run --debug
```

Then select "start the survey as a new test participant" on the sign-in page, or go to <http://127.0.0.1:5000/dev/start>. Each visit makes a new participant. Never set `FLASK_DEV_LOGIN` outside development.

### Configuration

The app reads `FLASK_*` environment variables.

| Variable | Use |
|---|---|
| `FLASK_SECRET_KEY` | Signs the session cookie. Set it in any shared environment. Without it, the app makes a random key at start-up, so participants are signed out when it restarts. |
| `FLASK_SQLALCHEMY_DATABASE_URI` | The database. The default is `sqlite:///survey.db`, a file in the `instance` folder. |
| `FLASK_DEV_LOGIN` | Set to `1` to turn on the development login. |
| `FLASK_SUPPORT_CONTACT` | Who participants should contact if they can't sign in. It shows on the "Problems signing in?" page. |
| `FLASK_SURVEY_OPEN` | The switch that opens and closes the survey. The default is `true`. Set it to `false` to close the survey at once. |
| `FLASK_SURVEY_OPENS_AT` | Optional. When the survey opens, for example `2027-01-11T09:00:00+00:00`. |
| `FLASK_SURVEY_CLOSES_AT` | Optional. When the survey closes, in the same format. It must be after the opening time. |
| `FLASK_LAWFUL_BASIS`, `FLASK_DATA_RETENTION`, `FLASK_DATA_LOCATION`, `FLASK_PRIVACY_CONTACT` | Facts for the privacy notice. See [Content pages](#content-pages). |
| `FLASK_ACCESSIBILITY_TESTED_ON` | When the service last had an accessibility audit, for example `"3 February 2027"`. It shows on the accessibility statement. |

The `--debug` option reloads the app when you change the code. Use it only on your computer.

## Run the tests

```sh
uv run pytest
```

## Project structure

| Path | Contents |
|---|---|
| `survey/__init__.py` | The app factory, `create_app()`. |
| `survey/routes.py` | The sign-in pages: `/sign-in`, the invitation link `/start`, `/sign-out` and `/sign-in/help`. `/` goes to the sign-in page. It has no sign-in logic. |
| `survey/auth.py` | The sign-in logic: cleans and checks an access code, signs a participant in and out, and adds the headers that stop the code being cached. |
| `survey/static/start.js` | Reads the access code from the invitation link and signs the participant in. |
| `survey/questionnaire.py` | The survey pages: intro, questions, check answers, confirmation. |
| `survey/questions.py` | The 4 questions and the 0 to 10 scale. |
| `survey/models.py` | The database model. A participant has a random ID, a hash of their access code, answers `q1` to `q4` and a status. |
| `survey/content.py` | The statutory pages: `/privacy`, `/cookies` and `/accessibility-statement`. The footer of every page links to them. |
| `survey/window.py` | Decides whether the survey is open, from `SURVEY_OPEN`, `SURVEY_OPENS_AT` and `SURVEY_CLOSES_AT`. |
| `survey/responses.py` | Saves and reads answers. The survey pages use it instead of the database directly. |
| `survey/cli.py` | `flask --app survey participants create <count>` makes participants and saves their codes to a CSV file. |
| `survey/templates/base.html` | The base layout. All pages extend it. |
| `survey/templates/sign_in.html` | The sign-in page. |
| `survey/templates/sign_in_help.html` | The "Problems signing in?" page. |
| `survey/templates/complete.html` | "Thank you" just after submitting, or "You have already completed this survey" when a finished participant signs in again. |
| `survey/templates/survey_closed.html` | The page shown before the survey opens and after it closes. |
| `survey/design_system/` | The ONS Design System templates. Don't edit these files. |
| `scripts/update_design_system.py` | Downloads a different version of the Design System templates. |
| `tests/` | The tests. `conftest.py` has the `app` and `client` fixtures. |
| `.github/workflows/tests.yml` | Runs the tests on every push and pull request. |

## Sign in

Make participants and their access codes:

```sh
uv run flask --app survey participants create 5
```

This saves the codes and sign-in links to `access_codes.csv`. Git ignores this file. The database stores only a hash of each code, so the CSV is the only copy of the codes.

A participant signs in in one of two ways:

- On the sign-in page, at <http://127.0.0.1:5000/sign-in>, by entering their code. The code can be typed in capitals or lower case, with or without spaces or dashes.
- By opening the sign-in link from their invitation, for example `/start#K7QF-9XM2-PT4H`. A small script reads the code and signs them in. Without JavaScript they see the sign-in form and type the code.

The code in the link is after the `#`. The browser never sends that part to the server, so the code can't end up in a web server log, a load balancer log or the browser's history. The script sends the code to `/sign-in` in a POST request, which has no code in its address. A code in the query string (`/start?code=...`) does not sign anyone in.

A signed-in participant can select "Sign out" on any page. The sign-in page links to "Problems signing in?". To show a contact there, set `FLASK_SUPPORT_CONTACT`, for example `FLASK_SUPPORT_CONTACT="the survey team on 0123 456 7890"`.

A wrong code and a revoked code show the same message, so the page doesn't reveal which codes exist.

## How the survey works

1. The intro page explains the survey.
2. The participant answers 4 questions, one per page, on a scale from 0 to 10. Each answer is saved when they select Continue, so they can leave and carry on later.
3. The server decides which question to show. A participant can't skip a question by changing the URL.
4. The check answers page shows every answer. The participant can change an answer here.
5. When they submit, the survey is marked complete. After that, every survey page redirects to the confirmation page, and answers can't be changed. The database update only changes a survey that is still in progress, so a second submit or a late answer changes nothing.
6. They see "Thank you, your answers have been submitted". If they sign in again later, they see "You have already completed this survey".

## Open and close the survey

Participants can sign in, answer and submit only while the survey is open:

- Before `FLASK_SURVEY_OPENS_AT`, the sign-in page shows "This survey is not open yet" and the opening time.
- From `FLASK_SURVEY_CLOSES_AT`, or whenever `FLASK_SURVEY_OPEN=false`, it shows "This survey is closed". The switch wins over the dates, so you can close the survey early.
- The window is checked on every request. If the survey closes while someone is answering, their next Continue or submit goes to the closed page and nothing more is saved.
- A participant who has already submitted can still see that they have completed it.

For example, to run the survey for one week:

```sh
FLASK_SURVEY_OPENS_AT=2027-01-11T09:00:00+00:00 FLASK_SURVEY_CLOSES_AT=2027-01-18T17:00:00+00:00 uv run flask --app survey run
```

A time without a time zone is read as UTC. The app won't start if the closing time is not after the opening time. Restart the app after you change these variables.

## Content pages

The footer of every page links to 3 pages that a public sector service must have:

- **Privacy notice** (`/privacy`): what the service stores, that the answers are pseudonymised rather than anonymous, and the participant's rights.
- **Cookies** (`/cookies`): the one essential session cookie. The service sets no other cookies.
- **Accessibility statement** (`/accessibility-statement`): follows the GOV.UK model statement for the Public Sector Bodies Accessibility Regulations 2018.

They work without signing in and while the survey is closed.

Some facts aren't decided yet. Until you set them, the privacy notice says "[to be confirmed by the survey team]":

| Variable | Example |
|---|---|
| `FLASK_LAWFUL_BASIS` | `"public task"` |
| `FLASK_DATA_RETENTION` | `"We delete your answers 12 months after the survey closes."` |
| `FLASK_DATA_LOCATION` | `"Your data is stored in the UK."` |
| `FLASK_PRIVACY_CONTACT` | Who participants contact about their data. Without it, the page uses `FLASK_SUPPORT_CONTACT`. |

When the service has had an accessibility audit, set `FLASK_ACCESSIBILITY_TESTED_ON` and update the statement with what the audit found.

## Add a page

1. Add a route to `survey/routes.py`.
2. Add a template to `survey/templates/`. The template extends `base.html`, sets `page_title` and puts the page content in the `main` block.
3. Add a test to `tests/`.

## Use the ONS Design System

The Design System components are Jinja macros. Each component has a page in the [Design System documentation](https://service-manual.ons.gov.uk/design-system), with examples. There are also pages which document [patterns](https://service-manual.ons.gov.uk/design-system/patterns) of how components can be used together.

To use a component, import its macro from `components/<name>/_macro.njk`. For example, [`complete.html`](survey/templates/complete.html) uses the [panel](https://service-manual.ons.gov.uk/design-system/components/panel) component:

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
