"""Fallback for clean, isolated Persian rows in supported fonts.

Accept complete rows with explicit labels and separators only.
Missing fonts, noisy crops, mixed layouts or ambiguous digits return no result.
"""
import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageFont, ImageOps

from .parse import CLOCK, DATE, extract_receipt, normalize, transaction_time, REFERENCE

FONTS = (
    '/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf',
    '/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
)


def spans(projection):
    start = None
    for i, ink in enumerate([*projection, 0]):
        if ink and start is None:
            start = i
        elif not ink and start is not None:
            yield start, i
            start = None


def shape(image):
    roi = image.crop(image.getbbox())
    return roi.resize((24, 32), Image.Resampling.BILINEAR), roi.width / roi.height


@lru_cache(maxsize=1)
def templates():
    sets = []
    for path in FONTS:
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, 48)
        except OSError:
            continue
        glyphs = {}
        for digit in [*'۰۱۲۳۴۵۶۷۸۹/:٬', 'ریال', 'تومان', 'کارت مقصد:']:
            face = ImageFont.truetype(FONTS[-1], 48) if digit == '/' and Path(FONTS[-1]).exists() else font
            mask = face.getmask(digit, mode='L')
            if not mask.getbbox():
                break
            glyphs[normalize(digit)] = shape(Image.frombytes('L', mask.size, bytes(mask)).point(lambda x: 255 if x >= 128 else 0))
        if len(glyphs) == 16:
            sets.append(glyphs)
    return sets


def distance(symbol, glyph):
    a, aspect = symbol
    b, target = glyph
    histogram = ImageChops.difference(a, b).histogram()
    return (sum(i*n for i, n in enumerate(histogram))/(255*24*32)
            + 0.20*abs(aspect-target)/max(aspect, target))


def read_line(parts, label=None):
    results = set()
    for alphabet in templates():
        if label:
            if distance(label[0], alphabet[label[1]]) > .085:
                continue
        text = ''
        for part in parts:
            scores = sorted((distance(part, glyph), char) for char, glyph in alphabet.items() if len(char) == 1)
            # Persian zero is a small diamond whose edges vary with rounding.
            threshold = .22 if scores[0][1] in '0٬' else .18
            if scores[0][0] > threshold or scores[1][0] - scores[0][0] < .045:
                break
            text += scores[0][1]
        else:
            if label and label[1] == 'کارت مقصد:' and re.fullmatch('[0-9]{4}', text):
                results.add(label[1] + ' ' + text)
            elif label and label[1] in ('ریال', 'تومان') and re.fullmatch('[1-9][0-9]{0,2}(?:٬[0-9]{3}){1,4}', text):
                results.add(text + ' ' + label[1])
            elif not label and (DATE.fullmatch(text) or CLOCK.fullmatch(text)):
                results.add(text)
    return results


def matches_run(crop, digits):
    """Check spacing, baseline and the whole run independently of split glyphs."""
    actual = crop.crop(crop.getbbox())
    rendered = digits.translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))
    target = actual.resize((192, 48), Image.Resampling.BILINEAR)
    for path in FONTS:
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, 48)
        except OSError:
            continue
        mask = font.getmask(rendered, mode='L')
        if not mask.getbbox():
            continue
        sample = Image.frombytes('L', mask.size, bytes(mask)).crop(mask.getbbox())
        ratio = (sample.width * actual.height) / (sample.height * actual.width)
        if not .90 <= ratio <= 1.10:
            continue
        reference = sample.resize(target.size, Image.Resampling.BILINEAR)
        diff = ImageChops.difference(target, reference).histogram()
        if sum(i * count for i, count in enumerate(diff)) < .12 * 255 * target.width * target.height:
            return True
    return False


def standalone_fields(payload, recognized, zone, *, verify_layout=False):
    # For conflicting OCR require a fully segmented layout and whole-number masks.
    with Image.open(BytesIO(payload)) as source:
        if max(source.size) > 2200:
            return None
        image = ImageOps.grayscale(source).point(lambda x: 255 if x < 128 else 0)
    rows = list(spans(image.getprojection()[1]))
    if len(rows) > 48 or (verify_layout and len(rows) != 4):
        return None
    stamps, money, destinations = set(), set(), set()
    for top, bottom in rows:
        if not 16 <= bottom - top <= 150:
            continue
        row = image.crop((0, top, image.width, bottom))
        columns = list(spans(row.getprojection()[0]))
        if not 5 <= len(columns) <= 23:
            continue
        parts = [shape(row.crop((left, 0, right, row.height))) for left, right in columns]
        if len(parts) in (5, 8, 10):
            stamps.update(read_line(parts))
        # Require a distinct label separated by a word space.
        split = max(range(1, len(parts)), key=lambda i: columns[i][0] - columns[i-1][1])
        if columns[split][0] - columns[split-1][1] < row.height * .25:
            continue
        if split == 4:
            label = shape(row.crop((columns[split][0], 0, row.width, row.height)))
            candidates = read_line(parts[:split], (label, 'کارت مقصد:'))
            for line in candidates:
                if verify_layout and not matches_run(row.crop((0, 0, columns[split-1][1], row.height)),
                                                     line.rsplit(' ', 1)[1]):
                    return None
                destinations.add(line)
        label = shape(row.crop((0, 0, columns[split-1][1], row.height)))
        for unit in ('ریال', 'تومان'):
            for line in read_line(parts[split:], (label, unit)):
                if verify_layout and not matches_run(row.crop((columns[split][0], 0, row.width, row.height)),
                                                     line.split(' ', 1)[0]):
                    return None
                money.add(line)
    if verify_layout and (not money or not destinations):
        return None
    if len(money) > 1 or len(destinations) > 1 or len(set(REFERENCE.findall(normalize(recognized)))) > 1:
        return None
    if len(stamps) != 2 or not any(DATE.fullmatch(line) for line in stamps):
        return None
    if not any(CLOCK.fullmatch(line) for line in stamps):
        return None
    if not transaction_time(normalize(recognized) + '\n' + '\n'.join(sorted(stamps)), zone):
        return None
    return extract_receipt('\n'.join(sorted(stamps | money | destinations)), zone)
