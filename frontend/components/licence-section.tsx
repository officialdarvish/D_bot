'use client';

import {Status} from './status';
import {confirmAction} from '@/components/admin-dialog';
import {useEffect, useRef, useState, type FormEvent} from 'react';
import {Copy, LayoutGrid, Layers, Smartphone, Receipt, Users, Bot, ExternalLink, Link2, RefreshCw, RotateCcw, ShieldCheck, SlidersHorizontal} from 'lucide-react';
import {ReviewerField, reviewerId, reviewerLink} from './receipt-link';
import {fetchJson, submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';
import {publicWebPath} from '@/lib/web-path';

import './licence-section.css';

const path = '/admin/api/v2/licence';
type Licence = {state:string; days_left?:number; id?:string; expires?:number;verification?:{domain:string;ip:string;bot:string;checked_at:number}};
type Config = {reviewer_names?:Record<string,string>;owner_reviewers?:number[];reviewers:number[]; paired_reviewers?:number[]; default_reviewer?:number|null;ok:boolean; license:Licence; live_enabled:boolean; panel_ready:boolean; panel_issue?:'host'|'domain'|'https'|null; issuer_issue?:'missing'|'invalid'|null; activation_configured:boolean; purchase_url:string};
const labels:Record<string,[string,string]> = {
  active:['فعال','Active'], unused:['فعال‌نشده','Not activated'], expired:['منقضی','Expired'],
  suspended:['معلق','Suspended'], revoked:['باطل‌شده','Revoked'],
  binding_mismatch:['عدم تطابق مشخصات نصب','Installation binding mismatch'],
  signature_invalid:['امضا نامعتبر است. کلید نصب و ساعت سرور را بررسی کنید.','Invalid signature. Check the installation key and server clock.'],
  signature_replayed:['درخواست تکراری رد شد','Repeated request rejected'],
  invalid_panel_url:['دامنه اصلی HTTPS پنل نامعتبر است','Invalid HTTPS panel domain'],
  telegram_unavailable:['تلگرام در دسترس نیست','Telegram unavailable'],
  rate_limited:['تعداد درخواست‌ها زیاد است','Rate limited'],
  unconfigured:['سرویس تنظیم نشده است','Licence not configured'],
  unavailable:['اعتبارسنجی ممکن نیست','Verification unavailable'],
  disabled:['غیرفعال در تنظیمات سرور','Disabled on server'],
  test:['فقط حالت آزمایشی؛ بدون لایسنس واقعی','Simulation only; no live licence'],
};

export function LicenceSection({reloadKey,setAuthRequired,emblem}:{emblem?:React.ReactNode;reloadKey:number;setAuthRequired:(required:boolean)=>void}) {
  const fa=useUiLanguage().language==='fa';
  const t=(en:string, persian:string)=>fa?persian:en;
  const [tab,setTab]=useState(0);
  const [config,setConfig]=useState<Config>();
  const [reviewer,setReviewer]=useState('');
  const [issued,setIssued]=useState<{actor:string;link:string;until:number}>();
  const [now,setNow]=useState(Date.now);
  const link=issued?.actor===reviewer && issued.until>now ? issued.link : '';
  function clearLink(){setIssued(undefined);}
  async function issueLink(){
    let until=0;
    const value=await reviewerLink(reviewer,fa,time=>{until=time});
    setTab(2);setNow(Date.now());setIssued({actor:reviewer,link:value,until});
  }
  useEffect(()=>{
    if(!issued)return;
    const tick=()=>{
      setNow(Date.now());
      if(Date.now()>=issued.until){
        clearLink();setNotice(fa?'مهلت لینک پایان یافت. در صورت نیاز لینک تازه بسازید.':'Link expired. Create a new link if needed.');
      }
    };
    const timer=window.setInterval(tick,1000);
    document.addEventListener('visibilitychange',tick);
    return ()=>{window.clearInterval(timer);document.removeEventListener('visibilitychange',tick)};
  },[issued,fa]);

  async function device(reset:boolean) {
    if(inFlight.current||!reviewer||!panelReady||(!reset&&(!active||paired)))return;
    if(reset&&!await confirmAction((config?.reviewer_names?.[reviewer]||'')+' #'+reviewer+' • '+t('Revoke this reviewer’s phone, linked bank sources and unused links?', 'دسترسی گوشی، منابع بانکی متصل به آن و لینک‌های مصرف‌نشدهٔ این مدیر لغو شود؟')))return;
    inFlight.current=true;setBusy(true);setError('');clearLink();setNotice('');
    try {
      if(reset){
        await submitForm(path+'/reset-device',{reviewer_id:reviewer});
        await loadStatus();
        setNotice(t('Device reset. Generate a fresh link.','دسترسی قبلی لغو شد. لینک تازه بسازید.'));
      }else await issueLink();
    }catch(err){
      fail(err);
      // The central licence may have changed since activation.
      if((err as Error).message!=='AUTH_REQUIRED')await loadStatus();
    }
    finally{inFlight.current=false;setBusy(false);}
  }
  const [code,setCode]=useState('');
  const [busy,setBusy]=useState(true);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const inFlight=useRef(false);
  function fail(err:unknown) {
    const message=(err as Error).message;
    if(message==='AUTH_REQUIRED') setAuthRequired(true);
    else setError(message);
  }
  useEffect(()=>{
    const controller=new AbortController();
    setBusy(true);setError('');clearLink();setReviewer('');setCode('');setNotice('');setConfig(undefined);
    fetchJson<Config>(path,controller.signal).then(result=>{
      if(!controller.signal.aborted){setConfig(result);setReviewer(reviewerId(result.reviewers,'',result.default_reviewer));}
    }).catch(err=>{if(!controller.signal.aborted){setConfig(undefined);fail(err);}}).finally(()=>{if(!controller.signal.aborted)setBusy(false);});
    return ()=>controller.abort();
  },[reloadKey]);
  async function loadStatus() {
    try {
      const result=await fetchJson<Config>(path);
      setConfig(result);
      setReviewer(reviewerId(result.reviewers,reviewer,result.default_reviewer));
      if(result.license.state==='active')setCode('');
    }catch(err){setConfig(undefined);fail(err);}
  }
  async function refresh() {
    if(inFlight.current||busy)return;
    inFlight.current=true;setBusy(true);setError('');setNotice('');clearLink();
    try{await loadStatus();}
    finally{inFlight.current=false;setBusy(false);}
  }
  async function activate(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(inFlight.current||busy||!canActivate||!code.trim())return;
    inFlight.current=true;setBusy(true);setError('');setNotice('');
    const submitted=code.trim();setCode('');clearLink();
    try{
      const result=await submitForm(path+'/activate',{code:submitted}) as {license:Licence};
      setConfig(current=>current&&({...current,license:result.license}));
      if(result.license.state==='active'){
        setNotice(t('Licence verified.','لایسنس تأیید شد.'));
        if(reviewer){
          if(config?.paired_reviewers!==undefined){
            const latest=await fetchJson<Config>(path);
            setConfig(latest);
            if(latest.license.state!=='active'||latest.paired_reviewers?.includes(Number(reviewer)))return;
          }
          try { await issueLink(); }
          catch(err){
            fail(err);
            if((err as Error).message!=='AUTH_REQUIRED')await loadStatus();
          }
        }
      }
    }catch(err){
      fail(err);
      if((err as Error).message!=='AUTH_REQUIRED')await loadStatus();
    }finally{inFlight.current=false;setBusy(false);}
  }
  useEffect(()=>{
    if(!issued||!config?.paired_reviewers)return;
    const controller=new AbortController();
    const refreshPair=()=>{
      if(document.hidden||inFlight.current)return;
      void fetchJson<Config>(path,controller.signal).then(result=>{
        if(controller.signal.aborted)return;
        setConfig(result);
        if(result.license.state!=='active'||result.paired_reviewers?.includes(Number(issued.actor)))setIssued(undefined);
      }).catch(()=>{});
    };
    document.addEventListener('visibilitychange',refreshPair);
    return ()=>{controller.abort();document.removeEventListener('visibilitychange',refreshPair);};
  },[issued,config?.paired_reviewers]);
  async function copyLink() {
    if(!issued||issued.until<=Date.now()){clearLink();return;}
    try {
      await navigator.clipboard.writeText(link);
      setError('');setNotice(t('Link copied.','لینک کپی شد.'));
    } catch {setError(t('Copy the link manually.','لینک را از کادر کپی کنید.'));}
  }
  const state=config?.license.state;
  const status=state?(labels[state]||labels.unavailable)[fa?0:1]:busy?t('Checking…','در حال بررسی…'):t('Unavailable','در دسترس نیست');
  const active=state==='active'&&config?.live_enabled;
  const paired=Boolean(reviewer&&config?.paired_reviewers?.includes(Number(reviewer)));
  const secure=Boolean(config&&window.location.protocol==='https:');
  const panelReady=secure&&config?.live_enabled&&config.panel_ready;
  const panelHint=!secure||config?.panel_issue==='host'
    ?t('Open the licensed HTTPS domain on port 443.','پنل را با دامنهٔ اصلی HTTPS روی پورت ۴۴۳ باز کنید.')
    :config?.panel_issue==='domain'
      ?t('Check the panel domain and HTTPS port in the server configuration.','دامنهٔ پنل و پورت HTTPS را در تنظیمات سرور بررسی کنید.')
      :t('The API cannot confirm HTTPS through the proxy.','API نتوانست اتصال HTTPS را از طریق پراکسی تأیید کند.');
  const issuerMissing=!active&&(!config?.activation_configured||state==='unconfigured');
  const canActivate=panelReady&&config.activation_configured&&state&&
    ['unused','expired','revoked','suspended','binding_mismatch'].includes(state);
  const check=<button type="button" className="btn" disabled={busy} onClick={()=>void refresh()}>
    <RefreshCw size={16}/> {t('Check status','بررسی وضعیت')}
  </button>;
  const buy=<a className="btn" href="https://t.me/officialdarvish_bot" target="_blank" rel="noopener noreferrer">
    <ExternalLink size={16}/> {active||state==='expired'?t('Renew licence','تمدید لایسنس'):t('Buy licence','خرید لایسنس')}
  </a>;
  const proof=config?.license.verification;
  const missing=t('Unavailable','در دسترس نیست');
  const verified=t('Verified','تأیید شده');
  const uncertain=['unavailable','rate_limited','telegram_unavailable','unconfigured'].includes(state||'');
  const features=[
    {icon:Receipt,name:t('Receipt Management','مدیریت رسید'),value:!config?missing:!config.live_enabled?labels.disabled[fa?0:1]:active&&panelReady?t('Enabled','فعال'):active||uncertain?missing:t('Locked','قفل')},
    {icon:Users,name:t('Reseller System','سیستم نمایندگی ویژه'),value:missing},
    {icon:Bot,name:t('Dedicated Reseller Bot','ربات اختصاصی نماینده'),value:t('Coming soon','به‌زودی')}
  ];
  function details(title:string,rows:[string,string|undefined][]){
    return <section className="card"><h3>{title}</h3>{rows.map(([label,value])=>
      <div className="detail" key={label}><span>{label}</span><bdi>{value||missing}</bdi></div>)}</section>;
  }
  return <div dir={fa?'rtl':'ltr'} className="centre" data-no-i18n="true">
    <header><small>{t('SYSTEM / LICENCE','سیستم / لایسنس')}</small>
      <h2><ShieldCheck/> {t('Licence Center','مرکز لایسنس')}</h2>
      <p>{t('Manage your D Bot licence','مدیریت لایسنس D Bot')}</p></header>
    <section className="card licence-panel" aria-busy={busy}>
      <div className="licence-heading">
        <h2>D Licence</h2>
        <Status live text={status} tone={active?'green':state&&state!=='unused'?'red':'yellow'}/>
      </div>
      {!active ? <><p>{t("Activate your licence to unlock premium features.","برای دسترسی به امکانات ویژه، لایسنس را فعال کنید.")}</p><form className="licence-row" onSubmit={activate}>
        <label className="form-field">{t('Licence key','کد لایسنس')}
          <input type="password" dir="ltr" autoComplete="off" spellCheck={false} maxLength={60}
            disabled={busy||!secure} value={code} onChange={event=>setCode(event.target.value)}
            placeholder={t('Enter your purchased key (DBR1-…)','کد خریداری‌شده را وارد کنید (DBR1-…)')} required/>
        </label>
        <button type="submit" className="btn primary" disabled={busy||!canActivate||!code.trim()}>
          <ShieldCheck size={16}/> {t('Activate licence','فعال‌سازی لایسنس')}
        </button>
        {buy}
      </form>{check}</> : <>
        <div>{t('Remaining validity','اعتبار باقی‌مانده')}
          <strong className="days">{config.license.days_left??'—'} {t('days remaining','روز باقی‌مانده')}</strong>
        </div>
        <div className="pair">
          <div>{t('Licence ID','شناسه لایسنس')}<bdi>{config.license.id||missing}</bdi></div>
          <div>{t('Expiry date','تاریخ انقضا')}<bdi>{config.license.expires?new Date(config.license.expires*1000).toLocaleDateString(fa?'fa-IR':'en-GB'):missing}</bdi></div>
        </div>
        <div className="palette-actions">{buy}{check}</div>
      </>}
      {config?.live_enabled&&(!panelReady||issuerMissing)&&<div role="alert" className="licence-warning">
        {!panelReady&&<p>{panelHint}</p>}
        {issuerMissing&&<p>{t('The configured issuer could not be verified.','تنظیمات صادرکننده قابل تأیید نیست.')}</p>}
      </div>}
      {error&&<p className="settings-error" role="alert">{error}</p>}
      {notice&&<p className="licence-notice" role="status">{notice}</p>}
    </section>
    <div className="centre-tabs">{[LayoutGrid,Layers,Smartphone].map((Icon,i)=>
      <button key={i} aria-pressed={tab===i} onClick={()=>setTab(i)}><Icon size={17}/>{[t('Overview','نمای کلی'),t('Features','امکانات'),'DApp'][i]}</button>)}</div>
    {tab===0&&<div className="pair">
      {details(t('Installation details','مشخصات نصب'),[
        [t('Panel domain','دامنه پنل'),proof?.domain],
        [t('Server IP','آی‌پی سرور'),proof?.ip],
        [t('Telegram bot','ربات تلگرام'),proof?.bot?'@'+proof.bot.replace(/^@/,''):undefined],
        [t('Installation binding','اتصال نصب'),proof?verified:state==='binding_mismatch'?status:undefined]
      ])}
      {details(t('Licence service','سرویس لایسنس'),[
        [t('Central verification','اعتبارسنجی مرکزی'),proof?verified:state==='unused'?t('Not checked','بررسی نشده'):missing],
        [t('Last successful verification','آخرین تأیید موفق'),proof?new Date(proof.checked_at*1000).toLocaleString(fa?'fa-IR':'en-GB'):undefined],
        [t('Licence status','وضعیت لایسنس'),status]
      ])}
    </div>}
    {tab===1&&<section className="card"><h3>{t('Premium features','امکانات ویژه')}</h3>
      {features.map(({name,value,icon:Icon})=><div className="detail" key={name}><Icon size={19}/><div>{name}<small>{t('Licence protected','نیازمند لایسنس')}</small></div><bdi>{value}</bdi></div>)}
    </section>}
    <section hidden={tab!==2} className="card licence-panel">
      <h3>{t('Receipt management app','اپ مدیریت رسید')}</h3>
      {config?.live_enabled&&<div className="licence-row device-grid">
        <ReviewerField names={config.reviewer_names} owners={config.owner_reviewers} ids={config.reviewers} value={reviewer} busy={busy||!panelReady||state==='unused'} fa={fa}
          onChange={id=>{setReviewer(id);clearLink();setNotice('');setError('');}}/>
        <div className="detail"><Smartphone size={18}/>{t('Device status','وضعیت دستگاه')}<bdi>{!active||!reviewer||!config.paired_reviewers?missing:paired?t('Paired','متصل'):t('Not paired','متصل نیست')}</bdi></div>
        <button type="button" className="btn primary" disabled={!active||!panelReady||busy||!reviewer||paired} onClick={()=>void device(false)}>
          <Link2 size={16}/> {paired?t('Already paired','گوشی ثبت شده'):t('Create APK link','ساخت لینک APK')}
        </button>
        <button type="button" className="btn" disabled={busy||!panelReady||!reviewer||state==='unused'} onClick={()=>void device(true)}>
          <RotateCcw size={16}/> {t('Reset device','ریست دستگاه')}
        </button>
      </div>}
      {active&&!paired&&link&&<div className="licence-row licence-result">
        <label className="form-field">{t('Private APK link · single use · 10 minutes','لینک خصوصی اپ · یک‌بارمصرف · ۱۰ دقیقه')}
          <span dir="ltr">{Math.max(0,Math.ceil(((issued?.until||0)-now)/1000))} s</span>
          <input dir="ltr" readOnly autoComplete="off" value={link} onFocus={e=>e.target.select()}/>
        </label>
        <button type="button" className="btn" onClick={()=>void copyLink()}><Copy size={16}/> {t('Copy link','کپی لینک')}</button>
      </div>}
      <div className="licence-row licence-footer">
        <p className="muted">{active
          ?paired?t('DApp remembers this phone. Reset only to replace it.','گوشی قبلاً ثبت شده و لینک دوباره لازم نیست. فقط برای تعویض گوشی یا از دست رفتن اتصال، ریست کنید.')
            :t('Enter the link once. Owners can configure bank sources on the same phone in DApp settings.','لینک را یک بار وارد کنید. مالک می‌تواند منابع بانکی را در تنظیمات DApp روی همین گوشی فعال کند.')
          :t('Enter the purchase key. The panel verifies it and creates a private APK link.','کد خرید را وارد کنید. پنل پس از تأیید، لینک خصوصی اپ را می‌سازد.')}</p>

        {active&&<a className="btn" href={publicWebPath('/admin/payments')}><SlidersHorizontal size={16}/> {t('App settings','تنظیمات اپ')}</a>}
      </div>
    </section>
    <footer>D BOT © {t("Management Panel","پنل مدیریت")}</footer>
  </div>;
}
