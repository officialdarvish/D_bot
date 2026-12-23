'use client';

import {useEffect, useRef, useState, type FormEvent} from 'react';
import {KeyRound, ExternalLink, RefreshCw, ShieldCheck} from 'lucide-react';
import {fetchJson, submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';
import {publicWebPath} from '@/lib/web-path';

const path = '/admin/api/v2/licence';
type Licence = {state:string; days_left?:number; id?:string; expires?:number};
type Config = {ok:boolean; license:Licence; live_enabled:boolean; issuer:string|null; purchase_url:string};
const labels:Record<string,[string,string]> = {
  active:['فعال','Active'], unused:['فعال‌نشده','Not activated'], expired:['منقضی','Expired'],
  suspended:['معلق','Suspended'], revoked:['باطل‌شده','Revoked'],
  binding_mismatch:['عدم تطابق مشخصات نصب','Installation binding mismatch'],
  signature_invalid:['کلید نصب یا ساعت سرور نامعتبر است','Invalid installation key or server clock'],
  signature_replayed:['درخواست تکراری رد شد','Repeated request rejected'],
  invalid_panel_url:['دامنه اصلی HTTPS پنل نامعتبر است','Invalid HTTPS panel domain'],
  telegram_unavailable:['تلگرام در دسترس نیست','Telegram unavailable'],
  rate_limited:['تعداد درخواست‌ها زیاد است','Rate limited'],
  unconfigured:['سرویس تنظیم نشده است','Issuer not configured'],
  unavailable:['اعتبارسنجی ممکن نیست','Verification unavailable'],
  disabled:['غیرفعال در تنظیمات سرور','Disabled on server'],
  test:['فقط حالت آزمایشی؛ بدون لایسنس واقعی','Simulation only; no live licence'],
};

export function LicenceSection({reloadKey,setAuthRequired}:{reloadKey:number;setAuthRequired:(required:boolean)=>void}) {
  const fa=useUiLanguage().language==='fa';
  const t=(en:string, persian:string)=>fa?persian:en;
  const [config,setConfig]=useState<Config>();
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
    setError('');
    fetchJson<Config>(path,controller.signal).then(result=>{
      if(!controller.signal.aborted) setConfig(result);
    }).catch(err=>{if(!controller.signal.aborted){setConfig(undefined);fail(err);}});
    return ()=>controller.abort();
  },[reloadKey]);
  async function refresh() {
    if(inFlight.current)return;
    inFlight.current=true;setBusy(true);setError('');setNotice('');
    try{setConfig(await fetchJson<Config>(path));}
    catch(err){setConfig(undefined);fail(err);}
    finally{inFlight.current=false;setBusy(false);}
  }
  async function activate(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(inFlight.current||!code.trim())return;
    inFlight.current=true;setBusy(true);setError('');setNotice('');
    const submitted=code.trim();setCode('');
    try{
      const result=await submitForm(path+'/activate',{code:submitted}) as {license:Licence};
      setConfig(current=>current&&({...current,license:result.license}));
      if(result.license?.state==='active')setNotice(t('Licence activated and verified.','لایسنس فعال و تأیید شد.'));
    }catch(err){
      // A lost response or issuer outage must not be shown as success.
      setConfig(current=>current&&({...current,license:{state:'unavailable'}}));
      fail(err);
    }finally{inFlight.current=false;setBusy(false);}
  }
  const state=config?.license.state;
  const status=state?(labels[state]||labels.unavailable)[fa?0:1]:t('Checking…','در حال بررسی…');
  const active=state==='active';
  const canActivate=Boolean(config?.live_enabled&&config.issuer&&state&&['unused','expired','revoked','suspended','binding_mismatch'].includes(state));
  return <div dir={fa?'rtl':'ltr'} className="section-grid settings-grid" data-no-i18n="true">
    <section className="card">
      <div className="panel-head"><h2><KeyRound size={20}/> {t('Receipt management app','اپ مدیریت رسید')}</h2><span className={`badge ${active?'green':state?'red':''}`} role="status">{status}</span></div>
      <p className="muted">{t('Your licence is verified by the central issuer and bound to this installation.','لایسنس توسط سرویس مرکزی اعتبارسنجی شده و به همین نصب متصل است.')}</p>
      {error&&<p className="settings-error" role="alert">{error}</p>}
      {notice&&<p role="status">{notice}</p>}
      {config&&<div className="kvs">
        <div className="kv"><span>{t('Issuer','سرویس صادرکننده')}</span><strong dir="ltr">{config.issuer||'—'}</strong></div>
        {config.license.id&&<div className="kv"><span>{t('Licence ID','شناسه لایسنس')}</span><strong dir="ltr">{config.license.id}</strong></div>}
        {config.license.days_left!=null&&<div className="kv"><span>{t('Remaining days','روز باقی‌مانده')}</span><strong><bdi>{config.license.days_left}</bdi></strong></div>}
      </div>}
      {config&&(!config.live_enabled||!config.issuer)&&<p className="muted">{t('Server configuration is disabled or incomplete. Ask the installation owner to verify RECEIPTS_ENABLED, the official issuer URL and its public key. Restart the bot and API after changes.','تنظیمات سرور غیرفعال یا ناقص است. مالک نصب باید RECEIPTS_ENABLED، آدرس سرویس مرکزی و کلید عمومی آن را بررسی و سپس ربات و API را راه‌اندازی مجدد کند.')}</p>}
      {state==='unavailable'&&<p className="muted">{t('Do not enter a new key until the issuer connection and public key have been checked.','پیش از وارد کردن کد جدید، ارتباط سرویس مرکزی و کلید عمومی را بررسی کنید.')}</p>}
      {canActivate&&<form className="form-grid" onSubmit={activate}>
        <label className="form-field">{t('Licence key','کد لایسنس')}
          <input type="password" dir="ltr" autoComplete="off" maxLength={60} value={code} onChange={event=>setCode(event.target.value)} placeholder="DBR1-…" required/>
        </label>
        <p className="muted">{t('Open the licensed HTTPS panel and enable bot-to-bot communication in BotFather. The code will not be stored in this browser.','پنل HTTPS اصلی را باز کنید و ارتباط ربات‌به‌ربات را در BotFather فعال کنید. کد در مرورگر ذخیره نمی‌شود.')}</p>
        <button type="submit" className="btn primary" disabled={busy||!code.trim()}><ShieldCheck size={16}/> {t('Activate licence','فعال‌سازی لایسنس')}</button>
      </form>}
      <div className="card-actions">
        <button type="button" className="btn" disabled={busy} onClick={()=>void refresh()}><RefreshCw size={16}/> {t('Check status','بررسی وضعیت')}</button>
        <a className="btn primary" href="https://t.me/officialdarvish_bot" target="_blank" rel="noopener noreferrer"><ExternalLink size={16}/> {t('Buy licence','خرید لایسنس')} <bdi>@officialdarvish_bot</bdi></a>
        {active&&<a className="btn" href={publicWebPath('/admin/payments')}>{t('Connect receipts app','اتصال اپ مدیریت رسید')}</a>}
      </div>
    </section>
  </div>;
}
