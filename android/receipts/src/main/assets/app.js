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
const headings = {today: 'مدیریت رسیدها', receipts: 'رسیدها', follow: 'پیگیری پرونده‌ها', settings: 'تنظیمات'};
const labels = {
  confirmed: 'تأیید شد', waiting: 'در انتظار اعلان واریز', suggested: 'پیشنهاد تطبیق', simulated: 'تطبیق شبیه‌سازی شد',
  review: 'نیازمند بررسی', queued: 'در صف بررسی', processing: 'در حال خواندن رسید', delivering: 'در حال تحویل', rejected:'رد شد',
};
const reasons = {
  local_exact: 'تحویل خودکار با تطبیق مبلغ، مقصد، زمان و شناسهٔ پیگیری در منبع انتخابی انجام شد.',
  settling: 'در انتظار بررسی رویداد یا رسید تکراری.',
  live_evidence_required: 'منبع معتبر، شناسهٔ دقیق تراکنش یا شرایط تأیید خودکار کامل نیست؛ بررسی دستی لازم است.',
  reference_conflict: 'شناسه‌های پیگیری رسید و اعلان یکسان نیستند.',
  delivery_unknown: 'نتیجهٔ تحویل نامشخص است. پیش از هر اقدام، وضعیت سرویس را در پنل بررسی کنید.',
  existing_order: 'وضعیت ثبت‌شده در D Bot', no_signal: 'هنوز اعلان معتبری دریافت نشده است.',
  unreadable_or_conflict: 'زمان، مبلغ یا مقصد خوانا نیست یا با سفارش سازگار نیست.',
  deadline: 'مهلت انتظار اعلان پایان یافت.', late: 'اعلان پس از پایان مهلت رسیده است.',
  ambiguous: 'اعلان یا سفارش یکتا نیست.', ceiling: 'مبلغ از سقف تعیین‌شده بالاتر است.',
  test_only: 'نتیجهٔ آزمایشی ثبت شد. تحویل واقعی در این محیط غیرفعال است.',
  match: 'مبلغ دقیق، حساب مقصد و زمان تراکنش در بازهٔ تطبیق هم‌خوان است.',
  ocr: 'در حال استخراج دادهٔ رسید', ocr_timeout: 'استخراج اطلاعات رسید کامل نشد.',
  replaced: 'تصویر رسید عوض شده است و بررسی دستی لازم است.',
  manual: 'این حساب روی بررسی دستی تنظیم شده است.', case: 'رسید پروندهٔ باز دارد.',
};
const icons={
  today:'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M7 3v4m10-4v4M3 10h18',
  receipts:'M5 3h14v18l-3.5-2-3.5 2-3.5-2L5 21Z M9 8h6 M9 12h6 M9 16h3',
  follow:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5.5 5.5',
  settings:'M9.6 2h4.8l.6 2.7 2 .9 2.5-1.1 2.3 4-2 1.8v3.4l2 1.8-2.3 4-2.5-1.1-2 .9-.6 2.7H9.6L9 19.3l-2-.9-2.5 1.1-2.3-4 2-1.8v-3.4l-2-1.8 2.3-4L7 5.6l2-.9Z M15.5 12a3.5 3.5 0 1 0-7 0 3.5 3.5 0 1 0 7 0',
  bank:'M3 9h18L12 3Z M5 10v7m5-7v7m4-7v7m5-7v7M3 20h18',
  ok:'M22 12a10 10 0 1 0-20 0 10 10 0 1 0 20 0M7 12l3.3 3.3L17 8.7',
  clock:'M22 12a10 10 0 1 0-20 0 10 10 0 1 0 20 0M12 5.5V12l4 4',
  alert:'M10 4Q12 1 14 4L22 18Q23 21 20 21H4Q1 21 2 18ZM12 9v4m0 4h.01',
  shield:'M12 2l9 4v5q0 7-9 11Q3 18 3 11V6Z M8 12l3 3 5-6',
  tick:'M4 13l5 5L20 6', close:'M5 5l14 14M19 5L5 19',back:'M9 5l7 7-7 7',
  left:'M15 5l-7 7 7 7',down:'M6 9l6 6 6-6',plus:'M4 12h16M12 4v16',
  refresh:'M20 5v6h-6M4 19v-6h6M20 11a8 8 0 0 0-15-3M4 13a8 8 0 0 0 15 3',
  sms:'M5 4h14q3 0 3 3v9q0 2-3 2H9l-5 4v-4q-2 0-2-2V7q0-3 3-3ZM8 11h.1m3.9 0h.1m3.9 0h.1',
  expand:'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6M3 3l6 6m6 6 6 6',
  link:'M10 14l4-4M7 12l-2 2a4 4 0 0 0 6 6l3-3 M17 12l2-2a4 4 0 0 0-6-6l-3 3'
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
function format(value) { return new Intl.NumberFormat('fa-IR').format(value); }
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

function bankConsent(method) {
  const sms=method==='smsAccess';
  const scope=sms?bt('اندروید پیامک‌های جدید را در اختیار DApp می‌گذارد. برنامه صندوق پیامک را نمی‌خواند.',
    'Android makes new SMS available to DApp. DApp does not read your inbox.'):
    bt('اندروید دسترسی به اعلان‌های برنامه‌های دیگر را می‌دهد. هنگام شناسایی منبع، اعلان‌های مرتبط روی گوشی بررسی می‌شوند.',
    'Android grants access to other apps’ notifications. During setup, potential sources are checked on this phone.');
  return window.confirm(scope+'\n\n'+bt(
    'برای تطبیق رسید، حتی در پس‌زمینه، مبلغ، مشخصات مقصد، زمان، پیگیری و مشخصات منبع واریزهای منطبق در صف رمزگذاری‌شده قرار می‌گیرند و به پنل متصل ارسال می‌شوند. متن کامل و رمز یک‌بارمصرف ارسال نمی‌شود. دسترسی اختیاری است و از تنظیمات اندروید قابل لغو است. موافقی؟',
    'To match receipts, even in the background, DApp queues matching deposit amounts, destination details, times, references and source details in encrypted storage and sends them to the linked panel. No full text or OTP is sent. Access is optional and can be revoked in Android settings. Allow this use?'));
}

function native(method, args) {
  if((method==='smsAccess'||method==='notificationAccess')&&!bankConsent(method))
    return Promise.resolve({cancelled:true});
  return new Promise((resolve, reject) => {
    const id = ++serial;
    pending.set(id, {resolve, reject});
    window.ReceiptNative.call(id, method, JSON.stringify({...args, profile_id:session.profile_id || '',
      ...(bankProfile&&bankMethods.has(method)?{bank_profile:bankProfile}:{})}));
  });
}

const bar=document.getElementById('bar');
const photo=document.getElementById('photo');
let demoBank=false;
let sourceEditor=false;
let bankProfile='';
const bankMethods=new Set(['receiverSession','learn','sample','cancelLearn','confirmSource','removeSource','bankSources','notificationAccess','smsAccess','retry']);
let connection='checking';
let decisionPending=false;
let bankEnglish=false;
let previousScroll=0;
const bt=(fa,en)=>bankEnglish?en:fa;
const bankScreen=()=>demo ? demoBank : (!!bankProfile||session.role==='device') && !adding;
const project=()=>session.project==='dlicence'?'D Licence':'D BOT';
const faDigits=v=>String(v).replace(/[0-9]/g,d=>'۰۱۲۳۴۵۶۷۸۹'[d]);
const stamp=v=>ltr(v?faDigits(v):null);
const ref=v=>ltr('#'+(/^[0-9]+$/.test(String(v))?faDigits(v):v));
function framed(text,style='card') {return node('div',{class:style},text);}
function actionIcon(name,label,action,style='ghost'){
  const b=button(icon(name),action,style);
  b.setAttribute('aria-label',label);
  return b;
}
function bankName(bank){
  const name=bank.bank_fa;
  if(!name)return 'رسید پرداخت';
  return /^(بانک|مؤسسه|مصرف)/.test(name)?name:'بانک '+name;
}
function emblem(id){
  const known=/^[a-z]{2,16}$/.test(id||'') && id!=='dbot';
  return node('span',{class:known?'emblem logo-'+id:'glyph','aria-hidden':'true'},known?null:icon('bank'));
}
function indicate(state){
  connection=state;
  const pill=document.getElementById('connection');
  if(!pill)return;
  pill.className='connection '+(demo?'sample':state);
  const label=demo?bt('نسخهٔ نمایشی','Preview'):state==='online'?bt('متصل','Connected'):
    state==='offline'?bt('قطع ارتباط','Offline'):bt('بررسی اتصال','Checking');
  replace(pill,[node('i'),label]);
}
const samples=[
  {id:1048,amount:850000,status:'waiting',bank_id:'mellat',bank_fa:'ملت',suffix:'4821',submitted:'1405/09/23 10:42',transaction:'1405/09/23 10:41',reason:'no_signal'},
  {id:1047,amount:2000000,status:'confirmed',bank_id:'saman',bank_fa:'سامان',suffix:'0139',submitted:'1405/09/23 10:15',transaction:'1405/09/23 10:14',confirmed_at:'1405/09/23 10:18'},
  {id:1046,amount:10000000,status:'confirmed',bank_id:'melli',bank_fa:'ملی',suffix:'6725',submitted:'1405/09/23 09:47',transaction:'1405/09/23 09:45',confirmed_at:'1405/09/23 09:49'},
  {id:1045,amount:475000,status:'review',bank_id:'tejarat',bank_fa:'تجارت',suffix:'6298',submitted:'1405/09/23 09:10',reason:'unreadable_or_conflict'},
  {id:1044,amount:350000,status:'confirmed',bank_id:'mellat',bank_fa:'ملت',suffix:'4821',submitted:'1405/09/23 08:42',confirmed_at:'1405/09/23 08:45'},
  {id:1043,amount:600000,status:'suggested',bank_id:'pasargad',bank_fa:'پاسارگاد',suffix:'2045',submitted:'1405/09/23 07:25',transaction:'1405/09/23 07:24',reason:'exact_match'},
  {id:1042,amount:320000,status:'confirmed',bank_id:'sepah',bank_fa:'سپه',suffix:'4766',submitted:'1405/09/23 06:12',confirmed_at:'1405/09/23 06:15'},
  {id:1041,amount:180000,status:'confirmed',bank_id:'saman',bank_fa:'سامان',suffix:'0139',submitted:'1405/09/23 01:10',confirmed_at:'1405/09/23 01:11'}
];
const demoSettings={card_id:1,suffix:'4821',mode:'suggest',wait_seconds:1800,match_seconds:60,ceiling:0,paused:true};
const demoAccount={bank_id:'saman',bank_fa:'سامان',bank_en:'Saman',suffix:'0139',sources:[
  {source_kind:'bank_sms',notification_title:'0999920000',app_package:'sms.example',source_id:'sms'},
  {source_kind:'bank_notification',notification_title:'بلو',app_package:'com.samanpr.blu',source_id:'app'}
]};

async function api(method,args){
  if(!demo){
    const id=session.profile_id;
    try{
      const data=await native(method,args);
      if(!demo && session.profile_id===id && method!=='retry')indicate('online');
      return data;
    } catch(e){
      if(!demo && id===session.profile_id && (!e.status||[401,403,503].includes(e.status)))indicate('offline');
      throw e;
    }
  }
  // The offline demo never submits a decision or a source to a device profile.
  if(method==='orders'){
    const counts={}, hourly=Array(24).fill(0);
    for(const s of samples){
      counts[s.status]=(counts[s.status]||0)+1;
      if(s.status==='confirmed')hourly[Number(s.confirmed_at.slice(-5,-3))]+=s.amount;
    }
    return {day:'1405/09/23',timezone:'Asia/Tehran',more:false,counts,confirmed_hourly_irt:hourly,local_hour:10,
      items:samples.filter(s=>(!args.id||String(s.id)===String(args.id))&&(!args.status||s.status===args.status))};
  }
  if(method==='detail'){
    const s=samples.find(row=>row.id===args.id);
    return {...s,has_image:true,receipt:{amount:s.amount,suffix:s.suffix},
      signal:s.status==='suggested'?{amount:s.amount,suffix:s.suffix,received:s.submitted,transaction:s.transaction}:null};
  }
  if(method==='flag'){
    const s=samples.find(row=>row.id===args.id);
    if(s.status!=='confirmed')s.status='review';
    s.reason='case';s.case_status='open';return {};
  }
  if(method==='accounts')return {items:[demoSettings],editable:true};
  if(method==='settings'){Object.assign(demoSettings,args.settings);return {};}
  throw new Error('عملیات واقعی در پیش‌نمایش غیرفعال است.');
}

function islands(){
  nav.hidden=!!selected||adding||bankScreen()||(!demo&&!session.connected);
  replace(nav,Object.keys(tabs).map(tab=>{
    const b=button([icon(tab),node('span',null,tabs[tab])],()=>navigate(tab));
    if(tab===current)b.setAttribute('aria-current','page');
    return b;
  }));
}
function navigate(tab,status=''){
  current=tab;selected=null;detailData=null;
  filter=tab==='follow'?'review':status;
  search='';pageOffset=0;render(true);
}
function back(){
  if(photo.open){photo.close();return;}
  if(dialog.open){dialog.close();return;}
  if(!projects.hidden){toggleProjects();return;}
  if(adding){adding=false;if(session.role!=='device')bankEnglish=false;render(true);return;}
  if(selected){
    selected=null;detailData=null;
    render(true).then(()=>{if(!selected)window.scrollTo(0,previousScroll);});
    return;
  }
  if(sourceEditor){closeSource();return;}
  if(bankProfile){bankProfile='';bankEnglish=false;render(true);return;}
  if(demoBank){demoBank=false;bankEnglish=false;render(true);return;}
  if(current!=='today')navigate('today');
  else title.focus();
}
window.backFromAndroid=back;
function demoStart(){demo=true;bankEnglish=false;demoBank=false;navigate('today');}
async function selectProject(id){
  try{
    await native('selectProfile',{id});
    session=await native('session');
    adding=false;sourceEditor=false;bankProfile='';connection='checking';bankEnglish=false;
    navigate('today');
  }catch(e){
    showError(e);
    const select=projects.querySelector('select');
    if(select){select.value=session.profile_id;select.disabled=false;}
  }
}
async function addProject(){
  try{
    if(!session.review_only&&(bankProfile||(session.role==='device'&&session.account&&session.account.bank_id)))await native('cancelLearn');
    bankProfile='';
    sourceEditor=false;adding=true;selected=null;detailData=null;render(true);
  }catch(e){showError(e);}
}
function toggleProjects(){
  projects.hidden=!projects.hidden;
  const b=document.getElementById('switcher');
  if(b)b.setAttribute('aria-expanded',String(!projects.hidden));
}
function brand(){
  return node('div',{class:'wordmark',dir:'ltr'},node('span',{class:'brand-type'},'DApp',node('small',null,'D BOT')),
    node('img',{class:'mark',src:'dapp-emblem.webp',alt:''}));
}
function projectBar(){
  projects.hidden=true;
  const isBank=bankScreen(), loginVisible=!demo&&(!session.connected||adding);
  const secondary=selected||isBank;
  const top=secondary?node('div',{class:'bar-title'},selected||demoBank||sourceEditor||bankProfile?
    actionIcon('back',bt('بازگشت','Back'),back):null,node('strong',null,title.textContent)):brand();
  const status=node('span',{id:'connection'});
  const controls=node('div',{class:'controls'});
  if(isBank||loginVisible)controls.append(button(bt('English','فارسی'),()=>{bankEnglish=!bankEnglish;render();},'lang'));
  if(!loginVisible){
    if(demo||selected||bankProfile)controls.append(status);
    else {
      const switcher=button([status,icon('down')],toggleProjects,'switcher');
      switcher.id='switcher';switcher.setAttribute('aria-expanded','false');
      switcher.setAttribute('aria-label',bt('اتصال و تغییر پروژه','Connection and profiles'));
      controls.append(switcher);
    }
  }
  if(!isBank && !selected && !loginVisible)controls.append(actionIcon('refresh','به‌روزرسانی',()=>render(),'round'));
  replace(bar,[top,controls]);indicate(connection);
  const context=document.getElementById('project-name');
  context.hidden=demo||loginVisible||!session.host;
  replace(context,context.hidden?[]:[ltr(project()),'·',ltr(session.host)]);
  title.className=secondary||loginVisible?'sr':'';
  if(demo||!session.connected||adding||selected||bankProfile){replace(projects,[]);return;}
  const options=(session.profiles||[]).map(p=>[p.id,(p.project==='dlicence'?'D Licence':'D BOT')+
    ' · '+(p.role==='device'?bt('اعلان · ••','Notifications · ••')+p.suffix:bt('بررسی','Review'))+' · '+p.host]);
  const select=dropdown(options,session.profile_id);
  select.addEventListener('change',()=>{select.disabled=true;void selectProject(select.value);});
  replace(projects,[field(bt('پروژهٔ فعال','Active project'),select),button([icon('plus'),bt('افزودن پروژه / دستگاه','Add project / device')],addProject)]);
}
function login(){
  const token=node('input',{id:'panel-token',type:'password',dir:'ltr',autocomplete:'off',spellcheck:'false',
    autocapitalize:'none',maxlength:'400',required:'',placeholder:'https://…'});
  const errors=node('p',{role:'alert'});
  const submit=node('button',{type:'submit',class:'primary'},icon('link'),bt('اتصال به پنل','Connect'));
  const form=node('form',{class:'card stack login'},node('h2',null,bt('اتصال به پنل','Connect to panel')),
    node('p',{class:'muted'},session.review_only?bt('فقط لینک خصوصی مدیر را وارد کنید. اتصال ذخیره می‌شود. این نسخه پیامک و اعلان برنامه‌های دیگر را نمی‌خواند.',
      'Use the private reviewer link only. Your connection is saved. This edition cannot read SMS or other apps’ notifications.'):
      bt('لینک خصوصی پنل را فقط یک بار وارد کنید. اتصال روی همین گوشی ذخیره می‌شود.',
      'Enter the private panel link once. Your connection is saved on this phone.')),
    field(bt('لینک لایسنس','Licence link'),token),errors,submit);
  form.onsubmit=async e=>{
    e.preventDefault();submit.disabled=true;errors.textContent='';
    try{
      await native('pair',{panel_token:token.value.trim()});token.value='';
      await restore(true);
    }catch(error){errors.textContent=bankEnglish?(error.status===409?'Check for an existing profile for this card or project.':
      error.status===422?'Enter a valid pairing link.':sourceError(error)):error.message;}
    finally{submit.disabled=false;}
  };
  replace(content,[node('div',{class:'stack entry'},node('img',{src:'dapp-emblem.webp',class:'entry-badge',alt:''}),form,
    adding?button(bt('بازگشت','Back'),back):button(bt('نمایش اطلاعات نمونه','View demo'),demoStart,'subtle'),credit())]);
}
function credit(){
  return node('small',{class:'credit',dir:'ltr'},node('span',{class:'logo-dbot'}),'DApp · © 2026 Darvish Style / D BOT');
}

function sourceError(e) {
  if(e.status===401 || e.status===403) return bt('اتصال مجاز نیست یا منقضی شده. دسترسی دستگاه را بررسی کنید.','Connection expired or denied. Check device access.');
  if(e.status===409) return bt('زمان نمونه تمام شده یا بانک تغییر کرده است. دوباره بررسی کنید.','Sample expired or bank changed. Check again.');
  if(e.status===422) return bt('منبع قابل ثبت نیست. یک اعلان با عنوان دقیق و ثابت انتخاب کنید.','Use a notification with an exact, stable title.');
  return bt('پنل در دسترس نیست. تغییرات تأیید نشد.','Panel unavailable. Changes were not confirmed.');
}

async function closeSource(){
  try{
    if(!demo)await native('cancelLearn');
    sourceEditor=false;render(true);
  }catch(error){showError(error);}
}

async function device(version){
  if(session.review_only){
    const reviewers=(session.profiles||[]).filter(p=>p.role==='review');
    replace(content,[framed([
      node('h2',null,bt('بررسی رسید از پنل','Panel review')),
      message(bt('این اتصال مخصوص گوشی اعلان است و در این نسخه غیرفعال می‌ماند. اتصال و صف قبلی حذف نشده‌اند.',
        'This receiver profile is inactive in this edition. Its connection and queue are preserved.')),
      node('p',null,bt('رویدادهای ذخیره‌شده در صف','Saved events in queue'),' · ',ltr(session.queued||0)),
      ...reviewers.map(p=>button([bt('بررسی رسیدها','Review receipts'),' · ',ltr(p.host)],()=>selectProject(p.id),'primary')),
      button(bt('افزودن اتصال مدیر','Add reviewer connection'),addProject)
    ],'card stack')]);
    return;
  }
  const refreshed=demo?{account:demoAccount,queued:0}:await native(bankProfile?'receiverSession':'session');
  if(version!==rendering)return;
  if(!demo&&!bankProfile)session=refreshed;
  const account=refreshed.account||{}, id=refreshed.profile_id;
  const current=()=>version===rendering&&(demo||id===session.profile_id);
  const box=node('div',{class:'stack device',dir:bankEnglish?'ltr':'rtl',lang:bankEnglish?'en':'fa'});
  const notice=node('p',{role:'status',class:'muted mini'});
  const showSourceError=e=>{
    if(current()){notice.className='error';notice.textContent=sourceError(e);}
  };
  const permission=session.access?null:button(bt('دسترسی اعلان‌ها','Notification access'),()=>native('notificationAccess').catch(showSourceError));
  const panel=node('div',{class:'card stack enrollment'});
  const list=node('section',{class:'card sources'});
  const action=async(method,args)=>{
    try{
      await api(method,args);
      if(current()){sourceEditor=false;await render(true);}
    }catch(error){showSourceError(error);}
  };
  const identity=account.bank_id?(bankEnglish?account.bank_en:bankName(account)):bt('حساب متصل','Paired account');
  box.append(node('section',{class:'card-art'},node('img',{src:'card.svg',class:'art',alt:''}),
    node('h2',null,identity),ltr('••••  '+(bankEnglish?account.suffix:faDigits(account.suffix)))),notice);
  if(!demo && (refreshed.warning||refreshed.syncNotice))box.append(message(bt('اعلان‌های ارسال‌نشده را بررسی کنید.','Check unsent notifications.')));
  if(!sourceEditor)box.append(list);
  let policy=null;
  const more=node('div',{class:'stack tools'},node('p',{class:'muted mini'},bt('صف رمزگذاری‌شده: ','Encrypted queue: '),ltr(refreshed.queued)),
    accessPanel(true),permission,
    button(bt('ارسال مجدد و تازه‌سازی','Retry and refresh'),()=>action('retry')),
    bankProfile?button(bt('بازگشت به تنظیمات','Back to settings'),back):button(bt('قطع اتصال دستگاه','Disconnect phone'),disconnect,'warn'));
  if(!demo && !sourceEditor)box.append(more);
  if(!demo && sourceEditor && session.access)box.append(accessPanel(true));
  replace(content,[box]);
  if(!account.bank_id){
    list.append(node('h2',null,bt('اتصال قبلی','Legacy pairing')),node('p',null,account.title||'—',' · ',account.sms_title||''),
      node('p',null,bt('برای شناسایی منبع، بانک را در پنل انتخاب و گوشی را با لینک جدید متصل کنید.',
      'Select a bank in the panel and pair again to discover sources.')));
    notice.textContent=bt('وضعیت آنلاین بررسی نشده','Live status not checked');
    return;
  }
  notice.textContent=bt('در حال بررسی اتصال…','Checking connection…');
  let rows=account.sources||[], online=false;
  if(!demo){
    try{
      const data=await api('bankSources');
      if(!current())return;
      rows=data.sources;policy=data;online=true;notice.textContent=bt('اتصال پنل برقرار است','Panel connected');notice.className='sr';
    }catch(e){if(!current())return;notice.textContent=sourceError(e);}
  }else notice.textContent='';
  const kindLabel=k=>k==='direct_sms'?bt('پیامک مستقیم','Direct SMS'):k==='bank_sms'?bt('اعلان برنامهٔ پیامک','SMS notification'):bt('اعلان موبایل‌بانک','Bank app');
  function sourceLabel(s){
    const sms=['bank_sms','direct_sms'].includes(s.source_kind);
    const direct=s.source_kind==='direct_sms'||s.app_package==='android.telephony.sms';
    const kind=direct?bt('پیامک مستقیم','Direct SMS'):kindLabel(s.source_kind);
    if(sms&&account.bank_id==='saman'&&s.notification_title==='09999987641')
      return bt('بلو بانک','Blu Bank')+' · '+kind;
    return !sms&&s.app_package==='com.samanpr.blu'?bt('اعلان بلو','Blu notification'):kind;
  }
  function sourceInfo(s){
    return node('div',{class:'stack mini'},node('strong',null,sourceLabel(s),' · ',node('bdi',null,s.notification_title)),
      s.app_package==='android.telephony.sms'?bt('دریافت مستقیم پیامک','Direct SMS'):
        [ltr(s.app_package),node('small',{class:'muted'},bt('گواهی: ','Certificate: '),ltr(s.signing_cert||bt('نامشخص','Unavailable')))]);
  }
  list.append(node('h2',null,bt('منابع ثبت‌شده','Registered sources')));
  if(!rows.length)list.append(node('p',{class:'muted mini'},bt('هنوز منبعی ثبت نشده است.','No sources added yet.')));
  for(const s of rows){
    const sms=s.source_kind==='bank_sms', expired=!demo && !(s.valid_until*1000>Date.now());
    const remove=button(bt('حذف منبع','Remove source'),()=>{
      if(window.confirm(bt('این منبع حذف شود؟','Remove this source?')))action('removeSource',{source_id:s.source_id});
    },'warn');
    remove.disabled=!online;
    const pinned=!expired&&policy?.mode==='auto'&&policy.approved_sources?.includes(s.source_id);
    const label=sourceLabel(s)+(pinned?bt(' · خودکار',' · Auto'):'');
    const head=node('summary',{class:'source-row'},framed(icon(sms?'sms':'bank'),'glyph'),
      node('span',{class:'grow'},node('strong',null,label),node('bdi',{class:'muted mini',dir:'ltr'},sms?s.notification_title:s.app_package)),
      expired?node('strong',{class:'waiting'},bt('منقضی','Expired')):framed(icon('tick'),'check'),icon('down'));
    list.append(node('details',null,head,framed([sourceInfo(s),
      demo?message(bt('این منبع نمایشی است.','Demo source only.')):[
      node('small',null,s.sample_complete?bt('نمونهٔ محلی کامل','Complete local sample'):bt('نمونهٔ محلی ناقص','Incomplete local sample')),
      node('p',null,expired?bt('منقضی • ','Expired • '):bt('اعتبار تا ','Valid until '),
        s.valid_until?new Date(s.valid_until*1000).toLocaleString(bankEnglish?'en-GB':'fa-IR'):'—'),remove]],'stack sub')));
  }
  const add=button([icon('plus'),bt('افزودن منبع','Add source')],()=>{sourceEditor=true;render(true);},'primary');
  add.disabled=!online&&!demo;
  const eligible=policy?.mode==='auto'&&rows.some(s=>s.valid_until*1000>Date.now()&&policy.approved_sources?.includes(s.source_id));
  const summary=eligible ? bt('خودکار تا '+format(policy.ceiling)+' تومان · '+faDigits(policy.match_seconds)+' ثانیه',
      'Auto up to '+policy.ceiling+' toman · '+policy.match_seconds+' s') :
    policy?.mode==='manual'?bt('بررسی دستی','Manual review'):policy?bt('بدون تحویل خودکار','No automatic delivery'):
    bt('وضعیت تأیید بررسی نشده','Approval status unavailable');
  const safety=framed([icon('shield'),summary],'safe');
  if(!sourceEditor)box.insertBefore(safety,more.parentNode?more:null);
  if(!sourceEditor&&rows.length)box.insertBefore(add,more.parentNode?more:null);
  else box.insertBefore(panel,more.parentNode?more:null);
  const cancel=button(bt('لغو شناسایی','Cancel discovery'),closeSource);
  if(demo){
    if(sourceEditor)panel.append(node('h2',null,bt('افزودن منبع','Add source')),
      message(bt('در نسخهٔ متصل، یک اعلان واریز را روی گوشی شناسایی و با گردش حساب تطبیق دهید. پیش‌نمایش به اعلان‌ها دسترسی ندارد.',
      'On a paired phone, compare a real deposit with your statement. Preview has no access to notifications.')),button(bt('بازگشت','Back'),back));
    return;
  }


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
        node('p',null,s.complete?bt('نمونه کامل است. برای تأیید خودکار منبع را در وب انتخاب کنید.','Complete sample. Select this source in the web panel to enable automatic approval.'):bt('نمونه ناقص است و تراکنش ارسال نمی‌شود.','Incomplete sample. No transaction will be sent.')),
        node('label',null,verified,' ',bt('منبع و واریز واقعی را با گردش حساب تطبیق دادم.','I checked this source and deposit against the bank statement.')),save,cancel]);
    }catch(e){showSourceError(e);}
  }
  async function start(kind){
    try{
      const a=session.access, direct=kind==='direct_sms';
      if(a&&!(direct?a.sms:a.listener)){
        notice.className='banner';
        notice.textContent=direct?bt('برای دریافت مستقیم فقط مجوز پیامک جدید لازم است. اگر محدود بود، «اعلان برنامهٔ پیامک» را انتخاب کنید.',
          'Allow new SMS, or choose SMS notification if Android restricts access.'):
          bt('برای این منبع، دسترسی خواندن اعلان‌ها را به DApp بدهید و سپس منبع را دوباره انتخاب کنید.',
          'Grant DApp notification access and select the source again.');
        const permissionCard=document.getElementById('access');
        if(permissionCard&&permissionCard.scrollIntoView)permissionCard.scrollIntoView({block:'start'});
        return;
      }
      await native('learn',{kind});
      if(!current())return;
      sourceEditor=true;
      replace(panel,[message(bt('تا ۵ دقیقه صفحه را باز نگه دارید و منتظر یک واریز واقعی بمانید. متن اعلان ذخیره یا ارسال نمی‌شود.',
        'Keep this screen open for up to five minutes for a real deposit. Notification text stays transient and local.')),cancel]);
      await check();
    }catch(e){showSourceError(e);}
  }
  panel.append(node('h2',null,bt('افزودن منبع','Add source')),
    ...(permission?[permission]:[]),
    node('p',null,bt('نوع منبع را انتخاب کنید. قبل از ثبت، نمونهٔ واریز را با گردش حساب تطبیق دهید.',
      'Choose a source. Compare a deposit with your statement before saving.')));
  const kinds=['bank_notification','bank_sms'];
  if(session.access&&session.access.telephony)kinds.push('direct_sms');
  for(const kind of kinds){
    const b=button(kindLabel(kind),()=>start(kind),'primary');b.disabled=!online;panel.append(b);
  }
  if(sourceEditor)panel.append(button(bt('بازگشت','Back'),back));
  if(online && (await native('sample')).waiting && current()){
    if(!sourceEditor){sourceEditor=true;render(true);return;}
    replace(panel,[message(bt('در انتظار واریز…','Waiting for a deposit…')),cancel]);check();
  }
}

async function disconnect() {
  if(session.queued){
    if(session.review_only){
      showError(new Error('صف بانکی ارسال‌نشده محفوظ است. در این نسخه نمی‌توان اتصال دارای صف را حذف کرد.'));
      return;
    }
    showError(new Error(bt('اعلان ارسال‌نشده دارید. ابتدا ارسال مجدد را انجام دهید.','Retry queued events before disconnecting.')));
    return;
  }
  const prompt=bt('اتصال ذخیره‌شده حذف شود؟ برای اتصال دوباره ممکن است ریست در پنل و لینک جدید لازم باشد.','Remove this connection? Reconnecting may require a panel reset and new link.');
  if(!window.confirm(prompt))return;
  try {
    await native('disconnect');bankProfile='';sourceEditor=false;connection='checking';bankEnglish=false;
    session = await native('session'); selected = null; detailData = null; current = 'today'; adding = false; filter = ''; search = ''; pageOffset = 0;
    render(true);
  } catch (e) { showError(e); }
}

function showError(error) { content.prepend(failure(error)); announce.textContent = error.message; }
function tone(status){
  if(status==='confirmed')return 'confirmed';
  if(status==='rejected')return 'rejected';
  if(status==='review')return 'review';
  if(status==='suggested'||status==='simulated')return 'suggested';
  return 'waiting';
}
function row(item){
  const state=tone(item.status), status=item.status==='suggested'&&item.reason==='exact_match'?'تطبیق خودکار':labels[item.status]||'وضعیت نامشخص';
  const time=(item.submitted||'').slice(-5);
  const detail=current!=='today';
  const b=button([emblem(item.bank_id),node('div',{class:'grow'},
    node('strong',null,item.bank_id?bankName(item):['سفارش ',ref(item.id)]),
    node('span',{class:'order-money'},money(item.amount)),
    detail&&item.bank_id?node('small',{class:'muted'},ref(item.id)):null),
    node('div',{class:'row-status '+state},icon(({confirmed:'ok',rejected:'close',review:'alert',suggested:'shield'})[state]||'clock'),
      detail||item.status==='suggested'?node('small',null,status):null,stamp(detail?item.submitted:time))],()=>{
        previousScroll=window.scrollY;selected=item.id;render(true);
      },'order card');
  b.setAttribute('aria-label',[bankName(item),'سفارش',item.id,item.amount,'تومان',status,item.submitted].join('، '));
  return b;
}
function dropdown(values,initial){
  const select=node('select',null,values.map(([value,name])=>node('option',{value},name)));
  select.value=String(initial);return select;
}
function vector(tag,attrs){
  const el=document.createElementNS('http://www.w3.org/2000/svg',tag);
  Object.keys(attrs).forEach(key=>el.setAttribute(key,attrs[key]));return el;
}
function chart(points){
  const svg=vector('svg',{viewBox:'0 0 360 128',preserveAspectRatio:'none','aria-hidden':'true'});
  const defs=vector('defs',{}), grad=vector('linearGradient',{id:'haze',x2:0,y2:1});
  grad.append(vector('stop',{offset:'0%','stop-color':'#75ffff','stop-opacity':'.52'}),
    vector('stop',{offset:'100%','stop-color':'#86f5ff','stop-opacity':'0'}));
  defs.append(grad);svg.append(defs);
  for(let i=0;i<16;i++){
    svg.append(vector('path',{d:'M-10 '+(90+i*4)+' Q64 '+(65+i*7)+' 170 '+(106+i*2)+' T377 '+(75+i*5),
      stroke:'#87dbff','stroke-opacity':'.23','stroke-width':'.65',fill:'none'}));
  }
  if(!points || points.length<2 || !points.some(Boolean))return svg;
  const max=Math.max(...points), tick=137/(points.length-1);
  let d='M16 103', lastY=103;
  for(let i=1;i<points.length;i++){
    const x=16+i*tick, y=103-69*points[i]/max;
    d+=' C'+(x-tick*.55)+' '+lastY+' '+(x-tick*.45)+' '+y+' '+x+' '+y;
    lastY=y;
  }
  svg.append(vector('path',{d:d+' L153 125 H16Z',fill:'url(#haze)'}),
    vector('path',{d,stroke:'#95ffff','stroke-width':'2.4',fill:'none',class:'trend'}),
    vector('circle',{cx:153,cy:lastY,r:8,fill:'#98ffff','fill-opacity':'.3'}),
    vector('circle',{cx:153,cy:lastY,r:4,fill:'white',stroke:'#9affff','stroke-width':1.4}));
  return svg;
}
function hero(result){
  const h=result.confirmed_hourly_irt, hour=result.local_hour;
  const valid=Array.isArray(h)&&h.length===24&&Number.isInteger(hour)&&hour>=0&&hour<24&&h.every(n=>Number.isSafeInteger(n)&&n>=0);
  let total=0;
  const points=valid?[0,...h.slice(0,hour+1).map(n=>(total+=n))]:null;
  const known=valid&&Number.isSafeInteger(total);
  const caption=known?'واریزی تأییدشدهٔ امروز':'رسیدهای امروز';
  const block=node('section',{class:'hero'},chart(known?points:null),
    node('div',{class:'sum'},node('span',null,caption),node('strong',null,known?ltr(format(total)):stamp((result.counts||{}).confirmed||0)),
      node('small',null,known?'تومان':'تأییدشده')));
  if(known&&total)block.setAttribute('aria-label','مجموع تأییدهای امروز تا ساعت '+hour+'، '+format(total)+' تومان');
  return block;
}
function counters(counts){
  const pending=['waiting','review','suggested','processing'].reduce((sum,k)=>sum+(counts[k]||0),0);
  return node('div',{class:'pair metrics'},[
    ['تأیید شده',counts.confirmed||0,'ok','confirmed'],['در انتظار بررسی',pending,'clock','waiting']
  ].map(([label,count,symbol,state])=>framed([node('div',null,node('span',null,label),node('strong',null,faDigits(count))),icon(symbol)],'card metric '+state)));
}
async function list(version){
  const today=current==='today';
  const requested=await api('orders',{today,status:filter,id:search,offset:pageOffset});
  if(version!==rendering)return;
  const items=requested.items||[];
  const filters=dropdown([['','همهٔ وضعیت‌ها']].concat(Object.keys(labels).map(k=>[k,labels[k]])),filter);
  filters.setAttribute('aria-label','وضعیت رسید');
  filters.onchange=()=>{filter=filters.value;pageOffset=0;render();};
  const input=node('input',{inputmode:session.project==='dlicence'?'text':'numeric',type:'search',dir:'auto','aria-label':'شماره سفارش',placeholder:'شماره سفارش'});
  input.value=search;
  const form=node('form',{class:'search'},input,node('button',{type:'submit','aria-label':'جست‌وجو',class:'primary'},icon('follow')));
  form.onsubmit=e=>{
    e.preventDefault();
    search=normalizedDigits(input.value).replace(session.project==='dlicence'?/[^A-Za-z0-9_-]/g:/[^0-9]/g,'').slice(0,64);
    pageOffset=0;render();
  };
  const overview=today?[hero(requested),counters(requested.counts||{}),
    !demo&&session.access&&session.project==='dbot'&&!session.access.monitor?
      button([icon('bank'),'منابع بانکی و فعالیت پس‌زمینه',icon('left')],()=>navigate('settings'),'wide'):null,
    node('div',{class:'section-head'},node('h2',null,'آخرین رسیدها'),button(['مشاهده همه',icon('left')],()=>navigate('receipts'),'text-btn'))]:
    [form,current==='follow'?message('رسیدهای نیازمند بررسی و پرونده‌های باز'):filters,
     search?button('پاک کردن جست‌وجو',()=>navigate(current,filter),'text-btn'):null];
  const paginate=delta=>{pageOffset=Math.max(0,pageOffset+delta);render(true);};
  replace(content,[framed([
    !demo&&!session.live_approval?message('تأیید مستقیم در این سرور فعال نیست.'):null,
    overview,items.length?framed((today?items.slice(0,5):items).map(row),'rows'+(today?' compact':'')):
      framed([icon('receipts'),node('p',null,today?'امروز هنوز رسیدی ثبت نشده است.':'رسیدی در این فهرست نیست.')],'card empty'),
    !today && (requested.more||pageOffset>0)?framed([
      pageOffset>0?button('صفحه قبل',()=>paginate(-50)):null,
      requested.more?button('صفحه بعد',()=>paginate(50)):null],'pair'):null,
    node('small',{class:'calendar'},stamp(requested.day),' · ',ltr(requested.timezone),' · ',ltr(project()))],'stack feed')]);
}

function facts(pairs){
  return node('dl',{class:'facts'},pairs.map(([label,value])=>node('div',null,node('dt',null,label),node('dd',null,value==null?'—':value))));
}
function fakeSlip(item){
  return framed([
    node('strong',null,emblem(item.bank_id),bankName(item)),
    node('span',null,'رسید نمونه • فاقد اعتبار'),
    facts([['مبلغ',money(item.amount)],['مقصد',ltr('•••• '+faDigits(item.suffix))],
      ['زمان',stamp(item.transaction||item.submitted)],['سفارش',ref(item.id)]]),
    node('small',null,'نسخهٔ نمایشی DApp')],'slip');
}
function zoom(target){
  const copy=target.cloneNode(true);
  const close=actionIcon('close','بستن تصویر',()=>photo.close());
  const size=button([icon('expand'),'بزرگ‌نمایی'],()=>copy.classList.toggle('zoomed'));
  replace(photo,[framed([close,size],'photo-bar'),framed(copy,'photo-scroll')]);
  photo.showModal();
}
photo.addEventListener('close',()=>replace(photo,[]));

async function receiptImage(item,version,frame){
  if(!demo&&!item.has_image){replace(frame,[node('span',{class:'muted'},'تصویر موجود نیست.')]);return;}
  const retry=()=>{replace(frame,[node('span',null,'دریافت تصویر…')]);receiptImage(item,version,frame);};
  try{
    let image;
    if(demo)image=fakeSlip(item);
    else{
      const data=await api('image',{id:item.id});
      if(version!==rendering)return;
      if(!/^data:image\/jpeg;base64,/.test(data.image))throw new Error('تصویر معتبر نیست.');
      image=node('img',{src:data.image,alt:'تصویر رسید ارسالی مشتری',class:'detail-photo'});
      image.onerror=()=>replace(frame,[button('دریافت دوبارهٔ تصویر',retry)]);
    }
    const display=button([image,framed(icon('expand'),'expand')],()=>zoom(image),'image-btn');
    display.setAttribute('aria-label','بزرگ‌نمایی تصویر رسید');
    replace(frame,[display]);
  }catch(e){if(version===rendering)replace(frame,[failure(e),button('تلاش دوباره',retry)]);}
}
function decisions(item,version){
  const panel=node('div',{class:'decision'});
  const notice=node('p',{role:'alert'});
  const act=async method=>{
    if(decisionPending||version!==rendering)return;
    const accept=method==='approve', subject=session.project==='dlicence'?'صدور یا تمدید لایسنس':'تحویل سرویس';
    const prompt=(demo?'فقط در پیش‌نمایش، ':'')+(accept?(demo?'تأیید رسید':'تأیید پرداخت و '+subject):'رد رسید')+' برای سفارش #'+item.id+' به مبلغ '+format(item.amount)+' تومان در '+project()+(!demo&&session.host?' ('+session.host+')':'')+'؟';
    if(!window.confirm(prompt))return;
    if(demo){
      const sample=samples.find(s=>s.id===item.id);
      sample.status=accept?'confirmed':'rejected';sample.reason='test_only';
      if(accept)sample.confirmed_at='1405/09/23 10:45';
      await render(true);return;
    }
    decisionPending=true;
    yes.disabled=no.disabled=true;
    try{
      await api(method,{id:item.id,snapshot:item.approval_snapshot,amount:item.amount});
      if(version===rendering){
        announce.textContent=accept?'درخواست تأیید ثبت شد.':'رسید رد شد.';
        await render(true);
      }
    }catch(error){
      if(version===rendering){
        notice.textContent=error.message+' پیش از تصمیم دوباره، وضعیت را به‌روز کنید.';
        replace(panel,[notice,button([icon('refresh'),'بررسی وضعیت سفارش'],()=>render(true))]);
      }
    }finally{decisionPending=false;}
  };
  const yes=button([icon('tick'),'تأیید رسید'],()=>act('approve'),'primary');
  const no=button([icon('close'),'رد رسید'],()=>act('reject'),'warn');
  panel.append(framed([yes,no],'pair'));return panel;
}
async function showDetails(version){
  const item=await api('detail',{id:selected});
  if(version!==rendering)return;
  detailData=item;
  const signal=item.signal;
  const frame=framed(node('span',{role:'status'},'دریافت تصویر…'),'frame');
  const pending=['waiting','review','suggested','processing'].includes(item.status);
  const canDecide=demo?pending&&item.case_status!=='open':!!item.approval_snapshot;
  const statusNote=item.status==='confirmed'&&item.buyer_notified===false?
    'پرداخت تأیید شده است. ارسال پیام به خریدار هنوز ثبت نشده است.':{
      queued:'تأیید ثبت شد و در صف تحویل است.',running:'D BOT در حال تحویل سرویس است.',
      attention:'نتیجهٔ تحویل نیازمند بررسی مدیر در D BOT است.',cancelled:'درخواست تحویل پیش از اجرا متوقف شد.'
    }[item.approval_state];
  const info=[['بانک مقصد',item.bank_fa?bankName(item):'ثبت نشده'],['کارت مقصد',item.suffix?ltr('•••• '+faDigits(item.suffix)):null],
    ['زمان ثبت رسید',stamp(item.submitted)],['شماره سفارش',ref(item.id)]];
  if(item.license_name)info.push(['نام لایسنس',item.license_name]);
  if(item.confirmed_at)info.push(['زمان تأیید',stamp(item.confirmed_at)]);
  const exact=item.status==='suggested'&&item.reason==='exact_match'&&!!signal;
  const match=node('details',{class:'card evidence'+(exact?' matched':'')},
    node('summary',null,icon(exact?'shield':'bank'),exact?'تطبیق خودکار رسید و اعلان':'مقایسهٔ رسید و اعلان',icon('down')),
    exact?node('p',{class:'mini'},'مبلغ و چهار رقم آخر مقصد یکسان است. زمان در بازهٔ مجاز است و شناسهٔ پیگیری یکسان است. واریز هنوز از بانک استعلام نشده است.'):null,
    facts([['مبلغ سفارش',money(item.amount)],['مبلغ روی رسید',money((item.receipt||{}).amount)],
      ['مقصد روی رسید',item.receipt&&item.receipt.suffix?ltr('•••• '+faDigits(item.receipt.suffix)):null],
      ['زمان روی رسید',stamp(item.transaction)]]),
    signal?facts([['مبلغ اعلان',money(signal.amount)],['مقصد اعلان',signal.suffix?ltr('•••• '+faDigits(signal.suffix)):null],
      ['زمان واریز',stamp(signal.transaction)],['زمان دریافت اعلان',stamp(signal.received)]]):
    node('p',{class:'muted mini'},'اعلان بانکی منطبق موجود نیست.'));
  if(exact)match.open=true;
  const extra=[];
  if(session.project!=='dlicence'){
    if(item.case_status!=='open')extra.push(button([icon('alert'),'گزارش مشکل'],()=>{
      issueError.textContent='';document.getElementById('reason').value='';dialog.showModal();
    },'text-btn'));
    if(item.case_status==='open'&&!item.bot_link&&!demo)extra.push(message('پرونده باز است. پیوند بررسی در ربات هنوز در دسترس نیست.'));
    if(item.bot_link&&!demo)extra.push(button('بررسی در ربات',async()=>{
      try{await native('bot',{link:item.bot_link});}catch(e){showError(e);}
    },'text-btn'));
  }
  replace(content,[framed([
    framed([node('span',{class:'badge '+tone(item.status)},exact?'تطبیق خودکار • منتظر تأیید':item.status==='waiting'?'در انتظار بررسی':labels[item.status]||'نامشخص'),
      node('strong',null,money(item.amount))],'focus-amount'),
    frame,framed([node('h2',null,'اطلاعات واریز'),facts(info)],'card deposit'),
    exact?match:null,
    statusNote?message(statusNote):null,
    canDecide?framed([icon('alert'),demo?'نسخهٔ نمایشی • بدون پرداخت واقعی':
      (item.reason==='no_signal'?reasons.no_signal+' ':'')+'پیش از تأیید، گردش حساب را بررسی کنید.'],'caution'):null,
    item.reason!=='no_signal'&&reasons[item.reason]?node('p',{class:'mini muted'},reasons[item.reason]):null,
    exact?null:match,
    item.status==='delivering'?button('به‌روزرسانی وضعیت',()=>render()):null,
    extra.length?framed(extra,'options'):null,
    canDecide?decisions(item,version):null],'stack detail')]);
  void receiptImage(item,version,frame);
  if(!demo&&(pending||item.status==='delivering'||['queued','running'].includes(item.approval_state))){
    watchDetail(item,version);
  }
}

// Re-read only the visible order. Never replay a decision, interrupt a
// confirmation or carry data over to a different project.
function watchDetail(item,version){
  const currentOrder=()=>version===rendering&&selected===item.id&&!demo&&!adding;
  const busy=()=>document.hidden||photo.open||dialog.open||decisionPending;
  const delay=['queued','running'].includes(item.approval_state)?5000:15000;
  window.setTimeout(async()=>{
    if(!currentOrder())return;
    if(!busy()){
      try{
        const next=await api('detail',{id:item.id});
        if(!currentOrder())return;
        if(!busy()&&next.id===item.id&&['status','reason','approval_state','case_status','approval_snapshot','amount']
          .some(k=>next[k]!==item[k])){
          announce.textContent='وضعیت رسید به‌روز شد.';
          await render();
          return;
        }
      }catch(error){
        if(!currentOrder())return;
        announce.textContent=error.message;
        if([401,403,404].includes(error.status)&&!busy()){await render();return;}
      }
    }
    if(currentOrder())watchDetail(item,version);
  },delay);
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

// Only the Android bridge can address a linked receiver. No bearer reaches this page.
function accessPanel(receiving) {
  const box=node('section',{class:'card stack access',id:'access'});
  if(!session.access||demo)return null;
  const draw=()=>{
    const a=session.access;
    const hint=node('p',{class:'mini muted',role:'status'});
    const rows=[];
    function access(name,enabled,action,help,blocked=false){
      const b=button([node('span',{class:'grow'},name),
        node('span',{class:enabled?'confirmed':'waiting'},enabled?bt('فعال','On'):bt('تنظیم','Set up')),
        icon('left')],async()=>{
          b.disabled=true;
          try{
            if(action==='monitor'){
              await native('monitor',{enabled:!enabled});
              setTimeout(window.refreshPermissions,750);
            }else{
              if((await native(action))?.cancelled)return;
              if(action==='smsAccess'||action==='alerts')
                hint.textContent=bt('اگر پنجرهٔ مجوز باز نشد، تنظیمات برنامه را بررسی کنید.','If no dialog appears, check App settings.');
            }
          }catch(e){hint.textContent=e.message;}finally{b.disabled=blocked;}
        },'wide');
      b.disabled=blocked;
      rows.push(node('div',{class:'permit'},b,node('p',{class:'mini muted'},help)));
    }
    if(!receiving&&session.project==='dbot'){
      access(bt('اعلان‌های DApp','DApp alerts'),a.notifications,'alerts',
        bt('فقط تغییر فهرست رسیدها، بدون اطلاعات بانکی.','Inbox changes only, without bank data.'));
      access(a.monitor?bt('توقف پایش رسیدها','Stop monitoring'):bt('پایش زندهٔ رسیدها','Live inbox sync'),a.monitor,'monitor',
        !a.notifications?bt('اول اعلان‌های DApp را فعال کنید.','Enable DApp alerts first.'):
        bt('با اعلان دائمی تا توقف شما یا محدودیت اندروید. بعد از راه‌اندازی مجدد، پایش را دوباره روشن کنید.',
          'Visible until stopped by you or Android. Restart monitoring after a reboot.'),!a.notifications&&!a.monitor);
    }
    if(receiving){
      access(bt('دسترسی به اعلان‌ها','Notification access'),a.listener,'notificationAccess',
        bt('اندروید امکان خواندن اعلان‌ها را می‌دهد. فقط رویدادهای بانکی مطابق با منابع تأییدشده ارسال می‌شوند.',
          'Android allows reading notifications. Only matching events from approved sources are sent.'));
      if(a.telephony)access(bt('دریافت پیامک جدید','Receive new SMS'),a.sms,a.sms?'appSettings':'smsAccess',
        bt('اختیاری برای دریافت مستقیم. متن پیامک و رمز ذخیره یا ارسال نمی‌شود. اگر دستگاه اجازه نداد، از اعلان پیامک استفاده کنید.',
          'Optional direct delivery. No raw texts or codes are stored or sent. Use SMS notifications if restricted.'));
    }
    access(bt('معافیت باتری','Battery exemption'),a.battery,'battery',
      bt('در تنظیمات باتری، DApp را روی «بدون محدودیت» بگذارید.','Choose Unrestricted for DApp in battery settings.'));
    replace(box,[node('h2',null,bt('فعالیت پس‌زمینه','Background activity')),...rows,hint,
      button(bt('تنظیمات برنامه در اندروید','Android app settings'),()=>native('appSettings').catch(showError),'text-btn')]);
  };
  box.redraw=draw;draw();return box;
}
window.refreshPermissions=async()=>{
  if(demo||!session.connected||!session.access||(session.review_only&&session.role!=='review'))return;
  const id=session.profile_id;
  try{
    const access=await native('permissions');
    if(session.profile_id!==id||!access)return;
    session.access=access;
    const panel=document.getElementById('access');
    if(panel)panel.redraw();
  }catch(e){announce.textContent=e.message;}
};

function sourcePicker(result,version){
  if(session.review_only)return node('section',{class:'stack picker'},
    node('h2',null,'بررسی رسید از پنل'),
    node('p',{class:'mini muted'},'پایش فقط تغییر فهرست رسیدهای پنل را اعلام می‌کند. این نسخه پیامک و اعلان برنامه‌های دیگر را نمی‌خواند.'),
    session.queued?message('تعداد رویدادهای بانکی قبلی در صف '+faDigits(session.queued)+' است. صف محفوظ است و در این نسخه ارسال نمی‌شود.'):null);
  if(demo)return button([icon('bank'),'منابع بانکی',icon('left')],()=>{demoBank=true;render(true);},'wide');
  const box=node('section',{class:'stack picker'},node('h2',null,'منابع بانکی'));
  const phones=(session.profiles||[]).filter(p=>p.host===session.host && p.project===session.project && p.role==='device');
  for(const p of phones)box.append(button([icon('bank'),'گوشی اعلان ',ltr('•••• '+faDigits(p.suffix)),icon('left')],
    ()=>selectProject(p.id),'wide'));
  const supported=session.project==='dbot' && result.editable && Array.isArray(result.receiver_banks);
  const cards=supported?result.items.filter(a=>a.receiver_available&&!phones.some(p=>p.suffix===a.suffix)):[];
  if(cards.length){
    const select=dropdown(cards.map(a=>[String(a.card_id),(a.bank_fa?bankName(a):'کارت')+' · '+faDigits(a.suffix)]),String(cards[0].card_id));
    const banks=dropdown([['','انتخاب بانک']].concat(result.receiver_banks.map(b=>[b.bank_id,b.fa])),'');
    const bankRow=field('بانک کارت',banks);
    const note=node('p',{class:'mini muted',role:'status'});
    const chosen=()=>cards.find(c=>String(c.card_id)===select.value);
    const open=button([icon('bank'),'منابع بانکی این گوشی'],async()=>{
      const card=chosen(),bank=card.bank_id||banks.value;
      if(!bank||open.disabled)return;
      open.disabled=true;select.disabled=banks.disabled=true;
      try{
        const result=await api('receiver',{card_id:card.card_id,suffix:card.suffix,bank_id:bank});
        if(version!==rendering)return;
        if(!result.local_id)throw new Error('ثبت روی این گوشی کامل نشد.');
        bankProfile=result.local_id;sourceEditor=false;render(true);
      }catch(e){
        note.className='error mini';note.textContent=e.message;
        select.disabled=banks.disabled=open.disabled=false;
      }
    },'primary');
    const sync=()=>{
      const card=chosen();
      bankRow.hidden=!!card.bank_id;
      banks.value=card.bank_id||'';
      open.disabled=!banks.value;
      note.className='mini muted';
      note.textContent='همین اتصال کافی است. یک کارت فقط می‌تواند یک گوشی دریافت‌کننده داشته باشد.';
    };
    select.onchange=sync;banks.onchange=()=>{open.disabled=!banks.value;};sync();
    box.append(field('کارت مقصد',select),bankRow,note,open);
  }else if(!phones.length){
    box.append(node('p',{class:'mini muted'},supported?'کارت فعال و سازگار در پنل پیدا نشد. کارت‌ها و اتصال‌های قبلی را در روش‌های پرداخت بررسی کنید.':
      session.project!=='dbot'?'اتصال منابع این پنل از تنظیمات همان پروژه مدیریت می‌شود.':
      result.editable?'برای دریافت اعلان با همین اتصال، پنل D BOT را به بیلد ۲۵ یا جدیدتر به‌روز کنید. لینک تازه لازم نیست.':
      'ثبت منابع بانکی روی همین گوشی مختص مالک پنل است.'));
  }
  return box;
}

async function settings(version) {
  const result = await api('accounts');
  if (version !== rendering) return;
  const forms = result.items.map(account => {
    if (!demo && session.project === 'dlicence') {
      return node('section',{class:'card stack'},node('h2',null,'حساب ',ltr('••'+account.suffix)),
        message(account.mode==='auto'?'حالت خودکار در پنل انتخاب شده است. سقف '+format(account.ceiling)+' تومان، بازه '+faDigits(account.match_seconds)+' ثانیه.':'برای مدیریت منبع و روش تأیید، تنظیمات رسید در پنل D Licence را باز کنید.'));
    }
    const definitions = [
      ['manual','دستی','بررسی همه رسیدها به‌صورت دستی'],
      ['suggest','پیشنهاد تطبیق','نتیجه برای بررسی نمایش داده می‌شود.'],
      ['auto','تأیید و تحویل خودکار','فعال‌سازی فقط در وب‌پنل با تأیید ریسک و کارت اختصاصی.']
    ];
    const modes = node('fieldset',null,node('legend',{class:'sr'},'روش تطبیق حساب'),
      definitions.map(([mode,label,help]) => {
        const radio = node('input',{type:'radio', name:'mode-'+account.card_id, value:mode});
        radio.checked = account.mode === mode; radio.disabled = !result.editable || mode==='auto';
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
    const canSave=()=>{save.disabled=!result.editable||(modes.querySelector('input:checked')?.value==='auto'&&!pause.checked);};
    modes.addEventListener('change',canSave);
    pause.addEventListener('change',canSave);
    canSave();
    const note = node('p',{role:'status',class:'muted mini'});
    const form = node('form',{class:'stack'},modes,
      node('div',{class:'card stack'},field('مهلت انتظار اعلان (دقیقه)',wait),field('بازهٔ تطبیق زمان (ثانیه)',range),
        field('سقف مبلغ (تومان)',ceiling),node('label',{class:'choice'},pause,'توقف فوری تطبیق خودکار')),
      save,note);
    form.addEventListener('submit', async e => {
      e.preventDefault(); save.disabled = true;
      const chosen=modes.querySelector('input:checked').value;
      const mode=chosen==='auto'&&pause.checked?'suggest':chosen;
      try {
        await api('settings',{id:account.card_id,settings:{mode, paused:pause.checked, wait_seconds:Math.round(Number(wait.value)*60),
          match_seconds:Number(range.value),ceiling:Number(ceiling.value)}});
        if(chosen==='auto') {await render(true);return;}
        note.textContent = 'تنظیمات ثبت شد.';
      } catch (error) { note.textContent = error.message; }
      finally { save.disabled = false; }
    });
    return node('details',{class:'card account'},node('summary',null,icon('bank'),'حساب ',ltr('•••• '+faDigits(account.suffix)),icon('down')),form);
  });
  replace(content,[framed([
    framed([sourcePicker(result,version),
      demo?node('p',{class:'mini muted'},'در پیش‌نمایش، اطلاعات فقط روی همین صفحه تغییر می‌کند.'):null],'card stack'),
    accessPanel(false),
    framed([icon('shield'),result.items.some(a=>a.mode==='auto'&&!a.paused)?'حالت خودکار برای بعضی کارت‌ها انتخاب شده است.':'تحویل خودکار غیرفعال است.'],'safe'),
    node('h2',null,'تنظیمات تطبیق'),forms.length?forms:framed('حساب قابل مشاهده‌ای تعریف نشده است.','card muted'),
    !demo?button([icon('plus'),session.review_only?'افزودن اتصال مدیر':'افزودن پنل یا دستگاه دیگر'],addProject,'text-btn'):null,
    session.preview?button('بازنشانی پیش‌نمایش',()=>location.reload()):button(demo?'خروج از نمایش نمونه':'قطع اتصال این دستگاه',()=>{
      if(demo){demo=false;bankEnglish=false;current='today';render(true);}else disconnect();
    },'warn'),credit()],'stack settings')]);
}
async function render(focus){
  const version=++rendering;
  const deviceView=bankScreen();
  document.documentElement.lang=bankEnglish?'en':'fa';
  document.documentElement.dir=bankEnglish?'ltr':'rtl';
  title.textContent=selected?'جزئیات رسید':deviceView?bt('منابع بانکی','Bank sources'):
    !demo&&(!session.connected||adding)?bt('اتصال به پنل','Connect'):headings[current];
  islands();projectBar();
  content.setAttribute('aria-busy','true');
  try{
    if(!demo&&(!session.connected||adding))login();
    else{
      replace(content,[node('p',{class:'muted mini',role:'status'},bt('در حال دریافت اطلاعات…','Loading…'))]);
      if(deviceView)await device(version);
      else if(selected)await showDetails(version);
      else if(current==='settings')await settings(version);
      else await list(version);
    }
  }catch(e){
    if(version===rendering)replace(content,[framed([failure(e),
      !demo&&session.connected?message(bt('اتصال ذخیره شده است. اینترنت، ساعت گوشی و وضعیت دسترسی را بررسی کنید.',
        'Connection saved. Check network, time and access.')):null,
      button(bt('تلاش دوباره','Retry'),()=>render()),
      selected||bankProfile?button(bt('بازگشت','Back'),back):null,
      !demo&&!bankProfile&&!selected&&e.status===401?button(bt('مدیریت اتصال منقضی','Manage expired connection'),toggleProjects):null,
      !demo&&!bankProfile&&!selected&&e.status===401?button(bt('حذف اتصال از گوشی','Remove connection'),disconnect,'warn'):null],'stack')]);
  }finally{
    if(version===rendering){
      content.setAttribute('aria-busy','false');
      if(focus){title.focus();window.scrollTo(0,0);}
    }
  }
}

async function restore(paired=false){
  if(!window.ReceiptNative && new URLSearchParams(location.search).has('demo')){demoStart();return;}
  if(window.ReceiptNative){
    try{
      session=await native('session');
      if(session.preview){demoStart();return;}
    }catch(e){
      replace(content,[framed([failure(e),button('بازیابی اتصال ذخیره‌شده',()=>restore(paired),'primary')],'stack')]);
      return;
    }
  }
  adding=false;bankProfile='';sourceEditor=false;connection=paired?'online':'checking';
  if(session.role!=='device')bankEnglish=false;
  if(paired)navigate('today');else render();
  if(session.connected&&session.project==='dbot'&&session.access&&(!session.review_only||session.role==='review')){
    native('heartbeat').catch(()=>{ /* The current view reports API failures. */ });
    if(session.queued&&!session.review_only)native('retry').catch(()=>{});
  }
}
void restore();

let nextWatch = 0, watching = false, changeProfile = '', changeCursor = '';
async function watchReceipts() {
  if (bankProfile || Date.now()<nextWatch || watching || document.hidden || !session.connected || demo || adding ||
      session.project !== 'dbot' || session.role !== 'review') return;
  watching = true;
  const profile = session.profile_id;
  if (profile !== changeProfile) { changeCursor = ''; changeProfile = profile; }
  let pause = 500;
  try {
    const result = await native('changes',{cursor:changeCursor});
    if (profile !== session.profile_id || demo || adding) return;
    indicate('online');
    if (result.cursor !== changeCursor) {
      changeCursor = result.cursor;
      if (!bankProfile && !selected && current !== 'settings' && !document.hidden &&
          !content.contains(document.activeElement) && content.getAttribute('aria-busy') !== 'true') {
        await list(rendering);
      } else announce.textContent = 'فهرست رسیدها تغییر کرد.';
    }
  } catch (error) {
    pause = 30000;
    if (profile === session.profile_id && !demo){indicate('offline');announce.textContent = error.message;}
  } finally { watching = false; nextWatch=Date.now()+pause; setTimeout(watchReceipts,pause+20); }
}
setInterval(watchReceipts,5000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){
  changeCursor='';watchReceipts();window.refreshPermissions();
  if(!demo && !adding && bankScreen())render();
}});
setInterval(async ()=>{
  if (document.hidden || !session.connected || demo || session.project !== 'dbot' || (session.review_only&&session.role!=='review')) return;
  const profile=session.profile_id;
  try { await native('heartbeat'); if(profile===session.profile_id)indicate('online'); }
  catch(error) { if(profile===session.profile_id && !demo){indicate('offline');announce.textContent=error.message;} }
},300000);
