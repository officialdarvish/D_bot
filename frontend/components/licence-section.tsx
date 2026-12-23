'use client';

import {useEffect, useRef, useState, type FormEvent} from 'react';
import {Copy, KeyRound, ExternalLink, Link2, RefreshCw, RotateCcw, ShieldCheck, SlidersHorizontal} from 'lucide-react';
import {ReviewerField, reviewerId, reviewerLink} from './receipt-link';
import {fetchJson, submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';
import {publicWebPath} from '@/lib/web-path';

import './licence-section.css';

const path = '/admin/api/v2/licence';
type Licence = {state:string; days_left?:number; id?:string; expires?:number};
type Config = {reviewers:number[];ok:boolean; license:Licence; live_enabled:boolean; panel_ready:boolean; panel_issue?:'host'|'domain'|'https'|null; issuer_issue?:'missing'|'invalid'|null; activation_configured:boolean; purchase_url:string};
const labels:Record<string,[string,string]> = {
  active:['فعال','Active'], unused:['فعال‌نشده','Not activated'], expired:['منقضی','Expired'],
  suspended:['معلق','Suspended'], revoked:['باطل‌شده','Revoked'],
  binding_mismatch:['عدم تطابق مشخصات نصب','Installation binding mismatch'],
  signature_invalid:['کلید نصب یا ساعت سرور نامعتبر است','Invalid installation key or server clock'],
  signature_replayed:['درخواست تکراری رد شد','Repeated request rejected'],
  invalid_panel_url:['دامنه اصلی HTTPS پنل نامعتبر است','Invalid HTTPS panel domain'],
  telegram_unavailable:['تلگرام در دسترس نیست','Telegram unavailable'],
  rate_limited:['تعداد درخواست‌ها زیاد است','Rate limited'],
  unconfigured:['سرویس تنظیم نشده است','Licence not configured'],
  unavailable:['اعتبارسنجی ممکن نیست','Verification unavailable'],
  disabled:['غیرفعال در تنظیمات سرور','Disabled on server'],
  test:['فقط حالت آزمایشی؛ بدون لایسنس واقعی','Simulation only; no live licence'],
};

export function LicenceSection({reloadKey,setAuthRequired}:{reloadKey:number;setAuthRequired:(required:boolean)=>void}) {
  const fa=useUiLanguage().language==='fa';
  const t=(en:string, persian:string)=>fa?persian:en;
  const [config,setConfig]=useState<Config>();
  const [reviewer,setReviewer]=useState('');
  const [issued,setIssued]=useState<{actor:string;link:string}>();
  const link=issued?.actor===reviewer ? issued.link : '';
  function clearLink(){setIssued(undefined);}
  useEffect(()=>{
    if(!issued)return;
    const timer=setTimeout(()=>setIssued(undefined),600000);
    return ()=>clearTimeout(timer);
  },[issued]);

  async function device(reset:boolean) {
    if(inFlight.current||!reviewer||!panelReady||(!reset&&!active))return;
    if(reset&&!window.confirm(t('Revoke this reviewer’s device and unused links?', 'دسترسی گوشی و لینک‌های مصرف‌نشدهٔ این مدیر لغو شود؟')))return;
    inFlight.current=true;setBusy(true);setError('');clearLink();setNotice('');
    try {
      if(reset){
        await submitForm(path+'/reset-device',{reviewer_id:reviewer});
        setNotice(t('Device reset. Generate a fresh link.','دسترسی قبلی لغو شد. لینک تازه بسازید.'));
      }else setIssued({actor:reviewer,link:await reviewerLink(reviewer,fa)});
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
      if(!controller.signal.aborted){setConfig(result);setReviewer(reviewerId(result.reviewers));}
    }).catch(err=>{if(!controller.signal.aborted){setConfig(undefined);fail(err);}}).finally(()=>{if(!controller.signal.aborted)setBusy(false);});
    return ()=>controller.abort();
  },[reloadKey]);
  async function loadStatus() {
    try {
      const result=await fetchJson<Config>(path);
      setConfig(result);
      setReviewer(reviewerId(result.reviewers,reviewer));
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
        setNotice(t('Licence verified. Create the private APK link below.','لایسنس تأیید شد. حالا لینک خصوصی اپ را بسازید.'));
      }
    }catch(err){
      fail(err);
      if((err as Error).message!=='AUTH_REQUIRED')await loadStatus();
    }finally{inFlight.current=false;setBusy(false);}
  }
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(link);
      setError('');setNotice(t('Link copied.','لینک کپی شد.'));
    } catch {setError(t('Copy the link manually.','لینک را از کادر کپی کنید.'));}
  }
  const state=config?.license.state;
  const status=state?(labels[state]||labels.unavailable)[fa?0:1]:busy?t('Checking…','در حال بررسی…'):t('Unavailable','در دسترس نیست');
  const active=state==='active'&&config?.live_enabled;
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
    <ExternalLink size={16}/> {t('Buy licence','خرید لایسنس')}
  </a>;
  return <div dir={fa?'rtl':'ltr'} className="section-grid settings-grid" data-no-i18n="true">
    <section className="card settings-wide licence-panel" aria-busy={busy}>
      <div className="licence-heading">
        <h2><KeyRound size={20}/> {t('Receipt management app','اپ مدیریت رسید')}</h2>
        <span className={`badge ${active?'green':state&&state!=='unused'?'red':''}`} role="status">{status}</span>
      </div>
      {!active ? <form className="licence-row" onSubmit={activate}>
        <label className="form-field">{t('Licence key','کد لایسنس')}
          <input type="password" dir="ltr" autoComplete="off" spellCheck={false} maxLength={60}
            disabled={busy||!secure} value={code} onChange={event=>setCode(event.target.value)}
            placeholder={t('Enter your purchased key (DBR1-…)','کد خریداری‌شده را وارد کنید (DBR1-…)')} required/>
        </label>
        <button type="submit" className="btn primary" disabled={busy||!canActivate||!code.trim()}>
          <ShieldCheck size={16}/> {t('Activate licence','فعال‌سازی لایسنس')}
        </button>
        {buy}
      </form> : <div className="licence-row">
        <div className="licence-summary">
          <span>{t('Licence ID','شناسه لایسنس')} <bdi>{config.license.id||'—'}</bdi></span>
          {config.license.days_left!=null&&<span className="muted">{t('Remaining days','روز باقی‌مانده')} <bdi>{config.license.days_left}</bdi></span>}
        </div>
        {check}{buy}
      </div>}
      {config?.live_enabled&&(!panelReady||issuerMissing)&&<div role="alert" className="licence-warning">
        {!panelReady&&<p>{panelHint}</p>}
        {issuerMissing&&<p>{config.issuer_issue==='missing'
          ?t('The D Licence server address is missing.','نشانی سرور D Licence تنظیم نشده است.')
          :t('Check the issuer address and public key.','نشانی و کلید عمومی صادرکننده را بررسی کنید.')}</p>}
        {(config.panel_issue==='https'||config.issuer_issue==='missing')&&<p>
          {t('For standard host Nginx, run the command below on the VPS. Then check status again.','در نصب استاندارد Nginx، فرمان زیر را روی سرور اجرا کنید و دوباره وضعیت را بررسی کنید.')}
          <br/><code dir="ltr">sudo dbot licence-setup</code>
        </p>}
      </div>}
      {error&&<p className="settings-error" role="alert">{error}</p>}
      {notice&&<p className="licence-notice" role="status">{notice}</p>}
      {config?.live_enabled&&<div className="licence-row">
        <ReviewerField ids={config.reviewers} value={reviewer} busy={busy||!panelReady} fa={fa}
          onChange={id=>{setReviewer(id);clearLink();setNotice('');setError('');}}/>
        <button type="button" className="btn primary" disabled={!active||!panelReady||busy||!reviewer} onClick={()=>void device(false)}>
          <Link2 size={16}/> {t('Create APK link','ساخت لینک APK')}
        </button>
        <button type="button" className="btn" disabled={busy||!panelReady||!reviewer} onClick={()=>void device(true)}>
          <RotateCcw size={16}/> {t('Reset device','ریست دستگاه')}
        </button>
      </div>}
      {active&&link&&<div className="licence-row licence-result">
        <label className="form-field">{t('Private APK link · single use · 10 minutes','لینک خصوصی اپ · یک‌بارمصرف · ۱۰ دقیقه')}
          <input dir="ltr" readOnly autoComplete="off" value={link} onFocus={e=>e.target.select()}/>
        </label>
        <button type="button" className="btn" onClick={()=>void copyLink()}><Copy size={16}/> {t('Copy link','کپی لینک')}</button>
      </div>}
      <div className="licence-row licence-footer">
        <p className="muted">{active
          ?t('Paste the private link in the app under Settings → Licence link.','لینک خصوصی را در «تنظیمات ← لینک لایسنس» اپ وارد کنید.')
          :t('Activate the licence here first. Only the private link goes in the app.','ابتدا کد را همین‌جا فعال کنید. در اپ فقط لینک خصوصی را وارد کنید.')}</p>
        {active?<a className="btn" href={publicWebPath('/admin/payments')}><SlidersHorizontal size={16}/> {t('App settings','تنظیمات اپ')}</a>:check}
      </div>
    </section>
  </div>;
}
