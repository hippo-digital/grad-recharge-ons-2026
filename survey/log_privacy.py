"""Keep participant identifiers and credentials out of HTTP request logs.

Request log lines include the full URL. The sign-in links in the participant
CSV carry the participant ID in the query string, so without this filter the
development server would write every participant ID it sees to its log.

The filter removes the whole query string and keeps the method, path, HTTP
version and status, so the log stays useful. No query parameter is trusted:
any value could have been typed or pasted by someone.

It also removes a query that starts with a percent-encoded "?" (%3F), and it
works on malformed request lines, which the server logs as they arrived.
Values placed in the path itself cannot be told apart from page names, so
routes must not put identifiers or credentials in paths.
"""

import logging
import re

QUERY_REMOVED = "?[query removed]"
# A query starts at "?" or its encoding "%3F", and runs to the HTTP version,
# the closing quote of the request field, an ANSI colour code or the end.
_QUERY_STRING = re.compile(
    r"(?:\?|%3[Ff]).*?(?=\s+HTTP/\d(?:\.\d)?\b|\"|\x1b\[|$)", re.MULTILINE
)
# Request loggers: the Flask development server, and gunicorn if it is used.
REQUEST_LOGGERS = ("werkzeug", "gunicorn.access")


def remove_query_strings(text: str) -> str:
    """Replace every query string in a request log line."""
    return _QUERY_STRING.sub(QUERY_REMOVED, text)


class RemoveQueryStrings(logging.Filter):
    """Logging filter that removes query strings from formatted messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        cleaned = remove_query_strings(message)
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


def install_request_log_redaction() -> None:
    """Add the filter to the request loggers once per process."""
    for name in REQUEST_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(f, RemoveQueryStrings) for f in logger.filters):
            logger.addFilter(RemoveQueryStrings())
