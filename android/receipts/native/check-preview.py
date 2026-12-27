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


screen("first", "Private link", "Browse sample data", "Prepare receiver")
screen("toggle", "Allow screenshots", "Permissions")
screen("consent", "Allow screenshots?", "Cancel", "Confirm")
screen("demo", "Preview", "Recent receipts", "All sources")
screen("orders", "Search receipts by order ID", "#1042", "Pending", "Suggested")
screen("detail", "Receipt #1042", "Source & Matching", "View image", "History")
screen("banks", "Bank Sources", "Profile: D BOT", "Profile: D Licence", "Connect source")
screen("connections", "Connections", "2 paired", "Add connection", "Paste pairing link")
screen("permissions", "Incoming SMS", "Bank notifications", "DApp alerts", "Battery usage")
ltr, _ = screen("eng", "Dashboard", "Settings", "Appearance", "Dark", "Light", "System", "Security and Privacy")
rtl, _ = screen("prefs", "خانه", "تنظیمات", "ظاهر", "تاریک", "روشن", "سیستم", "امنیت و حریم خصوصی")
if x(rtl["خانه"]) <= x(rtl["تنظیمات"]) or x(ltr["Dashboard"]) >= x(ltr["Settings"]):
    raise SystemExit("Wrong visual direction")
print("PASS: entry, capture consent, seven preview routes and RTL/LTR navigation")
