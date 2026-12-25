"""Check UIAutomator snapshots from DApp on an isolated, unpaired emulator only."""
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET


def screen(name, *labels):
    nodes = list(ET.parse(Path(sys.argv[1]) / (name + ".xml")).iter("node"))
    items = {n.get("text"): n for n in nodes if n.get("package") == "ir.dbot.receipts"}
    if not all(label in items for label in labels):
        raise SystemExit("Missing DApp elements on " + name)
    return items, [n.get("checked") for n in nodes if n.get("checkable") == "true"
                   and n.get("package") == "ir.dbot.receipts"]


def x(node):
    return int(re.findall(r"\d+", node.get("bounds"))[0])


screen("b34", "لینک خصوصی", "مرور با دادهٔ نمونه")
screen("demo", "نمایش آزمایشی", "آخرین رسیدها", "تأییدشدهٔ امروز")
screen("orders", "شناسه سفارش", "جستجو", "#100", "#101", "تطبیق پیشنهادی", "تأیید شده")
rtl, old = screen("prefs", "خانه", "تنظیمات", "ظاهر و زبان", "خروج از پیش‌نمایش")
ltr, new = screen("eng", "Home", "Settings", "Appearance", "Exit preview")
if x(rtl["خانه"]) <= x(rtl["تنظیمات"]) or x(ltr["Home"]) >= x(ltr["Settings"]):
    raise SystemExit("Wrong visual direction")
if old != ["true", "true"] or new != ["false", "false"]:
    raise SystemExit("Dark mode or language switch did not change")
print("PASS: entry, preview, orders, settings, RTL/LTR, theme and language switches")
