# Data privacy, logging and sessions

This page records what participant data the ONS Well-being Survey app holds,
why, and where it goes. It supports the team's data protection work. It does
not by itself show compliance with UK GDPR: retention, lawful basis, the
privacy notice and access controls also need decisions and documentation
outside the code.

Participant IDs are pseudonyms. The recruitment team can link an ID to a real
person, so the IDs and the answers stored with them are still personal data.
Well-being answers may be sensitive.

## Data the app holds

| Data | Where | Fields | Purpose | Direct identifier? |
|---|---|---|---|---|
| Participant account | MongoDB `participants` (created by `survey/generate_participants.py`) | `participant_id`, `password_hash` (Argon2id), `batch`, `created_at`, `survey_completed` | Sign-in; grouping accounts by batch | No. No names, email addresses or other contact details. |
| Submitted answers | MongoDB `survey_submissions` | `survey_id`, `participant_id`, `answers` (four 0–10 values), `submitted_at` | The survey result; locking out repeat submissions | No, but linked to a participant ID |
| Survey availability | MongoDB `survey_states` | `_id` (survey ID), `is_open`, `write_version` | Opening and closing the survey | No |
| Draft answers | `DraftStore` (no production store yet) | survey ID, participant ID, answers so far | Letting a participant go back and change answers before submitting | No, but linked to a participant ID |
| Session cookie | Participant's browser, signed with `FLASK_SECRET_KEY` | The form token; briefly, a "signed out" flag; plus whatever reference the agreed sign-in adds | Protecting forms against cross-site requests | No. Answers and IDs are never stored in it. |
| Sign-in details export | CSV under `output/`, written by the generator | `participant_id`, plaintext `password`, `sign_in_link`, `batch` | Sending participants their sign-in details | No names or emails, but it holds working credentials |

The app does not collect names, email addresses, phone numbers, postal
addresses or dates of birth.

Every page loads the Design System CSS, JavaScript and fonts from
`cdn.ons.gov.uk`, so the participant's browser sends its IP address and
browser details to the CDN, which is served through Cloudflare and Amazon
CloudFront. The CDN also sets a `__cf_bm` cookie. See
[statutory-content.md](statutory-content.md#cookies-and-external-resources-found).

The draft privacy notice, cookie information and accessibility statement for
participants are described in [statutory-content.md](statutory-content.md).

## Unnecessary or risky identifiers

| Item | Finding | Proposal (needs agreement) |
|---|---|---|
| Email address field in `survey/templates/sign_in.html` | Collects an email address for a magic-link sign-in. No route uses it, and the generator does not store email addresses. | If the team chooses password sign-in, remove the field. If it chooses magic links, document why email is needed, how long it is kept, and who can see it. Owner: Farah. |
| `participant_id` in the sign-in link query string | The CSV link is `…/sign-in?participant_id=…`. Query strings are written to server and proxy logs, browser history and, without a referrer policy, the `Referer` header. | Mitigated in this app: request logs drop the query string, and every response sends `Referrer-Policy: no-referrer`. Still exposed in browser history and any proxy in front of the app. Consider leaving the ID out of the link, or putting it in the URL fragment (`#…`), which browsers do not send to the server. Owner: Farah and the PR #2 owner. |
| `survey_completed` on participant records | Duplicates the submission record, which is the record of completion. | Remove it, or document that nothing reads or updates it. |
| Plaintext passwords in the CSV export | Needed to send sign-in details. See [Credential CSV protection](#credential-csv-protection). | Agree how it is sent and when it is deleted. Do not send the password in the same message as the participant ID or link. |
| `survey/database.py` prints raw connection errors | See [Proposed change to `survey/database.py`](#proposed-change-to-surveydatabasepy). | Print the exception type only. Owner: Farah. |

## Logging rules

The app does not turn logging off. It keeps logs useful and leaves out values
that identify or authenticate a participant.

| Log | What is recorded | Protection |
|---|---|---|
| HTTP request log (Flask development server `werkzeug`, and `gunicorn.access` if used) | Client IP address, date and time, method, path, HTTP version, status | `survey/log_privacy.py` replaces the whole query string with `?[query removed]`. No parameter is trusted. It also removes a query that starts with an encoded `%3F`, works on malformed request lines, and covers the referrer field in gunicorn's default format. |
| Application errors (`survey.routes`, `survey.survey_state`, `survey.journey`) | A fixed message and the exception types, for example `SurveyStorageError <- OperationFailure` | Exception messages and tracebacks are not logged, because database driver messages can quote stored values such as participant IDs. |
| Sign-out failures | `Could not revoke the session on sign-out (<exception type>)` | The exception message is never logged. |
| Form posts | Not logged | Flask and the development server do not log request bodies. |
| MongoDB driver (`pymongo` loggers) | Nothing at the default level | At DEBUG, pymongo can log commands, including inserted documents. Never set the `pymongo` loggers to DEBUG in an environment with real data. |

Values in a URL path cannot be told apart from page names, so routes must not
put identifiers or credentials in paths. If the app runs behind gunicorn or a
proxy, the filter covers `gunicorn.access` inside this Python process only.
Configure any proxy's access log to leave out query strings and the referrer.

## Sessions and signing out

- Every page shown to a signed-in participant shows **Sign out**, including
  the homepage, *Already completed*, *Survey closed*, the confirmation page
  and *Service temporarily unavailable*. It appears in the ONS header on
  larger screens, and above the main content on small screens, where the
  header button is hidden.
- The link goes to a confirmation page. Only its form, a POST with the form
  token, signs out. Visiting a URL never signs anyone out.
- Signing out needs only `FLASK_SECRET_KEY` and the identity provider. It
  works when the survey ID, the survey state database or the draft store is
  unavailable.
- Clearing a cookie does not revoke a session: someone holding a copy of the
  old signed cookie could replay it. So signing out first calls the identity
  provider's `end_session()`, which must delete its server-side session
  record. The test double `SessionBoundIdentity` shows this contract, and
  `tests/test_sign_out.py` checks that a replayed cookie is refused.
- Pages that show answers, and the sign-out pages, are sent with
  `Cache-Control: no-store`, so the Back button does not show them after
  signing out.

### If revocation fails

`end_session()` must return only once the session is revoked, and raise
`SessionRevocationError` if revocation fails or its result is unknown. Its
exception messages must not contain session references, tokens, IDs or
credentials.

The sign-out route treats any exception from `end_session()` as a failed
revocation. It:

1. Logs the exception type only.
2. Still clears this browser's session cookie and form token.
3. Shows *Sign-out could not be completed* (HTTP 503), which says the session
   could not be confirmed as ended and advises closing the browser on a shared
   device. It never shows *You have signed out*.

*You have signed out* appears only straight after a confirmed revocation.
Visiting `/signed-out` at any other time redirects to the homepage.

### Clear-Site-Data

After signing out the app sends `Clear-Site-Data: "cache"` only.

| Directive | Decision | Reason |
|---|---|---|
| `"cache"` | Kept | Clears this origin's HTTP cache, in case a page was cached before `no-store` applied. It affects only this origin. |
| `"cookies"` | Not used | It clears cookies for the whole registrable domain, for example every service on a shared `ons.gov.uk` domain, and could sign people out of other services. The app removes its own session cookie with a normal `Set-Cookie`. |
| `"storage"` | Not used | The app stores nothing in local storage, session storage or IndexedDB. Clearing them could remove other data on the same origin, such as cookie preferences. |

## Proposed change to `survey/database.py`

For Farah's review; not applied. `connect_to_mongodb()` prints the driver's
exception message, which can include host names and other connection details:

```diff
     except Exception as e:
-        print("MongoDB connection error:", e)
+        print("MongoDB connection error:", type(e).__name__)
         raise
```

The bare `raise` still passes the original exception to the caller, and an
uncaught exception prints its message in the operator's terminal. That is
acceptable for an operator tool run by hand. It must not be relied on in the
web app, which uses `survey/mongo_survey_state.py` and logs exception types
only.

## Credential CSV protection

`survey/generate_participants.py` writes the sign-in details CSV with
`os.open(..., 0o600)` and then `os.chmod(path, 0o600)`.

| Platform | Effect |
|---|---|
| Linux and macOS (POSIX) | Only the file's owner can read or write it. `tests/test_participants.py` checks this, and the checks pass in CI on Ubuntu. |
| Windows | No protection from this code. Windows ignores the POSIX permission bits, apart from the read-only flag. The file gets the access rules of its folder, so anyone who can read `output/` can read the passwords. This is why the two permission tests in `tests/test_participants.py` fail on Windows. |

Until the PR #2 owner adds Windows support (for example, restricting the
file's access control list), generate credential files on Linux or macOS, or
in a folder only the operator can read. In all cases `output/` and `*.csv`
are ignored by git, and the file must be deleted once the details are sent.

## Decisions for team agreement

| Topic | Current behaviour | Decision needed |
|---|---|---|
| Sign-in method | None implemented | Password or magic link, and what that means for email addresses |
| Session lifetime and idle timeout | Flask default: the cookie lasts until the browser closes | Absolute and idle limits, enforced on the server |
| Draft retention and deletion | Kept until submission; kept after sign-out, closure and storage failures; never expire | Expiry period, deletion on completion, closure, withdrawal and erasure requests |
| Submitted answer retention | Kept indefinitely | Retention period and deletion process |
| Sign-in details CSV | Owner-only on POSIX; unprotected on Windows | Delivery channel, deletion deadline, who may hold it, Windows support |
| Access to the database and logs | Not defined in the code | Which accounts and people can read answers and logs, and how access is recorded |
| Erasure and withdrawal requests | No tooling | How a participant's records are found and deleted |
| `survey_completed` field | Written, never read | Remove or document |
| `survey/database.py` error output | Prints the driver's message | Apply the proposed change above |
| Request log IP addresses | Logged by the development server and by gunicorn's default format | Whether to keep them, and for how long |
| CDN cookie `__cf_bm` | Set by Cloudflare on the first page view; no consent asked | Whether it is strictly necessary, or consent is needed, or the Design System files are served by the app |

Record the agreed decisions in the project's data protection documentation,
alongside the privacy notice and the lawful basis for processing. The draft
privacy notice marks each of these as "Not yet agreed"; update it when they
are decided ([statutory-content.md](statutory-content.md)).
