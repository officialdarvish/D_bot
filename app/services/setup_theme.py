"""Setup layout layered on the same exported stylesheets as the web panel."""
import html
from html.parser import HTMLParser
from pathlib import Path
import re

from app.core.frontend_artifact import runtime_error


def panel_stylesheets(root: Path | None = None) -> str:
    if root is None and runtime_error() is not None:
        return ''
    roots = [root] if root is not None else [Path(__file__).resolve().parents[2] / 'frontend_out']
    class Styles(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hrefs = []
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            href = attrs.get('href', '')
            if tag == 'link' and attrs.get('rel') == 'stylesheet' and re.fullmatch(r'/_next/static/[A-Za-z0-9_./-]+\.css', href) and '..' not in href:
                self.hrefs.append(href)
    for directory in roots:
        for page in (directory / 'admin.html', directory / 'admin/index.html'):
            if not page.is_file():
                continue
            parser = Styles()
            parser.feed(page.read_text(encoding='utf-8'))
            links = list(dict.fromkeys(h for h in parser.hrefs if (directory / h.lstrip('/')).is_file()))
            if links:
                return ''.join(f'<link rel="stylesheet" href="{html.escape(h, quote=True)}">' for h in links)
    return ''


SETUP_WIZARD_CSS = r'''
/* Shared panel colors with fallbacks for installations without a web export. */
:root {
  color-scheme: dark;
  --bg: #07111f;
  --panel: rgba(15,31,51,.78);
  --line: rgba(145,190,253,.20);
  --text: #eef5ff;
  --muted: #a3b3ca;
  --ui-radius: 12px;
  --ui-radius-sm: 9px;
  --ui-control-h: 44px;
}
* { box-sizing: border-box; }
body.setup-page {
  --setup-space: clamp(16px, 2vw, 28px);
  --setup-field: #0c1b2e;
  --setup-hover: #152d49;
  --setup-focus: #8bbfff;
  margin: 0;
  min-height: 100dvh;
  color: var(--text);
  background: radial-gradient(ellipse at 50% 0, #172a43 0, transparent 52%), var(--bg);
  font: 14px/1.6 Vazirmatn, IRANSansX, Inter, system-ui, "Segoe UI", Tahoma, sans-serif;
}
.setup-page :is(button, input, select, textarea) { font: inherit; }
.setup-page :is(h1, h2) { color: var(--text); font-weight: 600; line-height: 1.45; margin: 0; }
.setup-page h1 { font-size: clamp(22px, 2.4vw, 30px); }
.setup-page h2 { font-size: clamp(18px, 1.7vw, 22px); }
.setup-page :is(p, label, button, summary) { overflow-wrap: anywhere; }
.setup-page .muted, .setup-page small { color: var(--muted); }
.setup-page [dir=ltr] { direction: ltr; text-align: left; }
.setup-page [hidden] { display: none !important; }

.setup-topbar, .setup-shell { width: min(1360px, calc(100% - 48px)); margin-inline: auto; }
.setup-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-block: 14px;
  min-height: 72px;
  border-bottom: 1px solid var(--line);
}
.setup-brand { display: flex; align-items: center; gap: 10px; font-weight: 600; }
.setup-brand-mark {
  display: grid;
  place-items: center;
  flex: none;
  width: 40px;
  height: 40px;
  border: 1px solid rgba(145,190,253,.30);
  border-radius: var(--ui-radius);
  background: linear-gradient(145deg,#315d91,#1f416d);
  color: #eaf4ff;
  font: 600 23px/1 Inter, system-ui, sans-serif;
}
.setup-shell { padding-block: var(--setup-space) 40px; }
.setup-card {
  min-width: 0;
  padding: var(--setup-space);
  border: 1px solid var(--line);
  border-radius: var(--ui-radius);
  background: var(--panel);
  box-shadow: 0 18px 50px #03091455;
}
.setup-intro { max-width: 72ch; font-size: 13px; line-height: 1.8; margin: 6px 0 var(--setup-space); }
.setup-workspace { display: grid; grid-template-columns: minmax(190px, 228px) minmax(0,1fr); gap: var(--setup-space); align-items: start; }
.setup-workspace > form { min-width: 0; border-inline-start: 1px solid var(--line); padding-inline-start: var(--setup-space); }
.setup-stepbar {
  min-width: 0;
  position: sticky;
  top: 16px;
  max-height: calc(100dvh - 32px);
  overflow: auto;
  padding: 4px;
  scrollbar-width: thin;
}
#setupStepList { list-style: none; padding: 0; margin: 0; display: grid; gap: 4px; }
.setup-page .setup-step-link {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 44px;
  padding: 7px 9px;
  border: 1px solid transparent;
  border-radius: var(--ui-radius-sm);
  background: transparent;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.55;
  text-align: start;
}
.setup-step-link:not(:disabled) { cursor: pointer; }
.setup-page .setup-step-link:not(:disabled):hover { background: var(--setup-hover); border-color: var(--line); }
.setup-page .setup-step-link[data-state=current] { background: #1a3556; border-color: #416b96; color: var(--text); }
.setup-page .setup-step-link[data-state=complete] { color: #a1e2cd; }
.setup-step-label { min-width: 0; }
.setup-page .setup-step-number {
  display: grid;
  place-items: center;
  flex: 0 0 25px;
  width: 25px;
  height: 25px;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 7px;
  font: 400 11px/1 Arial, Tahoma, sans-serif;
  text-align: center;
  direction: ltr;
  font-variant-numeric: tabular-nums;
}
.setup-step-link[data-state=current] .setup-step-number { background: #25496e; border-color: #4d7da8; }
.setup-step-link[data-state=complete] .setup-step-number { border-color: #41927b; }

.setup-progress-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  column-gap: 12px;
  row-gap: 4px;
  margin-block-end: 7px;
  color: #d9e7fa;
  font-size: 13px;
}
#setupPosition { flex: none; color: var(--muted); font-variant-numeric: tabular-nums; }
#setupProgress {
  appearance: none;
  display: block;
  width: 100%;
  height: 6px;
  border: 0;
  border-radius: 99px;
  overflow: hidden;
  background: var(--setup-field);
  accent-color: var(--setup-focus);
}
#setupProgress::-webkit-progress-bar { background: var(--setup-field); }
#setupProgress::-webkit-progress-value { background: linear-gradient(90deg,#5e9ce8,#8bc0ff); }
#setupProgress::-moz-progress-bar { background: linear-gradient(90deg,#5e9ce8,#8bc0ff); }
.setup-page .steps { margin-block-start: 22px; }
.setup-page .step { display: none; min-width: 0; padding: 0; border: 0; }
.setup-page .step.current { display: block; }
.setup-page .step > h2 { padding-block-end: 12px; margin-block-end: 16px; border-bottom: 1px solid var(--line); scroll-margin-block-start: 16px; }
.setup-page .step > h2:focus { outline: none; }
.setup-step-hint, .setup-page .step > p { color: var(--muted); font-size: 13px; line-height: 1.75; margin: 12px 0; }

.setup-page .grid, .setup-page .yesno {
  display: grid;
  grid-template-columns: repeat(2,minmax(0,1fr));
  gap: 12px 16px;
  align-items: start;
}
.setup-page .full { grid-column: 1 / -1; }
.setup-page .yesno { max-width: 620px; }
.setup-page label { display: grid; gap: 6px; min-width: 0; color: #cbd7e8; font-size: 13px; text-align: start; }
.setup-page :is(input:not([type=radio],[type=checkbox]), select, textarea) {
  min-width: 0;
  width: 100%;
  min-height: var(--ui-control-h);
  border: 1px solid var(--line);
  border-radius: var(--ui-radius-sm);
  padding: 9px 11px;
  background: var(--setup-field);
  color: var(--text);
  outline: none;
}
.setup-page :is(input, textarea)::placeholder { color: #8398b5; opacity: 1; }
.setup-page select { cursor: pointer; padding-inline-end: 28px; }
.setup-page select option { background: var(--setup-field); color: var(--text); }
.setup-page textarea { min-height: 108px; resize: vertical; line-height: 1.75; }
.setup-page :is(input[type=checkbox], input[type=radio]) {
  flex: 0 0 18px;
  width: 18px;
  height: 18px;
  margin: 0;
  padding: 0;
  accent-color: #77aeff;
}
.setup-page :is(.setup-module, .yesno label) {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 48px;
  height: 100%;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--ui-radius-sm);
  background: var(--setup-field);
  cursor: pointer;
  line-height: 1.55;
}
.setup-page :is(.setup-module, .yesno label):hover { background: var(--setup-hover); }
.setup-page :is(.setup-module, .yesno label):has(input:checked) { background: #1a3555; border-color: #4a729e; }
.setup-page :is(input,select,textarea):focus { border-color: var(--setup-focus); }
.setup-page :is(button, input, select, textarea, summary):focus-visible,
.setup-page :is(.setup-module, .yesno label):has(input:focus-visible) { outline: 2px solid var(--setup-focus); outline-offset: 2px; }
.setup-page :is(input, select, textarea):user-invalid { border-color: #f2899a; }
.setup-page .conditional { margin-block-start: 16px; }
.setup-page .conditional.hidden { display: none; }

.setup-choice-group, .setup-restore, .setup-restore-keys, .setup-frame-wrap {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: var(--ui-radius);
  background: #0b182a;
}
.setup-choice-group { margin: 0; padding: 12px; }
.setup-choice-group legend { color: #cbd7e8; padding-inline: 7px; font-size: 13px; }
.setup-choice-group .grid { grid-template-columns: repeat(auto-fit,minmax(min(100%, 175px),1fr)); gap: 8px; }
.setup-note, .setup-page .note, .setup-feedback:not(:empty) {
  padding: 10px 12px;
  border: 1px solid #355478;
  border-radius: var(--ui-radius-sm);
  background: #102740;
  color: #c7def9;
  font-size: 13px;
  line-height: 1.7;
}
.setup-page .note { margin-block-start: 12px; }
.setup-feedback { margin: 0; overflow-wrap: anywhere; white-space: pre-wrap; }
.setup-feedback:empty { display: none; }
.setup-feedback[data-state=error]:not(:empty) { border-color: #8d465a; background: #341c2b; color: #ffc1ca; }
.setup-feedback[data-state=success]:not(:empty) { border-color: #34745f; background: #142f2e; color: #a6ead2; }
#setupError { margin-block-start: 16px; }
#setupServers { display: none; }

.setup-page .btn, .setup-restore summary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: var(--ui-control-h);
  padding: 8px 14px;
  border: 1px solid var(--line);
  border-radius: var(--ui-radius-sm);
  background: #14243a;
  color: var(--text);
  font-weight: 500;
  font-size: 13px;
  line-height: 1.5;
  text-decoration: none;
  cursor: pointer;
}
.setup-page .btn.primary { background: #234f82; border-color: #5687ba; }
.setup-page .btn:not(:disabled):hover, .setup-restore summary:hover { background: #294766; border-color: #6189b3; transform: none; filter: none; }
.setup-page .btn.primary:not(:disabled):hover { background: #2c649c; }
.setup-page .btn:disabled { opacity: .62; cursor: not-allowed; transform: none; box-shadow: none; }
#setupLanguage { min-width: 76px; }
.setup-page .actions {
  position: sticky;
  bottom: 0;
  z-index: 2;
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 10px;
  margin-block-start: 22px;
  padding-block: 12px max(12px,env(safe-area-inset-bottom));
  border-top: 1px solid var(--line);
  background: #0e1d30f5;
}
#setupBack { margin-inline-end: auto; }
.setup-form-actions { display: flex; flex-wrap: wrap; gap: 10px; }
.setup-form-actions .btn { max-width: 100%; }

.setup-restore { margin-block-start: 20px; padding: 12px; }
.setup-restore summary { justify-content: flex-start; text-align: start; list-style: none; }
.setup-restore summary::-webkit-details-marker { display: none; }
.setup-restore summary::before { content: ''; flex: none; width: 7px; height: 7px; border-inline-end: 2px solid currentColor; border-block-end: 2px solid currentColor; transform: rotate(45deg); margin-inline: 2px; }
.setup-restore details[open] > summary::before, .setup-restore[open] > summary::before { transform: rotate(225deg); }
.setup-restore-body { display: grid; gap: 12px; padding-block-start: 12px; }
.setup-restore-body > p:not(.setup-feedback) { margin: 0; color: var(--muted); font-size: 13px; }
.setup-restore-keys { padding: 10px; }
.setup-restore-keys .grid { padding-block-start: 12px; }
.setup-page input[type=file] { padding: 5px; text-align: start; }
.setup-page input[type=file]::file-selector-button {
  margin-inline-end: 8px;
  min-height: 32px;
  padding-inline: 10px;
  border: 1px solid var(--line);
  border-radius: var(--ui-radius-sm);
  background: #203652;
  color: var(--text);
  font: inherit;
  cursor: pointer;
}

.setup-frame-wrap { position: relative; overflow: hidden; }
.setup-frame-loading { padding: 20px; margin: 0; color: var(--muted); text-align: center; }
.setup-page iframe { display: block; width: 100%; height: clamp(470px, 70dvh, 780px); border: 0; background: var(--bg); }
.setup-frame-wrap[aria-busy=true] iframe { visibility: hidden; position: absolute; }
.setup-frame-wrap[aria-busy=true] { min-height: 96px; }

@media (max-width: 1000px) {
  .setup-workspace { grid-template-columns: minmax(160px, 188px) minmax(0,1fr); }
}
@media (max-width: 820px) {
  .setup-topbar, .setup-shell { width: calc(100% - 24px); }
  .setup-workspace { grid-template-columns: minmax(0,1fr); gap: 16px; }
  .setup-workspace > form { border-inline-start: 0; padding-inline-start: 0; }
  .setup-stepbar { position: static; max-height: none; padding: 4px 4px 9px; border-bottom: 1px solid var(--line); overscroll-behavior-inline: contain; }
  #setupStepList { display: flex; gap: 6px; }
  #setupStepList li { flex: 0 0 auto; max-width: 72%; }
  .setup-page .setup-step-link { min-height: 44px; }
  .setup-page .setup-step-label { white-space: normal; }
}
@media (max-width: 620px) {
  .setup-topbar { min-height: 62px; padding-block: 10px; }
  .setup-card { padding: 14px; }
  .setup-page .grid { grid-template-columns: minmax(0,1fr); }
  .setup-choice-group .grid { grid-template-columns: repeat(auto-fit,minmax(min(100%, 132px),1fr)); }
  .setup-page :is(input:not([type=checkbox],[type=radio]),select,textarea) { font-size: 16px; }
  .setup-page :is(.setup-form-actions, .actions) .btn { flex: 1 1 auto; }
  #setupBack { margin-inline-end: 0; }
}
@media (prefers-reduced-motion: reduce) {
  .setup-page *, .setup-page *::before, .setup-page *::after { animation: none !important; scroll-behavior: auto !important; transition: none !important; }
}
'''
