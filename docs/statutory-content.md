# Statutory content pages

The app has three information pages that anyone can read without signing in.
Every page links to them from the footer (`survey/templates/base.html`).

| Page | URL | Template |
|---|---|---|
| Accessibility statement | `/accessibility-statement` | `survey/templates/content/accessibility_statement.html` |
| Privacy notice | `/privacy-notice` | `survey/templates/content/privacy_notice.html` |
| Cookies | `/cookies` | `survey/templates/content/cookies.html` |

They are **drafts for a training prototype**. Each page says so at the top,
and marks every missing decision as **Not yet agreed**. Do not replace a
"Not yet agreed" item with a value until the decision has been approved, and
record the approval in the table below.

## Sources

- GOV.UK: [Make your website or app accessible and publish an accessibility statement](https://www.gov.uk/guidance/make-your-website-or-app-accessible-and-publish-an-accessibility-statement),
  and the [sample accessibility statement](https://www.gov.uk/government/publications/sample-accessibility-statement),
  whose headings and enforcement wording the statement follows.
- ICO: [Right to be informed](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/individual-rights/individual-rights/right-to-be-informed/).
  The privacy notice covers each item of Article 13, either from what the app
  does or as "Not yet agreed".
- ICO: [Cookies and privacy notices in detail](https://ico.org.uk/for-organisations/advice-for-small-organisations/privacy-notices-and-cookies/cookies-and-privacy-notices-in-detail).
- Cloudflare: [Cloudflare cookies](https://developers.cloudflare.com/fundamentals/reference/policies-compliances/cloudflare-cookies/),
  for the description of `__cf_bm`.

## Decisions that need approval

| Topic | Page | What is needed | Suggested owner |
|---|---|---|---|
| Data controller and data protection officer | Privacy notice | Name and contact details | Data protection lead |
| Lawful basis | Privacy notice | Basis for processing; whether consent is used and how it is withdrawn | Data protection lead |
| Health (special category) data | Privacy notice | Whether well-being answers are health data and, if so, the Article 9 condition | Data protection lead |
| Whether taking part is voluntary | Privacy notice | Statutory or contractual requirement, and what happens if someone does not answer | Survey product owner (Bob) |
| Recipients and international transfers | Privacy notice | Who can access the database and logs; where data is stored and accessed | Security and platform lead (Alice) |
| Retention | Privacy notice | Periods for answers, accounts, draft answers and server logs. The prototype currently deletes nothing automatically (see [data-privacy.md](data-privacy.md)) | Data protection lead and Alice |
| Rights and contact for privacy requests | Privacy notice | Which rights apply and how to exercise them | Data protection lead |
| Sign-in method | Privacy notice, Cookies | How access codes and sign-in links are sent, when their two weeks start, and how a leaked code is revoked | Farah and Isaac, with the data protection lead |
| CDN cookie `__cf_bm` | Cookies | Whether it is strictly necessary for this service. If not, either ask for consent before it is set, or serve the Design System files from the app instead of the CDN | Alice |
| Accessibility contact and response time | Accessibility statement | Contact details, alternative formats and reply times | Service owner |
| Scope of the accessibility regulations | Accessibility statement | Whether the regulations apply to this service | Service owner |
| Compliance status | Accessibility statement | Needs a full WCAG 2.2 AA audit, including testing with assistive technology | Service owner |
| Review of the statement | Accessibility statement | Reviewer and review date (at least once a year) | Service owner |

## Invitation-link candidate changes, 10 December 2026

On `integration/magic-link` the privacy notice and cookies page were first
updated for sign-in by email link, then, after the stakeholder
clarification the same day, for reusable sign-in details (Isaac's participant ID and access code): the recruitment
company keeps names and email addresses; the survey asks for neither; the
stored hash of the access code; one server-side session per
sign-in; a warning not to share the link. No new cookie name is set: the
same `session` cookie also holds the session reference, and is set by the
sign-in page. Every decision is still marked *Not yet agreed*.

These updates come from code review and automated tests, **not** from a new
browser check. Before relying on them, repeat the browser cookie check and
the axe-core and keyboard checks below on the welcome page and *Sign in to
the survey* (with and without an error).

## Cookies and external resources found

Checked in Chromium 159 on 9 December 2026, with the app running locally on
in-memory test services.

| Cookie | Set by | When | Attributes |
|---|---|---|---|
| `session` | The app (Flask) | When a form token is created (opening a question or the sign-out page), or on sign-out. **Not** set when someone only reads the homepage or a statutory page. | `Secure`, `HttpOnly`, `SameSite=Lax`, ends when the browser closes |
| `__cf_bm` | Cloudflare, on responses from `cdn.ons.gov.uk` (CSS and fonts) | On the first page view, before any interaction | Domain `.ons.gov.uk`, `Secure`, `HttpOnly`, `SameSite=None`, `Partitioned`, expires after 30 minutes |

- The only external host the pages load from is `cdn.ons.gov.uk` (CSS,
  JavaScript and fonts for Design System 73.13.1). Its responses carry
  `Server: cloudflare` and a `Via` header from Amazon CloudFront.
- No local storage or session storage is used.
- No analytics or advertising scripts or cookies were found.
- Pages send `Referrer-Policy: no-referrer`, so the CDN is not told which
  page asked for the files. It does receive the visitor's IP address and
  browser details.

The cookies page must list every cookie that is actually set. Check again in
a browser after any change to the layout, the sign-in, the CDN version or the
CDN provider. Do not describe the service as using only essential or strictly
necessary cookies until the CDN cookie decision above is made.

## Session and draft answers

The three routes only render a template. They do not create a form token,
write to the session or read the draft store. A signed-in participant can read
them in the middle of the survey and carry on with the same session, form
token and saved answers. A signed-in participant still sees one Sign out
control, as on every other page. `tests/test_statutory_pages.py` checks this.

## Accessibility checks, 9 December 2026

**Automated (pytest, `tests/test_statutory_pages.py`):** availability without
sign-in or configuration, ONS header and footer, title, language, skip link,
single `main`, heading order, footer links on every page type, table headers
and labels, and no change to the session or draft answers.

**Automated (browser, Playwright 1.65 with axe-core 4.14, WCAG 2.0 to 2.2 A
and AA rules plus best practice):** the homepage, the three pages, the first
question and the sign-out page, signed in and signed out, at 320, 375, 768
and 1280 pixels wide. No WCAG A or AA failures. One best-practice finding
that was already present: the small-screen Sign out paragraph is outside a
landmark (`region`).

**Scripted browser checks:** no horizontal scrolling at any width; keyboard
order starts with the skip link, which moves focus to the main content; every
link shows the ONS yellow focus style and stays in view; the footer links can
be reached and followed with the keyboard; no horizontal scrolling or clipped
text at 400% zoom (320 CSS pixels), at 200% text size and with WCAG text
spacing; measured text contrast is at least 6.6:1.

**Reviewed by eye:** screenshots at each width, and at the zoom and text
settings above.

**Not done:** testing with screen readers, speech recognition or other
assistive technology; browsers other than Chromium; testing by disabled
people. These are needed before a compliance status can be stated.

Known issues are listed on the accessibility statement.
