"""Bounded image access and bilingual OCR. Raw OCR stays in process memory."""

import asyncio
from dataclasses import replace
from io import BytesIO

from PIL import Image, ImageOps

from .parse import extract_receipt, MONEY_AFTER, MONEY_BEFORE, CARD, normalize
from .ocr_digits import standalone_fields

MAX_BYTES = 6 * 1024 * 1024
MAX_PIXELS = 16_000_000


async def get_receipt_image(file_id):
    from app.api.miniapp import telegram_bot

    async with telegram_bot() as bot:
        info = await bot.get_file(file_id)
        if not info.file_size or info.file_size > MAX_BYTES or not info.file_path:
            raise ValueError('image_limit')
        source = await bot.download_file(info.file_path, timeout=12)
        return await asyncio.to_thread(safe_jpeg, source.getvalue())


def safe_jpeg(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('image_limit')
    with Image.open(BytesIO(raw), formats=('JPEG', 'PNG', 'WEBP')) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError('image_limit')
        image = ImageOps.exif_transpose(image).convert('RGB')
        image.thumbnail((2200, 2200))
        out = BytesIO()
        image.save(out, 'JPEG', quality=89)
        return out.getvalue()


async def recognize(payload, zone):
    child = await asyncio.create_subprocess_exec(
        'tesseract', 'stdin', 'stdout', '-l', 'eng+fas', '--psm', '6',
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        recognized, _ = await asyncio.wait_for(child.communicate(payload), timeout=12)
    except (TimeoutError, asyncio.CancelledError):
        if child.returncode is None:
            child.kill()
        await child.wait()
        raise
    if child.returncode:
        raise ValueError('ocr_failed')
    text = recognized[:24_000].decode('utf-8', 'replace')
    fields = extract_receipt(text, zone)
    if fields.transaction_at is None:
        plain = normalize(text)
        if len(MONEY_AFTER.findall(plain)) + len(MONEY_BEFORE.findall(plain)) > 1 or len(CARD.findall(plain)) > 1:
            return fields
        fallback = await asyncio.to_thread(standalone_fields, payload, text, zone)
        if fallback:
            conflict = ((fields.amount is not None and fallback.amount is not None
                         and fields.amount != fallback.amount)
                        or (fields.suffix is not None and fallback.suffix is not None
                            and fields.suffix != fallback.suffix))
            if conflict:
                checked = await asyncio.to_thread(standalone_fields, payload, text, zone, verify_layout=True)
                if checked and checked.amount and checked.suffix and checked == fallback:
                    return replace(checked, reference=fields.reference, destination_digest=fields.destination_digest or checked.destination_digest)

            def consensus(first, second):
                if first is None:
                    return second
                return first if second is None or first == second else None
            fields = replace(fields, transaction_at=fallback.transaction_at,
                             amount=consensus(fields.amount, fallback.amount),
                             suffix=consensus(fields.suffix, fallback.suffix))
    return fields
