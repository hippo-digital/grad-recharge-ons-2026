# Evidence: access-code sign-in candidate, 10 December 2026

Branch `integration/magic-link`, HEAD `31f41d4`, uncommitted. The working tree includes Isaac's participant files, unchanged, from `6e200cf` and `0771ed0`, plus draft retention raised to 30 days. Fictional data and in-memory or mocked storage only. No shared database, no email, no credentials. Windows user name redacted as `<user>`. Supersedes `evidence/invitation-candidate-2026-12-10/` and `evidence/magic-link-candidate-2026-12-10/`, which are kept for the record.

| File | What it shows |
|---|---|
| `pytest-full.txt` | Full suite with coverage, run after the last change: **594 passed, 2 failed, 5 skipped**; coverage 96%. |
| `coverage.xml` | Coverage report (ignored by Git). |
| `lint.txt` | Black: clean. flake8 blocking set: 0. flake8 warnings: 4, all in Isaac's unchanged `participants.py` (E203, which conflicts with Black) and the existing `test_mongodb.py` (E402). bandit on `survey/`: no issues. |
| `pip-audit.txt` | No known vulnerabilities. |
| `smoke_local_demo.py`, `local-demo-http-smoke.txt` | Local demo over real HTTP on 127.0.0.1:5058, using three cookie jars as separate devices: **27 passed, 0 failed**. |
| `local-demo-server-request-log.txt` | The server's request log: 0 access codes, 0 participant IDs and 0 email addresses. The 5 sign-in-link requests show `?[query removed]`. |

## Failures and skips, not hidden

- **2 failures:** `tests/test_participants.py::test_cli_writes_db_records_and_csv` and `::test_cli_default_output_path`. Both are Isaac's tests and check POSIX owner-only file permissions, which Windows does not apply. The same 2 tests failed at the baseline, and the same 2 fail on Isaac's code.
- **3 skips:** existing real-MongoDB tests (no `SURVEY_TEST_MONGODB_URI`).
- **2 skips:** pending real-MongoDB tests for sessions and drafts (no authorised test database).

## Not verified

- Real MongoDB, including sign-in against a real `participants` collection.
- Two-week expiry: Isaac is still adding it.
- GitHub Actions.
- Codespaces.
- Browser accessibility tools.
