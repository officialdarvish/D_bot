"""Web admin session lifetime shared by the web panel and Telegram settings."""

WEB_SESSION_TIMEOUT = 'web_token_timeout_minutes'
DEFAULT_SESSION_MINUTES = 30
MIN_SESSION_MINUTES = 5
MAX_SESSION_MINUTES = 24 * 60
SESSION_TIMEOUT_ERROR = (
    f'Enter a whole number between {MIN_SESSION_MINUTES} and {MAX_SESSION_MINUTES} minutes.'
)


def validate_session_minutes(value: str) -> int:
    raw = value.strip()
    if not raw.isdecimal():
        raise ValueError(SESSION_TIMEOUT_ERROR)
    try:
        minutes = int(raw)
    except ValueError:
        raise ValueError(SESSION_TIMEOUT_ERROR) from None
    if not MIN_SESSION_MINUTES <= minutes <= MAX_SESSION_MINUTES:
        raise ValueError(SESSION_TIMEOUT_ERROR)
    return minutes


def session_minutes(stored: str | None) -> int:
    # Older installations could save out-of-range values. Login previously
    # clamped them, so preserve the effective lifetime and show that value.
    try:
        minutes = int(stored)
    except (TypeError, ValueError):
        return DEFAULT_SESSION_MINUTES
    return max(MIN_SESSION_MINUTES, min(minutes, MAX_SESSION_MINUTES))
