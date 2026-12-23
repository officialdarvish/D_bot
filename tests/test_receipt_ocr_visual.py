"""Optional synthetic Chromium fixtures. Requires Playwright, listed fonts and fas+eng."""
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
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.environ['RECEIPTS_OCR_CHROMIUM'])
        try:
            page = await browser.new_page(viewport={'width': 880, 'height': 430})
            await page.set_content(f'<body style="text-align:center; font:44px/1.85 {font}">'
                                   f'<div dir="rtl">کارت مقصد: {suffix}</div><div dir="rtl">{money}</div>'
                                   '<div dir="ltr">۱۴۰۵/۰۹/۲۳</div><div>۱۰:۰۲</div></body>')
            image = await page.screenshot(type='jpeg', quality=89)
        finally:
            await browser.close()
    fields = await recognize(image, 'Asia/Tehran')
    assert fields.transaction_at == datetime(2026, 12, 14, 6, 32)
    assert fields.amount == amount
    assert fields.suffix == str(int(suffix)).zfill(4)
