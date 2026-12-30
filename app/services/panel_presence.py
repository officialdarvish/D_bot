"""Conservative provider presence: an unavailable endpoint is not a missing account."""
import re


class PanelUserMissing(RuntimeError):
    """The provider explicitly reported that the requested user does not exist."""


def is_confirmed_missing(exc: BaseException) -> bool:
    if isinstance(exc, PanelUserMissing):
        return True
    # Compatibility for the previously emitted PasarGuard *user-specific*
    # response. Do not match generic HTTP 404, arbitrary error text, proxy
    # errors, or a 404 for another API route.
    return bool(re.fullmatch(
        r"PasarGuard API failed \(404\): user not found\.?",
        str(exc).strip(), re.IGNORECASE))
