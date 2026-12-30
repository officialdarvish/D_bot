"""Strict byte counters shared by panel, bot, and financial refresh paths.

Unknown is not zero. Zero is a valid explicit counter, and a quota of zero
means unlimited. Never round floats, accept booleans, or clamp bad counters.
"""
import re

MAX_BYTES = 2**63 - 1


def counter(value):
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value.strip()):
        number = int(value)
    else:
        return None
    return number if 0 <= number <= MAX_BYTES else None


def first_counter(*pairs):
    """First present field wins; invalid present fields are not a zero."""
    for mapping, key in pairs:
        if key in mapping:
            return counter(mapping[key])
    return None


def xui_counters(found):
    if not isinstance(found, dict):
        return None, None
    client, traffic = found.get('client') or {}, found.get('traffic') or {}
    used = first_counter((found,'used_traffic'), (found,'usedTraffic'))
    if 'used_traffic' not in found and 'usedTraffic' not in found:
        up, down = counter(traffic.get('up')), counter(traffic.get('down'))
        if up is not None and down is not None:
            used = counter(up + down)
    total = first_counter((traffic,'total'), (client,'totalGB'), (client,'total'))
    if not found.get('usage_known', True):
        used = None
    if not found.get('total_known', True):
        total = None
    return used, total


def account_counters(found):
    if not isinstance(found, dict):
        return None, None
    used = first_counter((found,'used_traffic'), (found,'used_bytes'))
    total = first_counter((found,'data_limit'), (found,'total_bytes'))
    return (used if found.get('usage_known',True) else None,
            total if found.get('total_known',True) else None)


def effective_used(raw, baseline=0):
    """A delayed/raw decrease is unknown, not proof of a counter reset.

    Only the explicit verified renewal/reset operation may clear the offset.
    """
    raw, baseline = counter(raw), counter(baseline)
    if raw is None or baseline is None:
        return None, baseline
    return (None, baseline) if raw < baseline else (raw - baseline, baseline)


def logical_quota(total, offset):
    if total is None or total == 0:
        return total
    if offset and total <= offset:
        return None  # never turn an exhausted finite quota into unlimited
    return total - offset
