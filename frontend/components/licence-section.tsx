'use client';

import {useEffect, useRef, useState, type FormEvent} from 'react';
import {KeyRound, ExternalLink, RefreshCw, ShieldCheck} from 'lucide-react';
import {ReviewerField, reviewerId, reviewerLink} from './receipt-link';
import {fetchJson, submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';
import {publicWebPath} from '@/lib/web-path';

const path = '/admin/api/v2/licence';
type Licence = {state:string; days_left?:number; id?:string; expires?:number};
type Config = {reviewers:number[];ok:boolean; license:Licence; live_enabled:boolean; activation_configured:boolean; purchase_url:string};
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
  async function issue(actor:string) {
    setIssued({actor,link:await reviewerLink(actor,fa)});
  }
  async function device(reset:boolean) {
    if(!reviewer||inFlight.current)return;
    if(reset&&!window.confirm(t('Revoke this reviewer’s device and unused links?', 'دسترسی گوشی و لینک‌های مصرف‌نشدهٔ این مدیر لغو شود؟')))return;
    inFlight.current=true;setBusy(true);setError('');clearLink();setNotice('');
    try {
      if(reset){
        await submitForm(path+'/reset-device',{reviewer_id:reviewer});
        setNotice(t('Device reset. Generate a fresh link.','دسترسی قبلی لغو شد. لینک تازه بسازید.'));
      }else await issue(reviewer);
    }catch(err){fail(err);}
    finally{inFlight.current=false;setBusy(false);}
  }
  const [code,setCode]=useState('');
  const [busy,setBusy]=useState(false);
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
    setError('');clearLink();setReviewer('');setCode('');setNotice('');setConfig(undefined);
    fetchJson<Config>(path,controller.signal).then(result=>{
      if(!controller.signal.aborted){setConfig(result);setReviewer(reviewerId(result.reviewers));}
    }).catch(err=>{if(!controller.signal.aborted){setConfig(undefined);fail(err);}});
    return ()=>controller.abort();
  },[reloadKey]);
  async function refresh() {
    if(inFlight.current)return;
    inFlight.current=true;setBusy(true);setError('');setNotice('');clearLink();
    try{
      const result=await fetchJson<Config>(path);
      setConfig(result);setReviewer(reviewerId(result.reviewers,reviewer));
    }
    catch(err){setConfig(undefined);fail(err);}
    finally{inFlight.current=false;setBusy(false);}
  }
  async function activate(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(inFlight.current||!code.trim())return;
    inFlight.current=true;setBusy(true);setError('');setNotice('');
    const actor=reviewerId(config?.reviewers,reviewer);
    const submitted=code.trim();setCode('');clearLink();
    try{
      const result=await submitForm(path+'/activate',{code:submitted}) as {license:Licence};
      setConfig(current=>current&&({...current,license:result.license}));
      if(result.license?.state==='active'){
        setNotice(t('Licence activated.','لایسنس فعال شد.'));
        if(actor){
          try{await issue(actor);}
          catch(err){
            setNotice(t('Activation succeeded. Retry link creation without entering the key again.',
              'لایسنس فعال شد. برای ساخت لینک دوباره تلاش کنید. نیازی به ورود مجدد کد نیست.'));
            fail(err);
          }
        }
      }
    }catch(err){
      // A lost response or issuer outage must not be shown as success.
      setConfig(current=>current&&({...current,license:{state:'unavailable'}}));
      fail(err);
    }finally{inFlight.current=false;setBusy(false);}
  }
  const state=config?.license.state;
  const status=state?(labels[state]||labels.unavailable)[fa?0:1]:t('Checking…','در حال بررسی…');
  const active=state==='active';
  const canActivate=Boolean(config?.live_enabled&&config.activation_configured&&state&&['unused','expired','revoked','suspended','binding_mismatch'].includes(state));
  const reviewerField=config?.live_enabled && <ReviewerField ids={config.reviewers} value={reviewer} busy={busy} fa={fa}
    onChange={id=>{setReviewer(id);clearLink();setNotice('');setError('');}}/>;
  return <div dir={fa?'rtl':'ltr'} className="section-grid settings-grid" data-no-i18n="true">
    <section className="card">
      <div className="panel-head"><h2><KeyRound size={20}/> {t('Receipt management app','اپ مدیریت رسید')}</h2><span className={`badge ${active?'green':state?'red':''}`} role="status">{status}</span></div>
      <p className="muted">{t('Enter the key only in D BOT web. After activation, paste the private link in the app.','کد لایسنس را فقط در وب D BOT وارد کنید. پس از فعال‌سازی، لینک خصوصی مدیر انتخابی را در اپ وارد کنید.')}</p>
      {error&&<p className="settings-error" role="alert">{error}</p>}
      {notice&&<p role="status">{notice}</p>}
      {config&&<div className="kvs">
        {config.license.id&&<div className="kv"><span>{t('Licence ID','شناسه لایسنس')}</span><strong dir="ltr">{config.license.id}</strong></div>}
        {config.license.days_left!=null&&<div className="kv"><span>{t('Remaining days','روز باقی‌مانده')}</span><strong><bdi>{config.license.days_left}</bdi></strong></div>}
      </div>}
      {config&&!active&&(!config.live_enabled||!config.activation_configured)&&<p className="muted">{t('Licence activation is not configured. Contact support.','فعال‌سازی لایسنس تنظیم نشده است. با پشتیبانی تماس بگیرید.')}</p>}
      {state==='unavailable'&&<p className="muted">{t('Licence verification is unavailable. Try again later.','اعتبارسنجی لایسنس ممکن نیست. بعداً دوباره تلاش کنید.')}</p>}
      {canActivate&&<form className="form-grid" onSubmit={activate}>
        <label className="form-field">{t('Licence key','کد لایسنس')}
          <input type="password" dir="ltr" autoComplete="off" maxLength={60} disabled={busy} value={code} onChange={event=>setCode(event.target.value)} placeholder="DBR1-…" required/>
        </label>
        <p className="muted">{t('Open the licensed HTTPS panel and enable bot-to-bot communication in BotFather. The code will not be stored in this browser.','پنل HTTPS اصلی را باز کنید و ارتباط ربات‌به‌ربات را در BotFather فعال کنید. کد در مرورگر ذخیره نمی‌شود.')}</p>
        {reviewerField}
        <button type="submit" className="btn primary" disabled={busy||!code.trim()}><ShieldCheck size={16}/> {t('Activate licence','فعال‌سازی لایسنس')}</button>
      </form>}
      {config?.live_enabled&&<div className="form-grid">
        {!canActivate&&reviewerField}
        <div className="card-actions">
          <button className="btn primary" disabled={!active||busy||!reviewer} onClick={()=>void device(false)}>{t('Create APK link','ساخت لینک لایسنس APK')}</button>
          <button className="btn" disabled={busy||!reviewer} onClick={()=>void device(true)}>{t('Reset device','ریست دستگاه')}</button>
        </div>
        {active&&link&&<label className="form-field">{t('Paste this single-use link in Settings → Licence link within 10 minutes.','این لینک خصوصی و یک‌بارمصرف را تا ۱۰ دقیقه در «تنظیمات ← لینک لایسنس» اپ وارد کنید.')}
          <input dir="ltr" readOnly autoComplete="off" value={link} onFocus={e=>e.target.select()}/>
          <button type="button" className="btn" onClick={()=>navigator.clipboard.writeText(link).then(()=>setNotice(t('Copied','کپی شد'))).catch(()=>setError(t('Copy manually','لینک را دستی کپی کنید')))}>{t('Copy link','کپی لینک')}</button>
        </label>}
      </div>}
      <div className="card-actions">
        <button type="button" className="btn" disabled={busy} onClick={()=>void refresh()}><RefreshCw size={16}/> {t('Check status','بررسی وضعیت')}</button>
        <a className="btn primary" href="https://t.me/officialdarvish_bot" target="_blank" rel="noopener noreferrer"><ExternalLink size={16}/> {t('Buy licence','خرید لایسنس')} <bdi>@officialdarvish_bot</bdi></a>
        {active&&<a className="btn" href={publicWebPath('/admin/payments')}>{t('Connect receipts app','اتصال اپ مدیریت رسید')}</a>}
      </div>
    </section>
  </div>;
}
