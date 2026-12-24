"""Optional synthetic Chromium fixtures. Requires Playwright, listed fonts and fas+eng."""
import hashlib
import os
from datetime import datetime
import pytest

from app.receipts.imaging import recognize


@pytest.mark.skipif(not os.getenv('RECEIPTS_OCR_CHROMIUM'), reason='Requires local Chromium and OCR dependencies')
@pytest.mark.parametrize('font,money,suffix,amount', [
    *[(font, '۳٬۸۵۰٬۰۰۰ ریال', '۴۸۲۱', 385000) for font in
      ('Noto Sans Arabic', 'DejaVu Sans', 'Noto Naskh Arabic', 'Tahoma')],
    ('Noto Sans Arabic', '۲٬۴۵۰٬۰۰۰ ریال', '۰۷۶۹', 245000),
    ('DejaVu Sans', '۵۱۲٬۳۰۰ تومان', '۹۸۷۶', 512300),
])
async def test_synthetic_persian_receipt(font, money, suffix, amount):
    image = await render_synthetic(font, money, suffix)
    fields = await recognize(image, 'Asia/Tehran')
    assert fields.transaction_at == datetime(2026, 12, 14, 6, 32)
    assert fields.amount == amount
    assert fields.suffix == str(int(suffix)).zfill(4)


@pytest.mark.skipif(not os.getenv('RECEIPTS_OCR_CHROMIUM'), reason='Requires local Chromium and OCR dependencies')
@pytest.mark.parametrize('font,money,suffix,amount', [
    *[(font, '۳٬۸۵۰٬۰۰۰ ریال', '۴۸۲۱', 385000) for font in
      ('Noto Sans Arabic', 'DejaVu Sans', 'Noto Naskh Arabic', 'Tahoma')],
    ('DejaVu Sans', '۵۱۲٬۳۰۰ تومان', '۹۸۷۶', 512300),
])
async def test_persian_receipt_with_tracking_row(font, money, suffix, amount):
    from app.receipts.ocr_digits import standalone_fields
    image = await render_synthetic(font, money, suffix, tracking=True)
    fields = await recognize(image, 'Asia/Tehran')
    assert fields.transaction_at == datetime(2026, 12, 14, 6, 32)
    assert fields.amount == amount and fields.suffix == str(int(suffix)).zfill(4)
    for conflict in ('1405/09/22\n10:02', '1305/59/33\n10:42'):
        raw = f'کارت مقصد: {suffix}\n{money}\n{conflict}\nReference: 12568973'
        assert standalone_fields(image, raw, 'Asia/Tehran') is None
    assert fields.reference == hashlib.sha256(b'12568973').hexdigest()


async def render_synthetic(font, money, suffix, tracking=False):
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.environ['RECEIPTS_OCR_CHROMIUM'])
        try:
            extra = '<div>Reference: 12568973</div>' if tracking else ''
            page = await browser.new_page(viewport={'width': 880, 'height': 560 if tracking else 430})
            await page.set_content(f'<body style="text-align:center; font:44px/1.85 {font}">'
                                   f'<div dir="rtl">کارت مقصد: {suffix}</div><div dir="rtl">{money}</div>'
                                   f'<div dir="ltr">۱۴۰۵/۰۹/۲۳</div><div>۱۰:۰۲</div>{extra}</body>')
            return await page.screenshot(type='jpeg', quality=89)
        finally:
            await browser.close()
