const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const {JSDOM} = require('jsdom');

const dom = new JSDOM('<div id="root"></div>', {url:'https://panel.test/admin/licence'});
global.window = dom.window;
global.document = dom.window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const React = require('react');
const {act} = React;
const {createRoot} = require('react-dom/client');
const link = 'https://panel.test/api/receipts/v1/pair#' + 'a'.repeat(32);

// Render the actual forms. Stub the HTTP boundary and surrounding dashboard only.
function component(name, api) {
  const file = path.join(__dirname, '../components', name + '.tsx');
  const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions:{module:ts.ModuleKind.CommonJS, jsx:ts.JsxEmit.ReactJSX, target:ts.ScriptTarget.ES2020}
  }).outputText;
  const exports = {};
  const deps = {
    '@/lib/api': api,
    '@/lib/web-path': {publicWebPath:x=>x},
    '@/lib/ui-language': {useUiLanguage:()=>({language:'fa'})},
    '@/components/admin-dialog': {AdminDialog:({children})=>children}
  };
  function load(id) {
    if (id === './licence-section.css') return {};
    if (id === './receipt-link') return component('receipt-link', api);
    return deps[id] || require(id);
  }
  new Function('require','exports',js)(load,exports);
  return exports;
}

async function change(field,value) {
  await act(async()=>{
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field),'value').set.call(field,value);
    field.dispatchEvent(new window.Event(field.tagName==='SELECT'?'change':'input',{bubbles:true}));
  });
}

for (const [file, name] of [['licence-section','LicenceSection'],['receipt-app-settings','ReceiptAppSettings']]) {
  for (const scenario of ['single','multiple','owner','suspended','foreign','conflict']) {
    test(name + ' activation: ' + scenario, async()=>{
      const reviewers = ['multiple','owner'].includes(scenario) ? [10,20] : [10];
      const calls = [];
      let state = 'unused';
      const api = {
        fetchJson:async()=>({ok:true,enabled:true,live_enabled:true,panel_ready:true,activation_configured:true,
          reviewers,default_reviewer:scenario==='owner'?20:scenario==='multiple'?null:10,license:{state},cards:[],devices:[]}),
        submitForm:async(url,data)=>{
          calls.push({url,data});
          if(url.endsWith('/tokens')) {
            if(scenario==='conflict') throw new Error('device already connected');
            return {token:scenario==='foreign'?link.replace('panel.test','elsewhere.test'):link};
          }
          state = scenario==='suspended'?'suspended':'active';
          return {license:{state}};
        }
      };
      const View = component(file,api)[name];
      const container = document.getElementById('root');
      const root = createRoot(container);
      const query = s=>container.querySelector(s);
      try {
        await act(async()=>root.render(React.createElement(View,{reloadKey:1})));
        await change(query('input[type=password]'),'synthetic-key');
        const separate = name==='LicenceSection';
        const create = ()=>query('.licence-row button.primary[type=button]');
        if(separate) assert.ok(create().disabled);
        if(scenario==='multiple'&&!separate){
          assert.equal(query('select').value,'');
          assert.equal(query('form').checkValidity(),false);
          await change(query('select'),'20');
        }
        await act(async()=>query('form').requestSubmit());
        assert.deepEqual(calls[0].data,{code:'synthetic-key'});
        if(separate&&['multiple','suspended'].includes(scenario)){
          assert.equal(calls.length,1);
          if(scenario==='multiple'){
            assert.equal(query('select').value,'');
            assert.ok(create().disabled);
            await change(query('select'),'20');
          }
          assert.equal(create().disabled,scenario==='suspended');
          await act(async()=>create().click());
        }
        assert.equal(calls.length,scenario==='suspended'?1:2);
        if(calls.length===2){
          assert.equal(calls[1].url,'/admin/api/v2/receipt-app/tokens');
          assert.deepEqual(calls[1].data,{role:'review',reviewer_id:['multiple','owner'].includes(scenario)?'20':'10'});
        }
        if(['single','multiple','owner'].includes(scenario)) {
          assert.equal(query('input[readonly]').value,link);
          if(scenario==='multiple'){
            await change(query('select[required]'),'10');
            assert.equal(query('input[readonly]'),null);
          }
        } else {
          assert.equal(query('input[readonly]'),null);
          if(scenario!=='suspended'){
            assert.ok(query('[role=alert]'));
            assert.equal(query('input[type=password]'),null);
          }
        }
        assert.ok(!container.innerHTML.includes('synthetic-key'));
      } finally { await act(async()=>root.unmount()); }
    });
  }
}

for (const reason of ['unconfigured','wrong-host','unavailable']) {
  test('Key stays visible but activation and pairing are blocked: '+reason, async()=>{
    const calls=[];
    const api={
      fetchJson:async()=>({ok:true,live_enabled:true,panel_ready:reason!=='wrong-host',
        activation_configured:reason!=='unconfigured',reviewers:[10],
        issuer_issue:reason==='unconfigured'?'missing':null,panel_issue:reason==='wrong-host'?'host':null,
        license:{state:reason==='wrong-host'?'unused':reason}}),
      submitForm:async(url)=>{calls.push(url);}
    };
    const View=component('licence-section',api).LicenceSection;
    const container=document.getElementById('root');
    const root=createRoot(container);
    try {
      await act(async()=>root.render(React.createElement(View,{reloadKey:1})));
      const key=container.querySelector('input[type=password]');
      assert.ok(key);
      assert.doesNotMatch(container.textContent,/sudo dbot|RECEIPTS_LICENSE_URL/);
      if(reason==='wrong-host')assert.match(container.textContent,/۴۴۳/);
      await change(key,'synthetic-key');
      assert.ok(container.querySelector('button[type=submit]').disabled);
      assert.ok(container.querySelector('button.primary[type=button]').disabled);
      await act(async()=>container.querySelector('form').requestSubmit());
      assert.deepEqual(calls,[]);
    } finally {await act(async()=>root.unmount());}
  });
}
