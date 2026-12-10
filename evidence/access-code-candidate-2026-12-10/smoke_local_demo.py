"""Drive the local demonstration over real HTTP on 127.0.0.1:5058.

Access-code sign-in (Isaac's 6e200cf, integrated). Separate cookie jars
stand in for devices using the same sign-in link.
Cookies are handled by hand because http.cookiejar will not return Secure
cookies over plain http (browsers do allow them on 127.0.0.1/localhost).
Prints only statuses and checks: no codes, IDs or cookies.
"""

import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:5058"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(NoRedirect)


class Device:
    def __init__(self):
        self.cookies = {}

    def call(self, path, data=None, headers=None):
        request = urllib.request.Request(BASE + path, headers=dict(headers or {}))
        if self.cookies:
            request.add_header(
                "Cookie", "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            )
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        try:
            response = opener.open(request, body, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
        for header in response.headers.get_all("Set-Cookie") or []:
            name, value = header.split(";", 1)[0].split("=", 1)
            self.cookies[name] = value
        return response.status, response.headers, response.read().decode()

    def sign_in(self, path, code=None):
        _, _, page = self.call(path)
        fields = {
            name: re.search(f'name="{name}"[^>]*value="([^"]*)"', page).group(1)
            for name in ("participant_id", "access_code")
        }
        if code is not None:
            fields["access_code"] = code
        status, headers, _ = self.call(
            "/sign-in", {"csrf_token": form_token(page), **fields}
        )
        return status, headers

    def answer(self, number, value):
        _, _, page = self.call(f"/questions/{number}")
        status, _, _ = self.call(
            f"/questions/{number}", {"csrf_token": form_token(page), "answer": value}
        )
        return status


def h1(page):
    match = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
    return " ".join(re.sub(r"<[^>]+>", "", match.group(1)).split()) if match else "-"


def form_token(page):
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


results = []


def check(label, condition):
    results.append((label, bool(condition)))
    print(("PASS " if condition else "FAIL ") + label)


laptop, phone, third = Device(), Device(), Device()

status, _, page = laptop.call("/")
check("welcome page 200, no email field", status == 200 and 'type="email"' not in page)
check("welcome page heading", h1(page) == "Wellbeing survey")
status, headers, page = laptop.call("/sign-in")
first_cookie = headers.get("Set-Cookie", "")  # the first page with a form
check(
    "sign-in form asks only for participant ID and access code",
    status == 200
    and set(re.findall(r'<input[^>]*name="([^"]+)"', page))
    == {"csrf_token", "participant_id", "access_code"},
)
status, headers, page = laptop.call("/dev/invitations")
check("invitations page reachable locally", status == 200)
set_cookie = first_cookie
check(
    "session cookie Secure; HttpOnly; SameSite=Lax",
    "Secure" in set_cookie
    and "HttpOnly" in set_cookie
    and "SameSite=Lax" in set_cookie,
)
links = re.findall(
    r'href="(http://127\.0\.0\.1:5058/sign-in\?participant_id=[^"]+)"', page
)
check("three fictional sign-in links", len(links) == 3)
status, _, _ = laptop.call(
    "/dev/invitations", headers={"X-Forwarded-For": "203.0.113.9"}
)
check("invitations page refuses forwarded request", status == 404)
path_a = links[0].removeprefix(BASE).replace("&amp;", "&")

status, headers, page = laptop.call(path_a)
check(
    "opening link shows the filled-in form, no-store, no-referrer",
    status == 200
    and h1(page) == "Sign in to the survey"
    and headers["Cache-Control"] == "no-store"
    and headers["Referrer-Policy"] == "no-referrer",
)
status, _, _ = laptop.call("/questions/1")
check("still signed out before submitting the form", status == 401)
status, headers = laptop.sign_in(path_a)
check(
    "submitting the form signs in (303 to /)",
    status == 303 and headers["Location"] == "/",
)
check("laptop answers 1", laptop.answer(1, 7) == 302)
check("laptop answers 2", laptop.answer(2, 8) == 302)

status, headers = phone.sign_in(path_a)
check("same link signs in a second device", status == 303)
status, headers, _ = phone.call("/questions/4")
check(
    "second device resumes at question 3",
    status == 302 and headers["Location"].endswith("/questions/3"),
)
_, _, page = phone.call("/questions/2")
check("second device sees the saved answer", re.search(r'value="8"[^>]*checked', page))
check("phone answers 3", phone.answer(3, 6) == 302)
check("phone answers 4", phone.answer(4, 3) == 302)
_, _, laptop_review = laptop.call("/check-answers")
_, _, page = phone.call("/check-answers")
check("check answers", h1(page) == "Check your answers")
status, headers, _ = phone.call("/check-answers", {"csrf_token": form_token(page)})
check(
    "phone submits",
    status == 302 and headers["Location"].endswith("/confirmation"),
)
status, _, page = laptop.call(
    "/check-answers", {"csrf_token": form_token(laptop_review)}
)
check("laptop cannot submit again", "Already completed" in page)
third.sign_in(path_a)
_, _, page = third.call("/questions/1")
check(
    "reusing the link after submission shows Already completed",
    "Already completed" in page,
)

replayed = dict(laptop.cookies)
_, _, page = laptop.call("/sign-out")
status, _, _ = laptop.call("/sign-out", {"csrf_token": form_token(page)})
check("sign out 303", status == 303)
laptop.cookies = replayed
status, _, _ = laptop.call("/questions/1")
check("replayed pre-sign-out cookie refused", status == 401)

status, _ = Device().sign_in(path_a, code="WRNG-CODE-WRNG-CODE")
check("wrong access code refused", status == 400)
for url in ("/accessibility-statement", "/privacy-notice", "/cookies"):
    status, _, _ = laptop.call(url)
    check(f"public {url}", status == 200)

failed = [label for label, ok in results if not ok]
print(f"{len(results) - len(failed)} passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
