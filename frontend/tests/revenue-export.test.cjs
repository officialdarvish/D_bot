const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const typescript = require('typescript');
const {JSDOM} = require('jsdom');
const React = require('react');
const {act} = React;
const {createRoot} = require('react-dom/client');

for (const ext of ['.ts', '.tsx']) {
  require.extensions[ext] = (mod, name) => mod._compile(typescript.transpileModule(fs.readFileSync(name,'utf8'), {
    compilerOptions:{module:typescript.ModuleKind.CommonJS, jsx:typescript.JsxEmit.ReactJSX, target:typescript.ScriptTarget.ES2020}
  }).outputText,name);
}
const {RevenueExport} = require('../components/revenue-export.tsx');

test('dashboard exports history and valid dates through the actual prefixed admin route in both languages', async () => {
  const dom = new JSDOM('<div id="root"></div>', {url:'https://example.test/secret/admin'});
  const globals = {window:global.window, document:global.document, HTMLElement:global.HTMLElement, IS_REACT_ACT_ENVIRONMENT:global.IS_REACT_ACT_ENVIRONMENT};
  Object.assign(global,{window:dom.window, document:dom.window.document, HTMLElement:dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT:true});
  const host = dom.window.document.getElementById('root');
  const root = createRoot(host);
  try {
    await act(async () => root.render(React.createElement(RevenueExport,{cycleStart:'2026-01-01T10:00:00',language:'en'})));
    const full = host.querySelector('a');
    assert.equal(full.getAttribute('href'),'/secret/admin/orders-report/pdf?all=1');
    assert.match(full.textContent,/Export All History/);
    const form = host.querySelector('form');
    assert.equal(form.getAttribute('action'),'/secret/admin/orders-report/pdf');
    assert.equal(form.method,'get');
    assert.equal(form.elements.start_date.value,'2026-01-01');
    for (const dateInput of [form.elements.start_date,form.elements.end_date]) {
      assert.equal(dateInput.type,'date');
      assert.equal(dateInput.closest('label').classList.contains('form-field'),true);
      assert.equal(dateInput.dir,'ltr');
    }
    assert.equal(form.elements.start_date.required,true);
    assert.equal(form.elements.end_date.required,true);
    assert.equal(form.querySelector('button').disabled,false);
    await act(async() => root.render(React.createElement(RevenueExport,{cycleStart:'2026-01-01T10:00:00',language:'fa'})));
    assert.equal(host.querySelector('.revenue-export').dir,'rtl');
    assert.match(host.querySelector('a').textContent,/خروجی کل سابقه/);
    assert.match(form.querySelector('button').textContent,/خروجی بازه انتخابی/);
    assert.equal(form.elements.start_date.dir,'ltr');
  } finally {
    await act(async () => root.unmount());
    dom.window.close();
    for (const [k,v] of Object.entries(globals)) { if(v===undefined) delete global[k]; else global[k]=v; }
  }
});

test('missing/reversed dates cannot trigger a selected export', async () => {
  const dom = new JSDOM('<div id="root"></div>', {url:'https://example.test/admin'});
  const globals = {window:global.window, document:global.document, HTMLElement:global.HTMLElement, IS_REACT_ACT_ENVIRONMENT:global.IS_REACT_ACT_ENVIRONMENT};
  Object.assign(global,{window:dom.window, document:dom.window.document, HTMLElement:dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT:true});
  const host = dom.window.document.getElementById('root');
  const root = createRoot(host);
  try {
    await act(async () => root.render(React.createElement(RevenueExport,{cycleStart:'9999-12-31',language:'en'})));
    const form=host.querySelector('form');
    assert.equal(form.querySelector('button').disabled,true);
    assert.match(host.querySelector('[role=status]').textContent,/valid date range/);
    const event=new dom.window.Event('submit',{bubbles:true,cancelable:true});
    form.dispatchEvent(event);
    assert.equal(event.defaultPrevented,true);
    assert.equal(host.querySelector('a').getAttribute('href'),'/admin/orders-report/pdf?all=1');
  } finally {
    await act(async () => root.unmount());
    dom.window.close();
    for (const [k,v] of Object.entries(globals)) { if(v===undefined) delete global[k]; else global[k]=v; }
  }
});
