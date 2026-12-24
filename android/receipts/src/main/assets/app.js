'use strict';

const content = document.getElementById('content');
const nav = document.getElementById('islands');
const projects = document.getElementById('projects');
const title = document.getElementById('title');
const announce = document.getElementById('announce');
const dialog = document.getElementById('issue');
const issueError = document.getElementById('issue-error');
const pending = new Map();
let serial = 0;
let rendering = 0;
let demo = false;
let adding = false;
let session = {connected: false};
let current = 'today';
let selected = null;
let detailData = null;
let filter = '';
let search = '';
let pageOffset = 0;
const tabs = {today: 'امروز', receipts: 'رسیدها', follow: 'پیگیری', settings: 'تنظیمات'};
const headings = {today: 'رسیدهای تأییدشده امروز', receipts: 'رسیدها', follow: 'پیگیری پرونده‌ها', settings: 'تنظیمات تطبیق'};
const labels = {
  confirmed: 'تأیید شد', waiting: 'در انتظار اعلان واریز', suggested: 'پیشنهاد تطبیق', simulated: 'تطبیق شبیه‌سازی شد',
  review: 'نیازمند بررسی', queued: 'در صف بررسی', processing: 'در حال خواندن رسید', delivering: 'در حال تحویل', rejected:'رد شد',
};
const reasons = {
  live_evidence_required: 'منبع معتبر، شناسهٔ دقیق تراکنش یا شرایط تأیید خودکار کامل نیست؛ بررسی دستی لازم است.',
  reference_conflict: 'شناسه‌های پیگیری رسید و اعلان یکسان نیستند.',
  delivery_unknown: 'نتیجهٔ تحویل نامشخص است. پیش از هر اقدام، وضعیت سرویس را در پنل بررسی کنید.',
  existing_order: 'وضعیت ثبت‌شده در D Bot', no_signal: 'هنوز اعلان معتبری دریافت نشده است.',
  unreadable_or_conflict: 'زمان، مبلغ یا مقصد خوانا نیست یا با سفارش سازگار نیست.',
  deadline: 'مهلت انتظار اعلان پایان یافت.', late: 'اعلان پس از پایان مهلت رسیده است.',
  ambiguous: 'اعلان یا سفارش یکتا نیست.', ceiling: 'مبلغ از سقف آزمایشی بالاتر است.',
  test_only: 'نتیجهٔ آزمایشی ثبت شد. تحویل واقعی در این محیط غیرفعال است.',
  match: 'مبلغ دقیق، حساب مقصد و زمان تراکنش در بازهٔ تطبیق هم‌خوان است.',
  ocr: 'در حال استخراج دادهٔ رسید', ocr_timeout: 'استخراج اطلاعات رسید کامل نشد.',
  replaced: 'تصویر رسید عوض شده است و بررسی دستی لازم است.',
  manual: 'این حساب روی بررسی دستی تنظیم شده است.', case: 'رسید پروندهٔ باز دارد.',
};
const icons = {
  today: 'M3 11 12 3l9 8v9h-6v-6H9v6H3Z', receipts: 'M6 3h12v18l-3-2-3 2-3-2-3 2Z M9 8h6 M9 12h6',
  follow: 'M20 7a8 8 0 1 0 1 8 M20 3v5h-5', settings: 'M12 3l2 3 4 1 1 4 2 2-3 3-1 4-4 1-3-2-4-1-1-4-2-3 3-2 1-4Z M15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z',
  image: 'M3 5h18v14H3Z M3 16l5-5 4 4 3-3 6 6 M16 9h.1',
  bank: 'M3 9h18L12 3Z M5 10v7m5-7v7m4-7v7m5-7v7M3 20h18',
};

function node(name, attr) {
  const item = document.createElement(name);
  if (attr) Object.keys(attr).forEach(key => item.setAttribute(key, attr[key]));
  function append(child) {
    if (Array.isArray(child)) { child.forEach(append); return; }
    if (child !== null && child !== undefined) item.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  Array.prototype.slice.call(arguments, 2).forEach(append);
  return item;
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', 'ico');
  svg.setAttribute('aria-hidden', 'true');
  path.setAttribute('d', icons[name]);
  svg.append(path);
  return svg;
}

function button(label, action, style) {
  const out = node('button', {type: 'button', class: style || ''}, label);
  out.addEventListener('click', action);
  return out;
}
function replace(container, children) {
  container.textContent = '';
  container.append.apply(container, children);
}
function ltr(text) { return node('bdi', {dir: 'ltr'}, text == null ? '—' : text); }
function format(value) { return new Intl.NumberFormat('en-US').format(value); }
function money(value) { return value == null ? '—' : node('span', null, ltr(format(value)), ' تومان'); }
function normalizedDigits(value) {
  return value.replace(/[۰-۹٠-٩]/g, c => String(c.charCodeAt(0) & 15));
}
function field(name, input) { return node('label', {class: 'form-row'}, node('span', null, name), input); }
function message(text) { return node('p', {class: 'banner', role: 'status'}, text); }
function failure(error) { return node('p', {class: 'card', role: 'alert'}, error.message || 'خطای اتصال'); }

window.nativeDone = (id, json) => {
  const result = JSON.parse(json), handler = pending.get(id);
  if (!handler) return;
  pending.delete(id);
  if (result.error) {
    const error = new Error(result.error);
    error.status = result.status;
    handler.reject(error);
  } else handler.resolve(result.value);
};

function native(method, args) {
  return new Promise((resolve, reject) => {
    const id = ++serial;
    pending.set(id, {resolve, reject});
    window.ReceiptNative.call(id, method, JSON.stringify({...args, profile_id:session.profile_id || ''}));
  });
}

const samples = [
  {id: 1043, amount: 560000, status: 'confirmed', submitted: '1405/09/23 10:15', transaction: '1405/09/23 10:14', reason: 'existing_order'},
  {id: 1042, amount: 385000, status: 'simulated', submitted: '1405/09/23 10:02', transaction: '1405/09/23 10:02', reason: 'test_only'},
  {id: 1041, amount: 475000, status: 'waiting', submitted: '1405/09/23 10:11', reason: 'no_signal'},
  {id: 1040, amount: 219000, status: 'review', submitted: '1405/09/23 09:42', reason: 'unreadable_or_conflict'},
];
const demoSettings = {card_id: 1, suffix: '4821', mode: 'suggest', wait_seconds: 1800, match_seconds: 60, ceiling: 0, paused: true};

async function api(method, args) {
  if (!demo) return native(method, args);
  if (method === 'orders') {
    return {day: '1405/09/23', timezone: 'Asia/Tehran', more: false,
      counts: samples.reduce((totals, item) => { totals[item.status] = (totals[item.status] || 0) + 1; return totals; }, {}),
      items: samples.filter(x => (!args.id || String(x.id) === String(args.id)) && (!args.status || x.status === args.status))};
  }
  if (method === 'detail') {
    const item = samples.find(x => x.id === args.id);
    return Object.assign({}, item, {suffix: '4821', has_image: true,
      receipt: {amount: item.amount, suffix: '4821'},
      signal: item.status === 'simulated' ? {amount: item.amount, suffix: '4821', received: '1405/09/23 10:25', transaction: item.transaction} : null});
  }
  if (method === 'flag') {
    const row = samples.find(x => x.id === args.id);
    row.status = 'review'; row.case_status = 'open'; row.reason = 'case';
    return {};
  }
  if (method === 'accounts') return {items: [demoSettings], editable: true};
  if (method === 'settings') { Object.assign(demoSettings, args.settings); return demoSettings; }
  throw new Error('عملیات فقط با اتصال آزمایشی در دسترس است.');
}

function islands() {
  nav.hidden = !demo && (adding || !session.connected || session.role === 'device');
  replace(nav, Object.keys(tabs).map(tab => {
    const b = button([icon(tab), node('span', {class:'island-label'}, tabs[tab])], () => navigate(tab));
    if (tab === current) b.setAttribute('aria-current', 'page');
    return b;
  }));
}

function navigate(tab) {
  current = tab;
  selected = null;
  filter = tab === 'follow' ? 'review' : '';
  search = '';
  pageOffset = 0;
  render(true);
}
window.backFromAndroid = () => {
  if (dialog.open) dialog.close();
  else if (adding) { adding = false; render(true); }
  else if (selected) { selected = null; render(true); }
  else if (current !== 'today') navigate('today');
  else title.focus();
};

function demoStart() {
  demo = true;

  navigate('today');
}

async function selectProject(id) {
  try {
    await native('selectProfile', {id});
    if (dialog.open) dialog.close();
    session = await native('session');
    adding = false; selected = null; detailData = null; current = 'today';
    filter = ''; search = ''; pageOffset = 0;
    render(true);
  } catch (e) { showError(e); }
}

function projectBar() {
  projects.hidden = demo || !session.connected || adding;
  if (projects.hidden) { replace(projects, []); return; }
  const options = (session.profiles || []).map(p => [p.id, (p.project === 'dlicence' ? 'D Licence' : 'D BOT') +
    ' · ' + (p.role === 'device' ? bt('اعلان · ••','Notifications · ••') + p.suffix : bt('بررسی','Review')) + ' · ' + p.host]);
  const select = dropdown(options, session.profile_id);
  select.setAttribute('aria-label', bt('پروژهٔ فعال','Active project'));
  select.addEventListener('change', () => { select.disabled = true; void selectProject(select.value); });
  replace(projects, [field(bt('پروژهٔ فعال','Active project'), select),
    button(bt('افزودن پروژه / دستگاه','Add project / device'), async () => {
      if(session.role==='device' && session.account?.bank_id) await native('cancelLearn');
      adding = true; selected = null; detailData = null; render(true);
    })]);
}

function login() {
  const token = node('input', {id:'panel-token', type:'password', dir:'ltr', autocomplete:'off',
    spellcheck:'false', autocapitalize:'none', maxlength:'400', required:''});
  const errors = node('p', {role:'alert'});
  const submit = node('button', {type:'submit', class:'primary'}, bt('اتصال به پنل','Connect'));
  const form = node('form', {class:'card stack'}, node('h2', null, bt('اتصال به وب‌پنل','Connect to panel')),
    node('p', {class:'muted'}, bt('لینک یک‌بارمصرف را از بخش اتصال اپ پنل بگیرید. لینک به اولین دستگاه متصل می‌شود.','Get a single-use link from the panel. It binds to the first phone to connect.')),
    field(bt('لینک لایسنس','Licence link'), token), submit, errors);
  form.addEventListener('submit', async e => {
    e.preventDefault();
    submit.disabled = true; errors.textContent = '';
    try {
      await native('pair', {panel_token:token.value.trim()});
      token.value = '';
      session = await native('session');
      adding = false; selected = null; detailData = null; current = 'today'; filter = ''; search = ''; pageOffset = 0;
      render(true);
    } catch (error) { errors.textContent = bankEnglish ? (error.status===409?'Check for an existing connection for this card or project.':
      error.status===422?'Enter a valid pairing link.':sourceError(error)) : error.message; }
    finally { submit.disabled = false; }
  });
  replace(content, [node('div', {class:'stack',dir:bankEnglish?'ltr':'rtl'}, button(bt('English','فارسی'),()=>{bankEnglish=!bankEnglish;render();}), form, adding ? button(bt('بازگشت','Back'), () => {adding = false; render(true);}) : button(bt('نمایش اطلاعات نمونه','View demo'), demoStart))]);
}

let bankEnglish=false;
const bt=(fa,en)=>bankEnglish?en:fa;
function sourceError(e) {
  if(e.status===401 || e.status===403) return bt('اتصال مجاز نیست یا منقضی شده. دسترسی دستگاه را بررسی کنید.','Connection expired or denied. Check device access.');
  if(e.status===409) return bt('زمان نمونه تمام شده یا بانک تغییر کرده است. دوباره بررسی کنید.','Sample expired or bank changed. Check again.');
  if(e.status===422) return bt('منبع قابل ثبت نیست. یک اعلان با عنوان دقیق و ثابت انتخاب کنید.','Use a notification with an exact, stable title.');
  return bt('پنل در دسترس نیست. تغییرات تأیید نشد.','Panel unavailable. Changes were not confirmed.');
}

async function device(version) {
  const refreshed=await native('session');
  if(version!==rendering) return;
  session=refreshed;
  const account=session.account||{}, id=session.profile_id;
  const current=()=>version===rendering && id===session.profile_id;
  title.textContent=bt('گوشی دریافت اعلان','Notification phone');
  const box=node('div',{class:'stack',dir:bankEnglish?'ltr':'rtl',lang:bankEnglish?'en':'fa'});
  const notice=node('p',{role:'status',class:'muted'});
  const panel=node('div',{class:'card stack'});
  const list=node('div',{class:'stack'});
  const action=async(method,args)=>{
    try { await native(method,args); if(current())await render(); }
    catch(e){if(current())notice.textContent=sourceError(e);}
  };
  box.append(button(bt('English','فارسی'),()=>{bankEnglish=!bankEnglish;render();}),
    node('h2',null,(bankEnglish?account.bank_en:account.bank_fa)||bt('حساب متصل','Paired account'),' · ',ltr('••'+account.suffix)),
    notice,message(bt('فقط بررسی دستی • تأیید منبع، واریز را اثبات نمی‌کند.','Manual review only • Source approval does not prove a deposit.')),
    node('p',null,bt('صف رمزگذاری‌شده: ','Encrypted queue: '),ltr(session.queued)),
    button(bt('دسترسی اعلان‌ها','Notification access'),()=>native('notificationAccess').catch(e=>{notice.textContent=sourceError(e);})),
    panel,list,button(bt('ارسال مجدد و تازه‌سازی','Retry and refresh'),()=>action('retry')),
    button(bt('قطع اتصال دستگاه','Disconnect phone'),disconnect));
  if(session.warning||session.syncNotice) box.prepend(message(bt('اعلان‌های ارسال‌نشده را بررسی کنید.','Check unsent notifications.')));
  replace(content,[box]);
  if(!account.bank_id){
    panel.append(node('p',null,account.title||'—',' · ',account.sms_title||''),
      node('p',null,bt('اتصال قدیمی است. برای شناسایی منبع، بانک را در پنل انتخاب و گوشی را با لینک جدید متصل کنید.',
      'Legacy connection. Select the bank in the panel and pair again to discover sources.')));
    notice.textContent=bt('اتصال قبلی • وضعیت آنلاین بررسی نشده','Legacy pairing • Live status not checked');
    return;
  }
  notice.textContent=bt('در حال بررسی اتصال…','Checking connection…');
  let rows=account.sources||[], online=false;
  try {
    const data=await native('bankSources');
    if(!current())return;
    rows=data.sources;online=true;notice.textContent=bt('اتصال پنل برقرار است','Panel connected');
  }catch(e){if(!current())return;notice.textContent=sourceError(e);}
  const kindLabel=k=>k==='bank_sms'?bt('اعلان پیامک','SMS notification'):bt('اعلان برنامهٔ بانک','Bank app notification');
  function sourceInfo(s) {
    return node('div',{class:'stack'},node('strong',null,kindLabel(s.source_kind),' · ',node('bdi',null,s.notification_title)),
      ltr(s.app_package),node('small',{class:'muted',style:'overflow-wrap:anywhere'},bt('گواهی: ','Certificate: '),ltr(s.signing_cert||bt('نامشخص','Unavailable'))));
  }
  list.append(node('h2',null,bt('منابع انتخاب‌شده','Selected sources')));
  if(!rows.length)list.append(node('p',null,bt('هنوز منبعی ثبت نشده است.','No sources added yet.')));
  for(const s of rows){
    const remove=button(bt('حذف منبع','Remove source'),()=>{
      if(window.confirm(bt('این منبع حذف شود؟','Remove this source?')))action('removeSource',{source_id:s.source_id});
    });
    remove.disabled=!online;
    list.append(node('div',{class:'card stack'},sourceInfo(s),
      node('small',null,s.sample_complete?bt('نمونهٔ محلی کامل','Complete local sample'):bt('نمونهٔ محلی ناقص','Incomplete local sample')),
      node('p',null,s.valid_until*1000>Date.now()?bt('اعتبار تا ','Valid until '):bt('منقضی • ','Expired • '),
        new Date(s.valid_until*1000).toLocaleString(bankEnglish?'en-GB':'fa-IR')),remove));
  }
  const cancel=button(bt('لغو شناسایی','Cancel discovery'),()=>action('cancelLearn'));
  let shownSample;
  async function check() {
    if(!current())return;
    try{
      const data=await native('sample');
      if(!current())return;
      if(!data.waiting){await render();return;}
      if(!data.sample){setTimeout(check,1200);return;}
      const s=data.sample;
      setTimeout(check,1200);
      if(shownSample===s.id)return;
      shownSample=s.id;
      const verified=node('input',{type:'checkbox'});
      const save=button(bt('ثبت همین منبع','Add this exact source'),async()=>{
        if(!verified.checked)return;
        save.disabled=true;
        await action('confirmSource',{sample_id:s.id,confirmed:true});
        save.disabled=!verified.checked;
      },'primary');
      save.disabled=true;
      verified.onchange=()=>{save.disabled=!verified.checked;};
      replace(panel,[node('h2',null,bt('نمونهٔ محلی','Local sample')),sourceInfo(s),
        node('p',null,s.reported?bt('گزارش‌شده • تأییدنشده','Reported • unverified'):bt('منبع جدید • تأییدنشده','New source • unverified')),
        node('p',null,s.amount_irt?format(s.amount_irt)+bt(' تومان · ',' toman · ')+s.time:bt('مبلغ یا مقصد قابل تطبیق نیست.','Amount or destination not matched.')),
        node('p',null,s.complete?bt('اطلاعات برای بررسی دستی موجود است.','Details available for manual review.'):bt('نمونه ناقص است و تراکنش ارسال نمی‌شود.','Incomplete sample. No transaction will be sent.')),
        node('label',null,verified,' ',bt('منبع و واریز واقعی را با گردش حساب تطبیق دادم.','I checked this source and deposit against the bank statement.')),save,cancel]);
    }catch(e){if(current())notice.textContent=sourceError(e);}
  }
  async function start(kind){
    try{
      await native('learn',{kind});
      if(!current())return;
      replace(panel,[message(bt('تا ۵ دقیقه صفحه را باز نگه دارید و منتظر یک واریز واقعی بمانید. متن اعلان ذخیره یا ارسال نمی‌شود.',
        'Keep this screen open for up to five minutes for a real deposit. Notification text stays transient and local.')),cancel]);
      await check();
    }catch(e){notice.textContent=sourceError(e);}
  }
  panel.append(node('h2',null,bt('افزودن منبع','Add source')),
    node('p',null,bt('پس از دادن دسترسی، نوع اعلان را انتخاب کنید. برای هر فرستندهٔ تازه همین کار را تکرار کنید.',
      'Grant access, then select a notification type. Repeat for each new sender.')));
  for(const kind of ['bank_notification','bank_sms']){
    const b=button(kindLabel(kind),()=>start(kind),'primary');b.disabled=!online;panel.append(b);
  }
  if((await native('sample')).waiting && current()){replace(panel,[cancel]);check();}
}

async function disconnect() {
  if (session.role === 'device' && session.queued && !window.confirm(bt('با قطع اتصال، اعلان‌های ارسال‌نشده پاک می‌شوند. ادامه می‌دهید؟','Disconnecting clears unsent notifications. Continue?'))) return;
  try {
    await native('disconnect');
    session = await native('session'); selected = null; detailData = null; current = 'today'; adding = false; filter = ''; search = ''; pageOffset = 0;
    render(true);
  } catch (e) { showError(e); }
}

function showError(error) { content.prepend(failure(error)); announce.textContent = error.message; }
function row(item) {
  return button([
    node('div', {class:'order-top'}, node('span', {class:'icon-row order-id'}, icon('receipts'), ltr('#' + item.id)),
      node('span', {class:'badge '+item.status}, labels[item.status] || 'وضعیت نامشخص')),
    node('div', null, money(item.amount)), node('time', {class:'muted mini', dir:'ltr'}, item.submitted || '—')
  ], () => { selected = item.id; render(true); }, 'order card');
}

function dropdown(values, initial) {
  const select = node('select', null, values.map(([value, name]) => node('option', {value}, name)));
  select.value = String(initial);
  return select;
}

async function list(version) {
  const today = current === 'today', requested = await api('orders', {
    today, status:filter, id:search, offset:pageOffset
  });
  if (version !== rendering) return;
  const items = requested.items || [];
  const filters = dropdown([['','همهٔ وضعیت‌ها']].concat(Object.keys(labels).map(k => [k, labels[k]])), filter);
  filters.addEventListener('change', () => { filter = filters.value; pageOffset = 0; render(); });
  const input = node('input',{inputmode:session.project === 'dlicence' ? 'text' : 'numeric',type:'search',dir:'ltr','aria-label':'شماره سفارش',placeholder:'#1042'});
  input.value = search;
  const submit = node('button', {type:'submit'}, 'جست‌وجو');
  const form = node('form',{class:'search'},input,submit);
  form.addEventListener('submit', e => {
    e.preventDefault();
    search = normalizedDigits(input.value).replace(session.project === 'dlicence' ? /[^A-Za-z0-9_-]/g : /[^0-9]/g,'').slice(0,64);
    pageOffset = 0; render();
  });
  const overview = today ? node('div', {class:'metrics'},
    [['confirmed','تأییدشده'], ['waiting','در انتظار'], ['review','نیازمند بررسی']].map(([key,label]) =>
      node('div',{class:'card counter '+key},node('strong', {dir:'ltr'},(requested.counts || {})[key] || 0),
        node('span',null,label)))) : null;
  replace(content, [node('div',{class:'stack'},
    demo ? message('نمایش نمونه · نتیجهٔ بانکی واقعی نیست')
      : !session.live_approval ? message('تأیید مستقیم در این سرور فعال نیست.') : null,
    node('p',{class:'muted mini'},'تاریخ پنل ',ltr(requested.day),' · ',ltr(requested.timezone)),overview,
    form,field('وضعیت رسید',filters),
    node('h2', null, today ? 'آخرین رسیدهای امروز' : current === 'follow' ? 'رسیدهای نیازمند پیگیری' : 'فهرست رسیدها'),
    items.length ? items.map(row) : node('p',{class:'card muted'},'رسیدی برای این فیلتر پیدا نشد.'),
    requested.more || pageOffset > 0 ? node('div',{class:'pair'},
      pageOffset > 0 ? button('صفحه قبل',() => {pageOffset = Math.max(0,pageOffset-50);render();}) : null,
      requested.more ? button('صفحه بعد',() => {pageOffset+=50;render();}) : null) : null)]);
}

function facts(pairs) {
  return node('dl', {class:'facts card'}, pairs.map(([key,value]) => node('div', null, node('dt',null,key),node('dd',null,value || '—'))));
}

async function showDetails(version) {
  const item = await api('detail', {id:selected});
  if (version !== rendering) return;
  detailData = item;
  const shot = node('div', {class:'stack'}, node('h3',{class:'icon-row'},icon('image'),'عکس رسید'));
  const signal = item.signal;
  const side = node('div', {class:'stack'}, node('h3',{class:'icon-row'},icon('bank'),'اعلان واریز'),
    node('div',{class:'signal-preview'},signal ? node('strong',null,'واریز ثبت‌شده') : 'اعلان موجود نیست',
      signal ? node('span',null,money(signal.amount)) : null,
      signal ? ltr('••'+signal.suffix) : null));
  if (demo) shot.append(node('div',{class:'receipt-mock','aria-label':'تصویر نمونه رسید'},'رسید نمونه',money(item.amount),ltr('••' + item.suffix)));
  else if (item.has_image) shot.append(button('نمایش تصویر رسید', async e => {
    const trigger = e.currentTarget;
    trigger.disabled = true;
    try {
      const result = await api('image',{id:item.id});
      trigger.replaceWith(node('img',{src:result.image,alt:'تصویر رسید ارسالی مشتری',class:'detail-photo'}));
    } catch (error) { trigger.disabled = false; showError(error); }
  }));
  else shot.append(node('p',{class:'muted'},'تصویر موجود نیست.'));
  const openButton = button('بررسی در ربات', async () => {
    try { await native('bot',{link:item.bot_link}); } catch (e) { showError(e); }
  }, 'primary');
  openButton.disabled = !item.bot_link || demo;
  const approve = item.approval_snapshot ? button('تأیید پرداخت و تحویل سرویس', async e => {
    if (!window.confirm('تحویل سرویس برای سفارش #' + item.id + ' به مبلغ ' + format(item.amount) + ' تومان شروع شود؟')) return;
    const trigger = e.currentTarget;
    trigger.disabled = true;
    try {
      await api('approve', {id:item.id, snapshot:item.approval_snapshot, amount:item.amount});
      announce.textContent = 'تأیید در پروژهٔ فعال ثبت شد.';
      await render();
    } catch (error) { trigger.disabled = false; showError(error); }
  }, 'primary') : null;
  const reject = !demo && item.approval_snapshot ? button('رد رسید', async e => {
    if (!window.confirm('رسید سفارش #' + item.id + ' رد شود؟')) return;
    const trigger = e.currentTarget;
    trigger.disabled = true;
    try {
      await api('reject', {id:item.id, snapshot:item.approval_snapshot, amount:item.amount});
      announce.textContent = 'رد رسید در پروژهٔ فعال ثبت شد.';
      await render();
    } catch (error) { trigger.disabled = false; showError(error); }
  }, 'warn') : null;
  const statusNote = item.status === 'confirmed' && item.buyer_notified === false
    ? 'پرداخت تأیید شده است. ارسال پیام به خریدار هنوز ثبت نشده است.'
    : {
    queued:'تأیید ثبت شد و در صف تحویل است.',
    running:'D BOT در حال تحویل سرویس است.',
    attention:'نتیجهٔ تحویل نیازمند بررسی مدیر در D BOT است.',
    cancelled:'درخواست تحویل پیش از اجرا متوقف شد.'
  }[item.approval_state];
  replace(content,[node('div',{class:'stack'},
    button('بازگشت به فهرست',window.backFromAndroid),
    node('p',null,node('bdi',{dir:'ltr'},'#'+item.id),' · ',labels[item.status]),
    node('div',{class:'pair'}, node('section',{class:'card'},shot),node('section',{class:'card'},side)),
    facts([['مبلغ نهایی سفارش',money(item.amount)],['مبلغ روی رسید',money(item.receipt && item.receipt.amount)],
      ['حساب مقصد',ltr('••'+item.suffix)],['مقصد روی رسید',ltr(item.receipt && item.receipt.suffix ? '••'+item.receipt.suffix : null)],
      ['زمان روی رسید',ltr(item.transaction)],['زمان تراکنش در اعلان',ltr(signal && signal.transaction)],
      ['زمان دریافت اعلان',ltr(signal && signal.received)]]),
    message('عکس رسید و اعلان، واریز قطعی را ثابت نمی‌کنند. پیش از تأیید، گردش حساب را بررسی کنید.'),
    node('div',{class:'card stack'},node('h3',null,'علت وضعیت'),node('p',{class:'muted'},reasons[item.reason] || 'در انتظار بررسی')),
    session.project === 'dlicence' ? null : button('رسید مشکل دارد',() => {
      issueError.textContent = ''; document.getElementById('reason').value = ''; dialog.showModal();
    },'warn'),
    approve, reject, statusNote ? message(statusNote) : null,
    item.status === 'delivering' ? button('به‌روزرسانی وضعیت', () => render()) : null,
    session.project === 'dlicence' ? null : openButton,
    session.project !== 'dlicence' && !item.bot_link && !demo ? node('p',{class:'muted mini'},'پس از ثبت پرونده و تنظیم ربات، لینک بررسی در دسترس است.') : null)]);
  if (item.approval_state === 'queued' || item.approval_state === 'running') {
    window.setTimeout(() => { if (rendering === version && selected === item.id) void render(); }, 5000);
  }
}

document.getElementById('cancel-issue').addEventListener('click', () => dialog.close());
document.getElementById('issue-form').addEventListener('submit', async e => {
  e.preventDefault();
  const submit = e.target.querySelector('button[type=submit]');
  submit.disabled = true; issueError.textContent = '';
  try {
    await api('flag',{id:detailData.id,reason:document.getElementById('reason').value.trim()});
    dialog.close(); announce.textContent = 'پرونده ثبت شد.'; render();
  } catch (error) { issueError.textContent = error.message; }
  finally { submit.disabled = false; }
});

async function settings(version) {
  const result = await api('accounts');
  if (version !== rendering) return;
  const forms = result.items.map(account => {
    if (!demo && session.project === 'dlicence') {
      return node('section',{class:'card stack'},node('h2',null,'حساب ',ltr('••'+account.suffix)),
        message('بانک را در پنل انتخاب و منبع را روی گوشی اعلان ثبت کنید. تأیید پرداخت دستی است.'));
    }
    const definitions = [
      ['manual','دستی','بررسی همه رسیدها به‌صورت دستی'],
      ['suggest','پیشنهاد تطبیق','نتیجه برای بررسی نمایش داده می‌شود.'],
      ['auto',demo ? 'خودکار آزمایشی' : 'خودکار (غیرفعال)',demo ? 'ثبت فرمان آزمایشی' : 'منبع مستقل تأیید بانکی متصل نیست.']
    ];
    const modes = node('fieldset',null,node('legend',{class:'sr'},'روش تطبیق حساب'),
      definitions.map(([mode,label,help]) => {
        const radio = node('input',{type:'radio', name:'mode-'+account.card_id, value:mode});
        radio.checked = account.mode === mode; radio.disabled = !result.editable || (!demo && mode==='auto');
        return node('label',{class:'choice card'+(radio.checked ? ' selected' : '')},radio,node('span',null,node('strong',null,label),
          node('span',{class:'muted mini'},node('br'),help)));
      }));
    modes.addEventListener('change', () => {
      for (const option of modes.querySelectorAll('input[type=radio]')) option.parentNode.classList.toggle('selected', option.checked);
    });
    const wait = node('input',{type:'number',min:1,max:1440,value:account.wait_seconds/60,step:'any',dir:'ltr',required:''});
    const range = node('input',{type:'number',min:0,max:600,value:account.match_seconds,dir:'ltr',required:''});
    const ceiling = node('input',{type:'number',min:0,max:10000000000000,value:account.ceiling,dir:'ltr',required:''});
    const pause = node('input',{type:'checkbox'}); pause.checked = account.paused;
    [wait,range,ceiling,pause].forEach(input => {input.disabled = !result.editable;});
    const save = node('button',{type:'submit',class:'primary'},'ذخیره تنظیمات حساب');
    save.disabled = !result.editable;
    const note = node('p',{role:'status',class:'muted mini'});
    const form = node('form',{class:'stack'},node('h2',null,'حساب ',ltr('••'+account.suffix)),modes,
      node('div',{class:'card stack'},field('مهلت انتظار اعلان (دقیقه)',wait),field('بازهٔ تطبیق زمان (ثانیه)',range),
        field('سقف مبلغ (تومان)',ceiling),node('label',{class:'choice'},pause,'توقف فوری تطبیق خودکار')),
      save,note);
    form.addEventListener('submit', async e => {
      e.preventDefault(); save.disabled = true;
      const mode = modes.querySelector('input:checked').value;
      try {
        await api('settings',{id:account.card_id,settings:{mode, paused:pause.checked, wait_seconds:Math.round(Number(wait.value)*60),
          match_seconds:Number(range.value),ceiling:Number(ceiling.value)}});
        note.textContent = 'تنظیمات ثبت شد.';
      } catch (error) { note.textContent = error.message; }
      finally { save.disabled = false; }
    });
    return form;
  });
  replace(content,[node('div',{class:'stack'},!demo ? button('لینک لایسنس',()=>{adding=true;render(true);}) : null,message('تأیید خودکار غیرفعال است. منبع بانکی را روی گوشی دریافت اعلان ثبت کنید.'),forms,
    forms.length ? null : node('div',{class:'card muted'},'حساب قابل مشاهده‌ای تعریف نشده است.'),
    session.preview ? null : button(demo ? 'خروج از نمایش نمونه' : 'قطع اتصال این دستگاه',() => {
      if (demo) { demo = false; render(true); }
      else disconnect();
    }))]);
}

async function render(focus) {
  const version = ++rendering;
  title.textContent = selected ? 'جزئیات رسید' : !demo && (!session.connected || adding) ? bt('مدیریت رسید','Receipts')
    : session.role === 'device' && !demo ? 'گوشی دریافت اعلان' : headings[current];
  islands();
  projectBar();
  content.setAttribute('aria-busy','true');
  try {
    if (!demo && (!session.connected || adding)) login();
    else {
      replace(content,[node('p',{class:'card',role:'status'},'در حال دریافت اطلاعات…')]);
      if (!demo && session.role === 'device') await device(version);
      else if (selected) await showDetails(version);
      else if (current === 'settings') await settings(version);
      else await list(version);
    }
  } catch (e) {
    if (version === rendering) replace(content,[node('div',{class:'stack'},failure(e),
      button('تلاش دوباره',() => render()),!demo ? button('بازگشت به اتصال',disconnect) : null)]);
  } finally {
    if (version === rendering) {
      content.setAttribute('aria-busy','false');
      if (focus) { title.focus(); window.scrollTo(0,0); }
    }
  }
}

(async () => {
  if (!window.ReceiptNative && new URLSearchParams(location.search).has('demo')) { demoStart(); return; }
  if (window.ReceiptNative) {
    try { session = await native('session'); if (session.preview) { demoStart(); return; } } catch (e) { announce.textContent = e.message; }
  }
  render();
})();


let nextWatch = 0, watching = false, changeProfile = '', changeCursor = '';
async function watchReceipts() {
  if (Date.now()<nextWatch || watching || document.hidden || !session.connected || demo || adding ||
      session.project !== 'dbot' || session.role !== 'review') return;
  watching = true;
  const profile = session.profile_id;
  if (profile !== changeProfile) { changeCursor = ''; changeProfile = profile; }
  let pause = 500;
  try {
    const result = await native('changes',{cursor:changeCursor});
    if (profile !== session.profile_id || demo || adding) return;
    if (result.cursor !== changeCursor) {
      changeCursor = result.cursor;
      if (!selected && current !== 'settings' && !document.hidden &&
          !content.contains(document.activeElement) && content.getAttribute('aria-busy') !== 'true') {
        await list(rendering);
      } else announce.textContent = 'فهرست رسیدها تغییر کرد.';
    }
  } catch (error) {
    pause = 30000;
    if (profile === session.profile_id && !demo) announce.textContent = error.message;
  } finally { watching = false; nextWatch=Date.now()+pause; setTimeout(watchReceipts,pause+20); }
}
setInterval(watchReceipts,5000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){
  changeCursor='';watchReceipts();
  if(!demo && !adding && session.role==='device')render();
}});
setInterval(async ()=>{
  if (document.hidden || !session.connected || demo || session.project !== 'dbot') return;
  const profile=session.profile_id;
  try { await native('heartbeat'); }
  catch(error) { if(profile===session.profile_id && !demo)showError(error); }
},300000);
