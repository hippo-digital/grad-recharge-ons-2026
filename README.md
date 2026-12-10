# ONS Well-being Survey

This is a starter template for the ONS Well-being Survey project. It is a small Flask app. It uses the page layout of the [ONS Design System](https://service-manual.ons.gov.uk/design-system).

The template contains:

- A Flask app factory.
- The ONS Design System page layout, with a header, a footer and one example page.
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

The `--debug` option reloads the app when you change the code. Use it only on your computer.

## Run the tests

```sh
uv run pytest
```

## Settings

Put these in a `.env` file in the project folder. Don't commit it.

| Setting | Example | Used for |
|---|---|---|
| `MONGODB_URI` | `mongodb+srv://user:pass@cluster.mongodb.net/` | The database |
| `FLASK_SECRET_KEY` | A long random string | Signing the session cookie |
| `BASE_URL` | `http://localhost:5000` | The start of each sign-in link. In Codespaces, use the forwarded address, for example `https://<name>-5000.app.github.dev`. In production, use the real address. |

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
- Saves each account in the `participants` collection: `participant_id`, `access_code_hash` (Argon2id), `batch`, `created_at` and `survey_completed`. The database never holds a plaintext access code.
- Writes a CSV with the columns `participant_id`, `access_code`, `sign_in_link` and `batch`.

Each run adds a new batch. It does not change existing accounts. 1000 accounts take about 40 seconds.

**The CSV contains access codes, and each sign-in link contains one.** Anyone with a link can sign in as that participant. Only the file's owner can read it, and `output/` is in `.gitignore`. Share it only through an approved secure channel, and delete it after use. If you lose it, you cannot get the codes back from the database. Create a new batch instead.

## How participants sign in

1. The participant opens their sign-in link. The sign-in page opens with the participant ID and access code filled in.
2. They select **Start survey**. If the link doesn't work, they can type the ID and code from the email instead. Lower case, spaces and missing hyphens are fine.
3. The app checks the code against the hash and signs them in.

A participant can sign in again until they submit the survey. After that, sign-in shows "You have already completed this survey".

## Project structure

| Path | Contents |
|---|---|
| `survey/__init__.py` | The app factory, `create_app()`. |
| `survey/routes.py` | The pages of the app. |
| `survey/templates/base.html` | The base layout. All pages extend it. |
| `survey/templates/index.html` | The example page. |
| `survey/design_system/` | The ONS Design System templates. Don't edit these files. |
| `survey/generate_participants.py` | The tool that creates participant accounts and the CSV of sign-in details. |
| `survey/auth/participants.py` | Generates participant IDs, access codes and sign-in links, and checks codes at sign-in. |
| `survey/auth/passwords.py` | Hashes and checks access codes with Argon2id. |
| `survey/auth/routes.py` | The sign-in page. |
| `scripts/update_design_system.py` | Downloads a different version of the Design System templates. |
| `tests/` | The tests. `conftest.py` has the `app` and `client` fixtures. |
| `.github/workflows/` | Put your GitHub Actions workflows here. |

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
