"""Conservative OCR extraction. The full recognized text is never persisted."""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.utils.jalali import _gregorian_to_jalali

DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكة', '01234567890123456789یکه')
UNITS = r'(تومان|ریال|toman|irt|rial|irr)'
INTEGER = r'([0-9][0-9,٬]{0,20})'
MONEY_AFTER = re.compile(r'(?<![\d.٫,٬/⁄-])' + INTEGER + r'[ \t]*' + UNITS + r'\b', re.I)
MONEY_BEFORE = re.compile(r'\b' + UNITS + r'[ \t]*[:：]?[ \t]*' + INTEGER + r'(?![\d.٫,٬/⁄-])', re.I)
DATE = re.compile(r'\b(\d{4})[/-](\d{1,2})[/-](\d{1,2})\b')
CLOCK = re.compile(r'\b([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?\b')
CARD = re.compile(r'(?:کارت[ \t]*مقصد|حساب[ \t]*مقصد|مقصد|destination)[ \t]*[:：]?[ \t]*[*•●×xX \t-]*([0-9][0-9 \t-]{2,25})(?!\d)', re.I)
REFERENCE = re.compile(r'(?:(?:شماره|کد|شناسه)[ \t]*(?:پیگیری|رهگیری)|reference|tracking)[ \t]*[:：]?[ \t]*([0-9]{6,24})(?!\w)', re.I)


@dataclass(frozen=True)
class Extracted:
    amount: int | None
    suffix: str | None
    transaction_at: datetime | None
    reference: str | None
    destination_digest: str | None = field(default=None, compare=False, repr=False)

    def for_card(self, card: str):
        digits = re.sub(r'[ -]', '', normalize(card))
        if self.destination_digest and self.destination_digest != hashlib.sha256(digits.encode()).hexdigest():
            return Extracted(None, None, None, None)
        return self


def normalize(text: str) -> str:
    return re.sub(r'[\u200b-\u200f\u202a-\u202e\u2066-\u2069]', '', text.translate(DIGITS))


def utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError('timezone required')
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def calendar_date(year: int, month: int, day: int) -> date:
    if 1900 <= year <= 2200:
        return date(year, month, day)
    if not (1300 <= year <= 1500 and 1 <= month <= 12 and 1 <= day <= 31):
        raise ValueError('invalid date')
    # Reuse the panel's calendar converter and require an exact round trip.
    first = date(year + 621, 3, 19)
    for offset in range(368):
        candidate = first + timedelta(days=offset)
        if _gregorian_to_jalali(candidate.year, candidate.month, candidate.day) == (year, month, day):
            return candidate
    raise ValueError('invalid Persian date')


def transaction_time(text: str, zone: str) -> datetime | None:
    text = re.sub(r'(?<=\d)[ \t]*([/:])[ \t]*(?=\d)', r'\1', text)
    dates = set(DATE.findall(text))
    clocks = set(CLOCK.findall(text))
    if len(dates) != 1 or len(clocks) != 1:
        return None
    try:
        day = calendar_date(*map(int, next(iter(dates))))
        clock = time(*(int(value or '0') for value in next(iter(clocks))))
        local = datetime.combine(day, clock, ZoneInfo(zone))
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            return None
        return utc_naive(local)
    except ValueError:
        return None


def _unique(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def extract_receipt(text: str, zone: str) -> Extracted:
    text = normalize(text)
    if re.search(r'ناموفق|لغو|برگشت|عودت|رمز|در انتظار|در حال بررسی|انجام نشد|برداشت|رد شد|تراکنش آزمایشی|'
                 r'failed|rejected|cancelled|reversed|refund|pending|otp|passcode|(?:^|\s)[−–-]\s*[0-9]', text, re.I):
        return Extracted(None, None, None, None)
    amounts = set()
    candidates = MONEY_AFTER.findall(text) + [(number, unit) for unit, number in MONEY_BEFORE.findall(text)]
    for number, unit in candidates:
        groups = re.split('[,٬]', number)
        if len(groups) > 1 and (not 1 <= len(groups[0]) <= 3 or any(len(group) != 3 for group in groups[1:])):
            continue
        value = int(''.join(groups))
        if unit.lower() in {'ریال', 'rial', 'irr'}:
            if value % 10:
                continue
            value //= 10
        if 0 < value <= 10**13:
            amounts.add(value)
    suffixes = []
    destinations = set()
    for match in CARD.findall(text):
        number = re.sub(r'[^0-9]', '', match)
        if len(number) in (4, 16):
            suffixes.append(number[-4:])
            if len(number) == 16:
                destinations.add(hashlib.sha256(number.encode()).hexdigest())
    if len(destinations) > 1 or len(re.findall(r'مقصد|destination', text, re.I)) > 1:
        return Extracted(_unique(amounts), None, transaction_time(text, zone), None)
    references = set(REFERENCE.findall(text))
    if len(references) > 1 or any(not ref.strip('0') for ref in references):
        return Extracted(None, None, None, None)
    reference = _unique(references)
    return Extracted(_unique(amounts), _unique(suffixes), transaction_time(text, zone),
                     hashlib.sha256(reference.encode()).hexdigest() if reference else None, _unique(destinations))
