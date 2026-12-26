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
rtl, old = screen("prefs", "خانه", "تنظیمات", "ظاهر و زبان", "تاریک", "روشن", "سیستم", "خروج از پیش‌نمایش")
ltr, new = screen("eng", "Dashboard", "Settings", "Appearance", "Dark", "Light", "System", "Exit preview")
if x(rtl["خانه"]) <= x(rtl["تنظیمات"]) or x(ltr["Dashboard"]) >= x(ltr["Settings"]):
    raise SystemExit("Wrong visual direction")
if old.count("true") != 2 or new.count("true") != 2:
    raise SystemExit("Dark mode or language switch did not change")
print("PASS: entry, preview, orders, settings, RTL/LTR, theme and language switches")
