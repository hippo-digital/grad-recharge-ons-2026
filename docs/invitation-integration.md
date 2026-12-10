# Access-code sign-in integration candidate

Branch `integration/magic-link`, started from the statutory content and
accessibility checkpoint `31f41d4`. **Provisional candidate**, not deployed,
uncommitted.

## Requirements (stakeholder clarification, 10 December 2026)

- The recruitment company keeps participant names, email addresses and the
  mapping to participant IDs, and sends each participant pre-generated,
  unique sign-in details.
- Sign-in details stay valid for two weeks and can be reused, so a
  participant can resume an unfinished questionnaire on another device.
- The survey application must not require email addresses.
- Each participant can submit only once.

## Sources

| Ref | Commit | Used |
|---|---|---|
| Checkpoint | `31f41d4` | Questionnaire, survey state and submission lockout, sessions, privacy, statutory pages |
| Isaac, `feature/access-code-sign-in` | `6e200cf` (on `beca47b`, on `main` `88be52e`) | Participant ID and access-code generation, Argon2id hashing, `authenticate()`, sign-in link, form, generator CLI and their tests |
| `main` | `88be52e` | Not merged. Black formatting, bandit and Dependabot in CI. |

Isaac's branch is based on `main`, which does not contain the questionnaire
integration. A plain merge would remove the questionnaire, survey state,
sessions, CSRF, log redaction and statutory pages, so it was **not merged**.
Only his own changes were taken.

Two earlier designs from the same day were replaced: email magic links, then
reusable invitation tokens. Sanitised copies of the work before the first
change are in
`E:\ONS-Magic-Link-snapshots\2026-12-10-1106-magic-link-pre-invitation\`.

## Comparison with Isaac's `integration/sign-in-and-survey` (`0771ed0`)

Isaac merged our older checkpoint `2e30308` into `main` (`865711d`, which
equals his `6e200cf`). His branch does **not** contain our `735a157`
(privacy safeguards, sign-out), `2341a60` or `31f41d4` (statutory pages).

| Area | Isaac `0771ed0` | This candidate | Recommended |
|---|---|---|---|
| Sign-in form, codes, Argon2id, `authenticate()` | Yes | Same code, unchanged | Same |
| CSRF on sign-in | Yes | Yes | Same |
| Identity | Participant ID in the signed cookie (`survey/auth/identity.py`) | Server-side session, cookie holds a random reference | This candidate (revocable, idle and absolute limits, replay refused) |
| Sign-out | None | Revokes the server session; tested contract | This candidate |
| Request-log redaction | None: access codes from sign-in links reach the request log | Query strings removed; tested with a real server | This candidate (privacy defect otherwise) |
| Statutory pages, footer links, accessibility tests | None | Yes | This candidate |
| Drafts | `survey/mongo_drafts.py`: own client, `$set` upsert, 30-day TTL on `updated_at` | `survey/mongo_drafts.py`: shared client, upsert race retry, 30-day `expires_at` TTL, expired-draft cleanup | This candidate; same file name, so one must be chosen |
| Retention | 30 days | 30 days (raised from 7 to cover the two-week validity) | Agreed value |
| Completion | Submission record; `survey_completed` removed from records | Submission record | Same; his removal taken |
| Database name | `connect_to_mongodb()` reads `MONGODB_DATABASE`, falling back to `ons_wellbeing_survey` | Sign-in and drafts use `MONGODB_DATABASE`, with no fallback | Take his change for the generator; remove the fallback later |
| Expiry | Not yet | Honours `expires_at` if present | Isaac implements; field name to agree |
| Local demonstration | `/demo` survey-state demo only | Plus `/dev/invitations` with real sign-in | This candidate |

Taken from `0771ed0`, byte-identical: `survey/auth/participants.py`
(no `survey_completed`, plus his allowlist comment), `tests/test_participants.py`
and `survey/database.py`.

**Recommended single route:** this candidate as the base, rebased onto
`main` (`865711d`), with Isaac's branch used for review rather than merged.
Conflicting files to resolve deliberately: `survey/__init__.py`,
`survey/routes.py`, `survey/journey.py`, `survey/mongo_drafts.py`,
`survey/auth/routes.py` (his file is superseded by
`survey/invitation_routes.py`), `survey/auth/identity.py` (not needed),
`tests/test_sign_in.py` (replaced by `tests/test_invitations.py`),
`tests/conftest.py`, `README.md`.

## Merge with `main` (`3a6be2c`, PR #6)

`main` equals Isaac's `0771ed0`. Resolution:

| File | Resolution | Why |
|---|---|---|
| `.github/workflows/python-app.yml`, `.github/dependabot.yml`, `.gitignore`, `scripts/update_design_system.py`, `tests/conftest.py` | Taken from `main` | CI (bandit, Dependabot), ignore rules, B310 fix, test set-up |
| `survey/__init__.py`, `survey/mongo_drafts.py`, `README.md` | Ours | Server-side sessions, log redaction, statutory pages, local demonstration; draft store with upsert retry (both 30 days) |
| `tests/test_pages.py` | Main's test name, our welcome heading | Both |
| `survey/templates/sign_in_required.html` | Main's sign-in link, pointing at our route | Both |
| `survey/auth/identity.py` | Removed | Replaced by revocable server-side sessions |
| `survey/auth/routes.py`, `survey/templates/sign_in.html` | Removed | Replaced by `survey/invitation_routes.py` and `invitation/sign_in.html`: the same form, link, messages and CSRF, plus sessions |
| `tests/test_sign_in.py` | Removed | Each case is covered in `tests/test_invitations.py`: page layout and headers, link fills the form, correct, wrong and unknown details, missing fields, no form token, previous session cleared, database failure, secret key, sign-in to submission, sign-in required, already completed |
| `tests/test_mongo_drafts.py` | Removed | Tests Isaac's draft store, not used; ours is tested in `tests/test_mongo_sessions_drafts.py` |

## What was taken from Isaac, unchanged

These files are byte-identical to `6e200cf`, except `participants.py`, `test_participants.py` and `database.py`, which are now byte-identical to `0771ed0`:

- `survey/auth/participants.py`: participant IDs, 16-character access codes (about 79 bits), Argon2id hashes, `normalise_code`, `format_participant_id`, `sign_in_link`, and `authenticate()` with a dummy hash for unknown IDs.
- `survey/generate_participants.py`: the CLI, writing a CSV with `access_code` and `sign_in_link`.
- `tests/test_participants.py` and `tests/fakes.py`.

As on his branch, `survey/auth/tokens.py` and `survey/auth/services.py` are
removed, along with the empty `check_email.html` and `auth_error.html`.
Nothing in the integration uses them: the earlier local invitation
demonstration that imported `tokens.py` now uses Isaac's access codes.

## What was not taken, and why

Isaac's `survey/auth/routes.py` (`/sign-in`) is not registered. Its behaviour
is reproduced in `survey/invitation_routes.py`: the same form, the link that
fills it in, the same messages, `no-referrer`, `no-store`, and a redirect
after sign-in. It differs in these ways:

| Isaac's route | Integrated route | Reason |
|---|---|---|
| `session["participant_id"] = …` in the signed cookie | `ServerSessionIdentity.start_session()`: a random reference in the cookie, the session on the server | Revocable sessions, 30-minute idle and 2-hour limits, refusal of copied cookies after sign-out, protection against session fixation |
| No form token | Form token (`survey/csrf.py`) | Prevents another site from signing a browser in (login CSRF) |
| Refuses sign-in if `survey_completed` is set | Lets the participant sign in; every questionnaire page then shows *Already completed* | The transactional submission record (unique index on survey and participant) is authoritative. `survey_completed` is not written by the submission transaction, so it can disagree with it. |
| `connect_to_mongodb()` on the fixed database `ons_wellbeing_survey` | `MONGODB_URI` and `MONGODB_DATABASE`, the same client as sessions and drafts | Tests and isolated environments never touch the shared database |
| Database errors propagate (500) | *Service temporarily unavailable*; only exception types are logged | Fail closed; driver errors can quote connection details |

The integrated template `survey/templates/invitation/sign_in.html` is
Isaac's form with a form token, an error link to the first field, and a
sentence saying the details can be reused. The ONS error panel comes before
the `h1`, as Isaac's does.

To keep his file and ours from both defining `/sign-in` after a merge, his
`routes.py` should be replaced by, or reduced to, the integrated route.
**Agree this with Isaac.**

## Interface between sign-in and sessions

`survey/invitations.py`:

```python
class CredentialVerifier(Protocol):
    def verify(self, participant_id: str, access_code: str) -> InvitationGrant | None: ...

@dataclass(frozen=True)
class InvitationGrant:
    participant_id: str
    expires_at: datetime | None = None
```

`ParticipantCollectionVerifier` calls Isaac's `authenticate(collection,
participant_id, access_code)` unchanged. It:

- refuses empty or over-long input (64 characters) before hashing;
- turns any storage error into `InvitationStorageError`;
- reads an optional `expires_at` from the record.

Production builds it on `MONGODB_DATABASE`'s `participants` collection
(`survey/composition.py`). Tests and the local demonstration build it on
`MemoryParticipants`, which holds the same records as MongoDB, including
the Argon2id hash and no plaintext code.

## Two-week expiry: coordination with Isaac

`6e200cf` does not enforce expiry, and **Isaac is adding it**. Nothing here
sets an expiry. To stay compatible without duplicating his work:

- If a participant record has `expires_at` (a UTC datetime; naive values
  from MongoDB are read as UTC), the verifier refuses sign-in once it has
  passed, and caps the session so it ends at that moment.
- If the record has no `expires_at`, the code never expires (today's
  behaviour on his branch).

**Requests to Isaac:**

1. Use the field name `expires_at`, or tell us the name he chooses.
2. Decide and document the start point: when the account is generated, or when the details are sent.
3. If `authenticate()` itself refuses expired records, the check here becomes a harmless duplicate. Either place works, but the session cap needs the value in the returned record.

## Invitation lifetime and session lifetime

| | Access code | Session |
|---|---|---|
| What it is | The right to start sessions | One signed-in browser |
| Lifetime | Two weeks (to be enforced by Isaac); today unlimited | 30 minutes idle, 2 hours at most, never past `expires_at` |
| Used up by sign-in? | No | n/a |
| Ended by sign-out? | No | Yes; a copied cookie is then refused |

No separate short-lived token is used. The 2-hour session is the
short-lived credential.

## Journey and safeguards preserved

- **Opening the link:** shows the form filled in. Only selecting **Start survey** (a POST with a form token) signs in, so link scanners and previews cannot start sessions.
- **Drafts:** stored per survey and participant on the server, so another device signed in with the same details sees them. Each answer is saved atomically; for the same question, the later save wins.
- **Final submission:** the existing transaction and unique index. One submission per participant, whichever device submits first; any other attempt, including a simultaneous one, gets *Already completed*.
- **Request logs:** drop query strings, so the access code in `/sign-in?…` is never logged (checked with a real local server). `Referrer-Policy: no-referrer` and `Cache-Control: no-store` apply.
- **Unchanged:** the questionnaire, CSRF, log redaction, the sign-out contract, status pages and statutory pages.

## Security review

| Topic | Finding | Status |
|---|---|---|
| Code strength and hashing | About 79 bits, Argon2id, dummy hash for unknown IDs (Isaac) | OK |
| Guessing | Infeasible online at this strength; no rate limit | Per-IP limiting outstanding (it also limits Argon2 CPU use) |
| Reusable credential in a link | Anyone with the link or code can open unfinished answers and submit for the participant | Accepted risk to record; the privacy notice says not to share |
| Revocation | No way to revoke one participant's code yet | Dependency on Isaac (for example `revoked_at`, or setting `expires_at` to now) |
| CSV of codes and links | Holds working credentials; owner-only on POSIX, unprotected on Windows | Agree delivery channel and deletion deadline |
| Login CSRF and link previews | Form token, POST only | OK |
| Session fixation and replay | New reference on each sign-in; sign-out deletes the record | OK |
| Concurrent submissions | Transaction plus unique index; tested in memory | Real MongoDB test pending |
| Enumeration | One message for an unknown ID or a wrong code; dummy hash | OK |
| Not built | ProxyFix, CSP, HSTS | Outstanding |
