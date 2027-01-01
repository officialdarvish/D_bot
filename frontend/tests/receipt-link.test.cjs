const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const {JSDOM} = require('jsdom');

const dom = new JSDOM('<div id="root"></div>', {url:'https://panel.test/admin/licence'});
global.window = dom.window;
global.document = dom.window.document;
// ReactDOM reads navigator.userAgent before rendering. Node 20 has no global navigator.
if (typeof global.navigator === 'undefined') global.navigator = dom.window.navigator;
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
    if (id === './status') return component('status', api);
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

test('notification phone renders local samples, requires explicit consent and handles offline access',async()=>{
  const base=path.join(__dirname,'../../android/receipts/src/main/assets');
  const app=new JSDOM(fs.readFileSync(path.join(base,'index.html'),'utf8'),{
    runScripts:'outside-only',url:'https://fixture.invalid/'
  });
  const w=app.window, doc=w.document;
  w.scrollTo=()=>{};
  try {
    let armed=false, calls=[], offline=false;
    const source={source_kind:'bank_sms',app_package:'sms.example',notification_title:'09999987641',
      signing_cert:'a'.repeat(64),reported:false,complete:false,id:'sample'};
    const session={connected:true,role:'device',project:'dbot',profile_id:'device',queued:0,
      account:{suffix:'4821',bank_id:'saman',bank_en:'Saman',bank_fa:'سامان'}};
    w.ReceiptNative={call(id,method,args){
      calls.push([method,JSON.parse(args)]);
      if(method==='learn')armed=true;
      if(method==='confirmSource')armed=false;
      const result=method==='session'?session:method==='sample'?{waiting:armed,sample:armed?source:null}:{sources:[]};
      w.nativeDone(id,JSON.stringify(offline&&method==='bankSources'?{error:'offline',status:0}:{value:result}));
    }};
    const tick=()=>new Promise(resolve=>setImmediate(resolve));
    const find=name=>Array.from(doc.querySelectorAll('button')).find(b=>b.textContent===name);
    w.eval(fs.readFileSync(path.join(base,'app.js'),'utf8'));
    await tick();
    assert.match(doc.body.textContent,/اتصال پنل برقرار است/);
    find('English').click();await tick();
    find('SMS notification').click();await tick();
    assert.match(doc.body.textContent,/Blu Bank/);
    assert.match(doc.body.textContent,/09999987641/);
    const save=find('Add this exact source');
    assert.ok(save.disabled);
    doc.querySelector('input[type="checkbox"]').click();
    assert.ok(!save.disabled);
    save.click();await tick();
    assert.deepEqual(calls.find(c=>c[0]==='confirmSource')[1],{sample_id:'sample',confirmed:true,profile_id:'device'});
    offline=true;
    find('Retry and refresh').click();await tick();
    assert.match(doc.body.textContent,/Panel unavailable/);
    assert.ok(find('SMS notification').disabled);
  } finally {w.close();}
});

const tickDApp=()=>new Promise(resolve=>setImmediate(resolve));
async function openDApp(session,respond) {
  const base=path.join(__dirname,'../../android/receipts/src/main/assets');
  const app=new JSDOM(fs.readFileSync(path.join(base,'index.html'),'utf8'),{
    runScripts:'outside-only',url:'https://fixture.invalid/'
  });
  const w=app.window, doc=w.document, calls=[];
  w.scrollTo=()=>{};
  w.confirm=()=>true;
  w.ReceiptNative={call(id,method,args){
    calls.push([method,JSON.parse(args)]);
    const response=method==='session'?{value:session}:respond(method,JSON.parse(args));
    if(response)w.nativeDone(id,JSON.stringify(response));
  }};
  w.eval(fs.readFileSync(path.join(base,'app.js'),'utf8'));
  await tickDApp();
  return {w,doc,calls,click:async selector=>{doc.querySelector(selector).click();await tickDApp();}};
}

test('DApp isolated preview shows local decisions and bank sources without external calls',async()=>{
  const {w,doc,calls,click}=await openDApp({preview:true},()=>null);
  try{
    assert.match(doc.querySelector('.hero').textContent,/۱۲٬۸۵۰٬۰۰۰/);
    await click('.order');
    await click('.decision .primary');
    assert.equal(doc.querySelector('.decision'),null);
    w.backFromAndroid();await tickDApp();
    assert.match(doc.querySelector('.hero').textContent,/۱۳٬۷۰۰٬۰۰۰/);
    await click('nav button:last-child');await click('.wide');
    assert.equal(doc.querySelectorAll('.source-row').length,2);
    await click('.lang');
    assert.equal(doc.documentElement.dir,'ltr');
    w.backFromAndroid();await tickDApp();
    assert.equal(doc.documentElement.dir,'rtl');
    assert.deepEqual(calls.map(x=>x[0]),['session']);
  }finally{w.close();}
});

test('DApp reads the server aggregate, requires a snapshot, and never repeats uncertain decisions',async()=>{
  const session={connected:true,role:'review',project:'dbot',profile_id:'reviewer',live_approval:true};
  const item={id:71,amount:900,status:'review',bank_id:'melli',bank_fa:'ملی',submitted:'1405/09/21 01:10'};
  let snapshot,detail=0;
  const {w,doc,calls,click}=await openDApp(session,method=>{
    if(method==='orders')return {value:{items:[item],counts:{review:1},local_hour:1,
      confirmed_hourly_irt:[12500,300,...Array(22).fill(0)]}};
    if(method==='detail'){detail++;return {value:{...item,approval_snapshot:snapshot}};}
    return {error:'قطع ارتباط',status:503};
  });
  try{
    assert.match(doc.querySelector('.hero').textContent,/۱۲٬۸۰۰/);
    assert.ok(doc.querySelector('.logo-melli'));
    await click('.order');assert.equal(doc.querySelector('.decision'),null);
    snapshot='fixture';w.backFromAndroid();await tickDApp();await click('.order');
    const first=doc.querySelector('.decision .primary');
    w.confirm=()=>false;first.click();
    assert.equal(calls.filter(c=>c[0]==='approve').length,0);
    w.confirm=()=>true;first.click();first.click();await tickDApp();
    assert.deepEqual(calls.filter(c=>c[0]==='approve'),[['approve',{id:71,snapshot,amount:900,profile_id:'reviewer'}]]);
    assert.match(doc.querySelector('.decision').textContent,/بررسی وضعیت سفارش/);
    assert.equal(doc.querySelector('.decision .warn'),null);
    snapshot=null;await click('.decision button');first.click();await tickDApp();
    assert.equal(detail,3);assert.equal(doc.querySelector('.decision'),null);
    assert.equal(calls.filter(c=>c[0]==='approve').length,1);
  }finally{w.close();}
});

test('DApp handles old servers and a failed profile change without displaying the wrong project',async()=>{
  const profiles=['a','b'].map(id=>({id,role:'review',host:id+'.example.org',project:'dlicence'}));
  const {w,doc,click}=await openDApp({connected:true,role:'review',project:'dlicence',profile_id:'a',profiles},
    method=>method==='orders'?{value:{items:[],counts:{confirmed:11}}}:{error:'offline',status:0});
  try{
    const hero=doc.querySelector('.hero');
    assert.match(hero.textContent,/۱۱/);assert.doesNotMatch(hero.textContent,/تومان/);
    assert.equal(hero.querySelector('.trend'),null);
    await click('#switcher');
    const select=doc.querySelector('#projects select');
    select.value='b';select.dispatchEvent(new w.Event('change'));await tickDApp();
    assert.equal(select.disabled,false);assert.equal(select.value,'a');
    assert.match(doc.querySelector('main').textContent,/offline/);
  }finally{w.close();}
});

test('Review-only edition restores a manager, offers inbox alerts and leaves the bank queue paused',async()=>{
  const access={notifications:true,battery:false};
  const session={connected:true,role:'review',project:'dbot',profile_id:'mgr',queued:2,review_only:true,access};
  const replies={orders:{items:[],counts:{}},heartbeat:{connected:true},permissions:access,
    accounts:{items:[],editable:true,receiver_banks:[{bank_id:'saman',fa:'سامان'}]}};
  const app=await openDApp(session,m=>({value:replies[m]}));
  try{
    assert.ok(app.doc.querySelector('.hero'));
    await app.click('nav button:last-child');
    assert.match(app.doc.body.textContent,/پایش زندهٔ رسیدها/);
    assert.match(app.doc.body.textContent,/صف محفوظ است/);
    assert.doesNotMatch(app.doc.body.textContent,/منابع بانکی این گوشی|دسترسی به اعلان‌ها|دریافت پیامک جدید/);
    assert.equal(app.doc.querySelector('#panel-token'),null);
    assert.ok(!app.calls.some(([m])=>['pair','receiver','smsAccess','notificationAccess','retry','learn'].includes(m)));
  }finally{app.w.close();}
});

test('Review-only edition preserves a previous receiver and can switch to a retained reviewer',async()=>{
  const session={connected:true,role:'device',project:'dbot',profile_id:'old',review_only:true,access:{},queued:1,
    account:{bank_id:'saman'},profiles:[{id:'mgr',role:'review',host:'panel.invalid',project:'dbot'}]};
  const app=await openDApp(session,(m,arg)=>{
    if(m==='selectProfile')Object.assign(session,{role:'review',profile_id:arg.id});
    return {value:{items:[],counts:{}}};
  });
  try{
    assert.match(app.doc.body.textContent,/اتصال و صف قبلی حذف نشده‌اند/);
    assert.deepEqual(app.calls.map(c=>c[0]),['session']);
    await app.click('main button.primary');
    assert.equal(session.profile_id,'mgr');
    assert.ok(app.doc.querySelector('.hero'));
    assert.ok(!app.calls.some(([m])=>['pair','retry','disconnect','notificationAccess','smsAccess'].includes(m)));
  }finally{app.w.close();}
});

test('Notifications edition keeps both notification sources without offering direct SMS or asking for a link',async()=>{
  const access={listener:true,telephony:false,sms:false};
  const session={connected:true,role:'device',project:'dbot',profile_id:'stored',queued:0,access,
    account:{suffix:'4821',bank_id:'saman',bank_en:'Saman',bank_fa:'سامان'}};
  const app=await openDApp(session,m=>({value:m==='permissions'?access:{sources:[],waiting:false}}));
  try{
    const buttons=()=>[...app.doc.querySelectorAll('button')].map(b=>b.textContent);
    assert.ok(buttons().includes('اعلان برنامهٔ پیامک'));
    assert.ok(buttons().includes('اعلان موبایل‌بانک'));
    assert.ok(!buttons().includes('پیامک مستقیم'));
    assert.ok(!buttons().includes('دریافت پیامک جدید'));
    assert.equal(app.doc.querySelector('#panel-token'),null);
    assert.ok(!app.calls.some(([m])=>['pair','smsAccess','learn'].includes(m)));
  }finally{app.w.close();}
});

test('Existing DApp owner adds a bank and returns to the inbox without any pairing or permission prompts',async()=>{
  const access={listener:false,battery:false,sms:false,notifications:false,telephony:true};
  const session={connected:true,role:'review',project:'dbot',host:'https://fixture.invalid',profile_id:'owner',access};
  const account={card_id:7,suffix:'0139',receiver_available:true,mode:'suggest',wait_seconds:1800,match_seconds:60,ceiling:0};
  const replies={
    orders:{items:[],counts:{}},heartbeat:{connected:true},permissions:access,
    accounts:{items:[account],editable:true,receiver_banks:[{bank_id:'saman',fa:'سامان'}]},
    receiver:{local_id:'local'},receiverSession:{profile_id:'owner',account:{...account,bank_id:'saman',bank_fa:'سامان'},queued:0},
    bankSources:{sources:[]},sample:{waiting:false},smsAccess:{},alerts:{},battery:{}
  };
  const {w,doc,click,calls}=await openDApp(session,m=>({value:replies[m]}));
  const press=async text=>{
    const button=[...doc.querySelectorAll('button')].find(el=>el.textContent.includes(text));
    assert.ok(button,text);button.click();await tickDApp();
  };
  try{
    await click('nav button:last-child');
    assert.equal(doc.querySelector('#panel-token'),null);
    assert.ok(doc.querySelector('.picker .primary').disabled);
    const bank=doc.querySelectorAll('.picker select')[1];
    bank.value='saman';bank.dispatchEvent(new w.Event('change'));
    await press('منابع بانکی این گوشی');
    assert.deepEqual(calls.find(c=>c[0]==='receiver')[1],{card_id:7,suffix:'0139',bank_id:'saman',profile_id:'owner'});
    assert.deepEqual(calls.find(c=>c[0]==='bankSources')[1],{profile_id:'owner',bank_profile:'local'});
    assert.equal(calls.filter(c=>['notificationAccess','smsAccess','alerts','battery'].includes(c[0])).length,0);
    await press('دریافت پیامک جدید');
    assert.deepEqual(calls.find(c=>c[0]==='smsAccess')[1],{profile_id:'owner',bank_profile:'local'});
    w.backFromAndroid();await tickDApp();
    assert.ok(doc.querySelector('.picker'));
    await press('اعلان‌های DApp');await press('معافیت باتری');
    assert.deepEqual(calls.find(c=>c[0]==='alerts')[1],{profile_id:'owner'});
    await click('nav button:first-child');
    assert.ok(doc.querySelector('.hero'));
    assert.equal(calls.filter(c=>['pair','selectProfile','disconnect','approve'].includes(c[0])).length,0);
  }finally{w.close();}
});

test('Temporary offline state keeps the stored login, recovers on retry and never prompts for another link',async()=>{
  let failed=true;
  const {w,doc,calls,click}=await openDApp({connected:true,profile_id:'stored',role:'review',project:'dbot'},
    ()=>failed?{error:'offline',status:503}:{value:{items:[],counts:{}}});
  try{
    assert.equal(doc.querySelector('#panel-token'),null);
    assert.match(doc.querySelector('main').textContent,/اتصال ذخیره شده/);
    failed=false;await click('main button');
    assert.ok(doc.querySelector('.hero'));
    assert.deepEqual(calls.map(c=>c[0]),['session','orders','orders']);
  }finally{w.close();}
});

for (const [file, name] of [['licence-section','LicenceSection'],['receipt-app-settings','ReceiptAppSettings']]) {
  test(name+' skips link creation for an already paired reviewer',async()=>{
    const sent=[];
    const api={fetchJson:async()=>({ok:true,enabled:true,live_enabled:true,panel_ready:true,activation_configured:true,
      reviewers:[99],default_reviewer:99,paired_reviewers:[99],license:{state:'active'},cards:[],
      devices:[{role:'review',actor:99,id:3}]}),submitForm:async url=>sent.push(url)};
    const View=component(file,api)[name], container=document.getElementById('root'),root=createRoot(container);
    try{
      await act(async()=>root.render(React.createElement(View,{reloadKey:1})));
      const btn=container.querySelector(file==='licence-section'?'.licence-row button.primary':'button.primary[type=submit]');
      assert.ok(btn.disabled);
      assert.match(container.textContent,/ثبت شده/);
      assert.equal(container.querySelector('input[readonly]'),null);
      assert.deepEqual(sent,[]);
    }finally{await act(async()=>root.unmount());}
  });
}

test('DApp consumes one link and restores the native profile on a second launch',async()=>{
  const stored={connected:false};
  let pairs=0;
  const bridge=(method)=>{
    if(method==='pair'){
      pairs++;
      Object.assign(stored,{connected:true,profile_id:'owner',role:'review',project:'dbot'});
      return {value:{role:'review'}};
    }
    return {value:{items:[],counts:{}}};
  };
  const initial=await openDApp(stored,bridge);
  try{
    initial.doc.querySelector('#panel-token').value=link;
    await initial.click('.login button[type=submit]');
    assert.equal(pairs,1);
    assert.ok(initial.doc.querySelector('.hero'));
    assert.equal(initial.doc.querySelector('#panel-token'),null);
    assert.ok(!initial.doc.body.innerHTML.includes(link));
  }finally{initial.w.close();}
  const later=await openDApp(stored,bridge);
  try{
    assert.equal(pairs,1);
    assert.ok(later.doc.querySelector('.hero'));
    assert.equal(later.doc.querySelector('#panel-token'),null);
    assert.deepEqual(later.calls.map(c=>c[0]),['session','orders']);
  }finally{later.w.close();}
});

test('Restricted or older panels do not create an owner receiver or request a second link',async()=>{
  for(const editable of [true,false]){
    const session={connected:true,profile_id:'review',role:'review',project:'dbot'};
    const app=await openDApp(session,()=>({value:{items:[],counts:{},editable}}));
    try{
      await app.click('nav button:last-child');
      assert.equal(app.doc.querySelector('.picker .primary'),null);
      assert.equal(app.doc.querySelector('#panel-token'),null);
      assert.match(app.doc.querySelector('.picker').textContent,editable?/بیلد ۲۵/:/مختص مالک/);
      assert.equal(app.calls.filter(c=>['pair','receiver','smsAccess'].includes(c[0])).length,0);
    }finally{app.w.close();}
  }
});

test('DApp separates automatic matching from payment and follows a later Telegram decision',async()=>{
  const session={connected:true,role:'review',project:'dlicence',profile_id:'reviewer'};
  const item={id:'ab123',amount:900,status:'suggested',reason:'exact_match',signal:{amount:900,suffix:'1234'},
    receipt:{amount:900,suffix:'1234'},approval_snapshot:'fixture',submitted:'1405/09/21 01:10'};
  const {w,doc,calls,click}=await openDApp(session,method=>{
    if(method==='orders')return {value:{items:[item],counts:{suggested:1}}};
    if(method==='detail')return {value:item};
    return {error:'قطع ارتباط',status:503};
  });
  try{
    assert.equal(doc.querySelector('img.mark').getAttribute('src'),'dapp-emblem.webp');
    Object.defineProperty(doc,'hidden',{value:false});
    let refresh;
    const schedule=w.setTimeout.bind(w);
    w.setTimeout=(fn,ms,...a)=>ms===15000?(refresh=fn):schedule(fn,ms,...a);
    await click('.order');
    assert.equal(doc.querySelector('.evidence.matched').open,true);
    assert.match(doc.querySelector('.evidence').textContent,/هنوز از بانک استعلام نشده/);
    assert.ok(doc.querySelector('.decision .primary'));
    Object.assign(item,{status:'rejected',reason:'rejected',approval_snapshot:null});
    await refresh();
    assert.equal(doc.querySelector('.decision'),null);
    assert.equal(doc.querySelector('.matched'),null);
    assert.match(doc.querySelector('.badge').textContent,/رد شد/);
    assert.ok(!calls.some(([m])=>['approve','reject'].includes(m)));
  }finally{w.close();}
});

test('Automatic delivery needs explicit sources, risk and exclusive use. Emergency pause works immediately',async()=>{
  const calls=[];
  const source={source_id:'c'.repeat(32),device:4,source_kind:'bank_sms',app_package:'android.telephony.sms',
    notification_title:'09999987641',sample_complete:true,reviewed_at:1,valid_until:Date.now()/1000+3600,signing_cert:''};
  const api={
    fetchJson:async()=>({enabled:true,license:{state:'active'},reviewers:[1],devices:[],
      cards:[{id:2,suffix:'4821',name:'Test',bank_id:'saman',configured:true,sources:[source],mode:'suggest',
        ceiling:50000,match_seconds:60,wait_seconds:1800}],banks:[{bank_id:'saman',fa:'سامان'}]}),
    submitForm:async(url,data)=>{calls.push({url,data});return {};}
  };
  const container=document.getElementById('root'),root=createRoot(container);
  const select=value=>container.querySelector('option[value="'+value+'"]').parentNode;
  try {
    await act(async()=>root.render(React.createElement(component('receipt-app-settings',api).ReceiptAppSettings,{})));
    await change(select('device'),'device');
    await change(select('2'),'2');
    await change(select('auto'),'auto');
    const form=select('auto').form;
    assert.ok(form.querySelector('button[type=submit]').disabled);
    assert.ok(!form.checkValidity());
    assert.match(form.textContent,/بلو بانک/);
    await change(select('bank_sms'),'bank_sms');
    for(const input of form.querySelectorAll('input[type=checkbox]')) await act(async()=>input.click());
    assert.ok(form.checkValidity());
    await act(async()=>form.requestSubmit());
    assert.equal(calls.length,1);
    assert.ok(calls[0].url.endsWith('/policy'));
    const data=calls[0].data;
    assert.equal(data.selected,source.source_id);
    assert.ok(data.enabled && data.risk && data.exclusive_card && !data.paused);
    assert.equal(data.channel,'bank_sms');
    await act(async()=>form.querySelector('button.danger').click());
    assert.ok(calls[1].url.endsWith('/pause'));
    assert.equal(calls[1].data.card_id,2);
  }finally{await act(async()=>root.unmount());}
});
