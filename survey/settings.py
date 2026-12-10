"""Checks for configuration read from the environment.

Each check raises ConfigurationError with a message that names the setting
but never repeats its value, because values can be secrets.
"""

from urllib.parse import urlsplit

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class ConfigurationError(Exception):
    """A required setting is missing or unsafe."""


def check_base_url(value: object, *, allow_local_http: bool = False) -> str:
    """Return the public base URL used in invitation links, for example
    "https://survey.example.gov.uk".

    It must be HTTPS. Plain HTTP is accepted only for this computer
    (localhost or 127.0.0.1) and only when allow_local_http is set, which the
    app does in debug or testing mode. The URL has no path, query, fragment
    or embedded user name.
    """
    if not isinstance(value, str) or not value:
        raise ConfigurationError("SURVEY_BASE_URL is not set")
    try:
        parts = urlsplit(value)
        hostname = parts.hostname
        parts.port  # raises ValueError for an invalid port
    except ValueError:
        raise ConfigurationError("SURVEY_BASE_URL is not a valid URL") from None
    if not hostname or parts.username or parts.password:
        raise ConfigurationError("SURVEY_BASE_URL must be scheme://host[:port]")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ConfigurationError(
            "SURVEY_BASE_URL must not have a path, query or fragment"
        )
    if parts.scheme == "https":
        pass
    elif parts.scheme == "http" and allow_local_http and hostname in LOOPBACK_HOSTS:
        pass
    else:
        raise ConfigurationError("SURVEY_BASE_URL must use https")
    return f"{parts.scheme}://{parts.netloc}"
