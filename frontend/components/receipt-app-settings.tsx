'use client';

import {useEffect, useState, type FormEvent} from 'react';
import {Copy, KeyRound, X} from 'lucide-react';
import {confirmAction,AdminDialog} from '@/components/admin-dialog';
import {ReviewerField, reviewerId, reviewerLink} from './receipt-link';
import {fetchJson, submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';

const apiPath = '/admin/api/v2/receipt-app';
const paymentLabels:Record<string,[string,string]> = {
  local_exact:['تطبیق دقیق منبع انتخابی','Exact match from selected source'],settling:['کنترل تکرار','Checking duplicates'],
  ceiling:['بالاتر از سقف','Over limit'],deadline:['پایان مهلت','Timed out'],late:['اعلان دیرهنگام','Late event'],
  unreadable_or_conflict:['رسید ناقص یا نامنطبق','Incomplete or conflicting receipt'],reference_conflict:['مغایرت شناسه','Reference mismatch'],
  no_signal:['در انتظار واریز منطبق','Awaiting matching credit'],ambiguous:['تطبیق غیریکتا','Ambiguous match'],
  exact_match:['پیشنهاد تطبیق','Suggested match'],replaced:['تصویر تغییر کرده','Receipt replaced'],
  live_evidence_required:['شرایط تحویل خودکار کامل نیست','Insufficient evidence for auto approval'],
  waiting_receipt:['در انتظار رسید یا بررسی','Waiting for receipt or review'],paid:['پرداخت شده','Paid'],
  processing:['در حال پردازش','Processing'],rejected:['رد شده','Rejected'],failed:['ناموفق','Failed'],
  manual:['بررسی دستی','Manual review'],ocr:['خواندن رسید','Reading receipt'],match:['تطبیق','Match'],
  existing_order:['وضعیت ثبت‌شدهٔ سفارش','Existing decision'],case:['پروندهٔ باز','Open case'],
  ocr_timeout:['پایان مهلت خواندن رسید','OCR timed out'],cancelled:['لغو شده','Cancelled']
};
type Role = 'review' | 'device';
type BankSource={reviewed_at:number;sample_complete:boolean;device:number;source_id:string;source_kind:string;app_package:string;notification_title:string;valid_until:number;signing_cert:string};
type BankCard = {id:number;bank_id?:string;sources?:BankSource[]; name:string; suffix:string; package:string; title:string; configured:boolean;
  primary_kind:'bank_notification'|'bank_sms'; sms_package:string; sms_title:string;
  mode:'manual'|'suggest'|'auto'; paused:boolean; match_seconds:number; wait_seconds:number;
  recent?:{id:number;status:string;reason:string}[];channel?:string;approved_sources?:string[];
  ceiling:number; auto_enabled:boolean; exclusive_card:boolean};
type License = {state:string; days_left?:number | null; id?:string};
type Config = {
  banks?:{bank_id:string;fa:string;en:string}[];
  license?:License;
  enabled:boolean; activation_configured?:boolean; reviewers:number[]; default_reviewer?:number|null; cards:BankCard[];
  devices:{id:number; role:Role; actor:number | null; card_id:number | null}[];
};

export function ReceiptAppSettings({onClose, onAuthRequired}: {onClose:() => void; onAuthRequired:() => void}) {
  const fa = useUiLanguage().language === 'fa';
  const [config, setConfig] = useState<Config>();
  const [role, setRole] = useState<Role>('review');
  const [reviewer, setReviewer] = useState('');
  const [cardId, setCardId] = useState('');
  const [bank,setBank] = useState('');
  const [primaryKind,setPrimaryKind] = useState<'bank_notification'|'bank_sms'>('bank_notification');
  const [smsPackage,setSmsPackage] = useState('');
  const [smsTitle,setSmsTitle] = useState('');
  const [mode,setMode] = useState<'manual'|'suggest'|'auto'>('suggest');
  const [channel,setChannel]=useState('either');
  const [selected,setSelected]=useState<string[]>([]);
  const [risk,setRisk]=useState(false);
  const [exclusive,setExclusive]=useState(false);
  const [matchSeconds,setMatchSeconds] = useState(60);
  const [waitSeconds,setWaitSeconds] = useState(1800);
  const [ceiling,setCeiling] = useState(0);
  const [notice,setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState('');
  const [licenseCode, setLicenseCode] = useState('');
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);

  function fail(error: unknown) {
    const message = (error as Error).message;
    if (message === 'AUTH_REQUIRED') onAuthRequired();
    if (message==='Revoke the old device before changing the bank' && fa) {
      setError('برای تغییر بانک، ابتدا دسترسی گوشی قبلی این کارت را لغو کنید.');
    } else setError(message);
  }

  useEffect(() => {
    const controller = new AbortController();
    fetchJson<Config>(apiPath, controller.signal).then(result => {
      setConfig(result);
      setReviewer(reviewerId(result.reviewers,'',result.default_reviewer));
    }).catch(error => { if (!controller.signal.aborted) fail(error); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!token) return;
    const timeout = window.setTimeout(() => setToken(''), 600_000);
    return () => window.clearTimeout(timeout);
  }, [token]);

  function selectCard(value: string) {
    setToken('');setCardId(value);
    const card = config?.cards.find(card => String(card.id) === value);
    setBank(card?.bank_id || '');
    loadPolicy(card);
  }

  function loadPolicy(card?:BankCard) {
    setPrimaryKind(card?.primary_kind || 'bank_notification');
    setSmsPackage(card?.sms_package || '');
    setSmsTitle(card?.sms_title || '');
    setMode(card?.auto_enabled?'auto':card?.mode==='manual'?'manual':'suggest');
    setChannel(card?.channel||'either');setSelected(card?.approved_sources||[]);setRisk(false);setExclusive(false);

    setMatchSeconds(card?.match_seconds ?? 60); setWaitSeconds(card?.wait_seconds ?? 1800);
    setCeiling(card?.ceiling ?? 0);
  }

  async function stopAuto(all=false) {
    setBusy(true);setError('');setNotice('');
    try {
      if(all) await submitForm(apiPath+'/pause-all',{});
      else await submitForm(apiPath+'/pause',{card_id:Number(cardId)});
      setMode('suggest');setRisk(false);setExclusive(false);
      setNotice(fa?'تأیید خودکار متوقف شد.':'Automatic approval paused.');
      setConfig(await fetchJson<Config>(apiPath));
    }catch(error){fail(error);}finally{setBusy(false);}
  }

  async function savePolicy(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(''); setNotice(''); setToken('');
    try {
      const result = await submitForm(apiPath + '/policy', {
        card_id:Number(cardId), primary_kind:primaryKind,
        sms_package:primaryKind === 'bank_sms' ? '' : smsPackage,
        sms_title:primaryKind === 'bank_sms' ? '' : smsTitle,
        enabled:mode==='auto', exclusive_card:mode==='auto'&&exclusive, mode, paused:mode!=='auto',
        risk,channel,selected:selected.join(','),
        match_seconds:matchSeconds, wait_seconds:waitSeconds, ceiling,
      });
      const updated = await fetchJson<Config>(apiPath);
      setConfig(updated);
      loadPolicy(updated.cards.find(card => String(card.id)===cardId));
      setNotice(result.repair_required ? (fa ? 'منبع تغییر کرد؛ گوشی اعلان را دوباره متصل کنید.' : 'Source changed. Re-pair notification devices.')
        : (fa ? 'تنظیمات ذخیره شد.' : 'Settings saved.'));
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  async function refreshLicense(activating = false) {
    setNotice('');setCopied(false);
    setBusy(true);
    setError('');
    setToken('');
    setLicenseCode('');
    try {
      const result = await fetchJson<Config>(apiPath);
      setConfig(result);
      const actor=reviewerId(result.reviewers,reviewer,result.default_reviewer);
      setReviewer(actor);
      if (activating) {setCardId('');setBank('');}
      loadPolicy(activating ? undefined : result.cards.find(card=>String(card.id)===cardId));
      if (activating && result.license?.state==='active') {
        setRole('review');
        if (actor && !result.devices.some(d=>d.role==='review'&&String(d.actor)===actor)) {
          try { setToken(await reviewerLink(actor,fa)); }
          catch (error) {
            setNotice(fa ? 'لایسنس فعال شد. ساخت لینک را بدون ورود مجدد کد تکرار کنید.' : 'Activated. Retry link creation without entering the key again.');
            fail(error);
          }
        }
      }
    } catch (error) {
      setConfig(current => current && ({...current, license:{state:'unavailable'}}));
      fail(error);
    } finally { setBusy(false); }
  }

  async function activateLicense(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    setToken('');setLicenseCode('');setNotice('');
    try {
      const result = await submitForm(apiPath + '/license', {code: licenseCode.trim()});
      await refreshLicense(result.license?.state==='active');
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  const paired=Boolean(config?.devices?.some(d=>d.role===role && (role==='review'
    ?String(d.actor)===reviewer:String(d.card_id)===cardId)));
  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(paired)return;
    setBusy(true);
    setError('');
    setToken('');
    setCopied(false);setNotice('');
    try {
      if(role==='review'){
        setToken(await reviewerLink(reviewer,fa));
        return;
      }
      const result = await submitForm(apiPath + '/tokens', {
        role, card_id: Number(cardId),
        bank_id:bank,
      });
      const updated=await fetchJson<Config>(apiPath);
      setConfig(updated);loadPolicy(updated.cards.find(card=>String(card.id)===cardId));
      if(updated.license?.state===config?.license?.state) setToken(result.token);
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  async function removeSource(row:BankSource) {
    if(!await confirmAction(fa?'این منبع از فهرست مجاز حذف شود؟':'Remove this source?'))return;
    setBusy(true);setError('');
    try {
      await submitForm(apiPath+'/remove-source',{device:row.device,source_id:row.source_id});
      setConfig(await fetchJson<Config>(apiPath));
    } catch(error){fail(error);} finally {setBusy(false);}
  }

  async function revoke(id: number) {
    setBusy(true);
    setError('');
    try {
      await submitForm(apiPath + '/devices/' + id + '/revoke', {});
      setConfig(await fetchJson<Config>(apiPath));
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  const reviewerField=config?.enabled && <ReviewerField ids={config.reviewers} value={reviewer} busy={busy} fa={fa}
    onChange={id=>{setReviewer(id);setToken('');setNotice('');setError('');}}/>;
  const heading = fa ? 'اتصال اپ مدیریت رسید' : 'Connect Receipts App';
  const license = config?.license;
  const licensed = license?.state === 'active' || license?.state === 'test';
  const licenseLabels: Record<string, [string, string]> = {
    signature_replayed: ['درخواست تکراری رد شد', 'Repeated request rejected'],
    active: ['فعال', 'Active'], unused: ['فعال‌نشده', 'Inactive'],
    expired: ['منقضی', 'Expired'], suspended: ['معلق', 'Suspended'], revoked: ['باطل‌شده', 'Revoked'],
    binding_mismatch: ['مشخصات سرور یا ربات تغییر کرده است', 'Server or bot identity has changed'],
    rate_limited: ['درخواست‌ها زیاد است. کمی بعد بررسی کنید', 'Too many requests. Try again later'],
    telegram_unavailable: ['ارتباط با تلگرام برقرار نشد', 'Telegram is unavailable'],
    signature_invalid: ['کلید نصب یا ساعت سرور را بررسی کنید', 'Check the installation key and clock'],
    invalid_panel_url: ['دامنهٔ HTTPS پنل را بررسی کنید', 'Check the HTTPS panel domain'],
    unconfigured: ['سرویس لایسنس تنظیم نشده است', 'License service is not configured'],
  };
  const licenseLabel = license && (licenseLabels[license.state] || ['فعلاً قابل بررسی نیست', 'Temporarily unavailable']);
  const label = (name: Role) => name === 'review'
    ? (fa ? 'مدیر بررسی رسید' : 'Receipt reviewer')
    : (fa ? 'گوشی دریافت اعلان' : 'Notification device');

  return <AdminDialog label={heading} busy={busy} onClose={onClose}>
    <section className="modal-card" data-no-i18n="true" dir={fa ? 'rtl' : 'ltr'}>
      <div className="modal-head"><h2>{heading}</h2><button className="icon-btn" type="button" disabled={busy} onClick={onClose} aria-label={fa ? 'بستن' : 'Close'}><X size={18}/></button></div>
      {error && <p className="settings-error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {config && !config.enabled && <p>{fa ? 'ماژول مدیریت رسید در سرور فعال نیست.' : 'The receipts module is disabled on this server.'}</p>}
      {config?.enabled && license && license.state !== 'test' && licenseLabel && <div className="kvs">
        <div className="kv">
          <span>{fa ? 'لایسنس اپ رسید' : 'Receipts app license'}</span>
          <strong>{licenseLabel[fa ? 0 : 1]}{license.days_left != null && <> · <bdi>{license.days_left}</bdi> {fa ? 'روز' : 'days'}</>}</strong>
        </div>
        <button type="button" className="btn" disabled={busy} onClick={() => void refreshLicense()}>
          {fa ? 'بررسی دوبارهٔ لایسنس و دستگاه‌ها' : 'Refresh license and devices'}
        </button>
        {!licensed && config.activation_configured && ['unused','expired','revoked','binding_mismatch','suspended'].includes(license.state) && <form className="form-grid" onSubmit={activateLicense}>
          <label className="form-field">{fa ? 'کد لایسنس' : 'License key'}
            <input dir="ltr" type="password" disabled={busy} value={licenseCode} onChange={event => setLicenseCode(event.target.value)}
              maxLength={60} autoComplete="off" placeholder="DBR1-…" required/>
          </label>
          <p className="muted">{fa ? 'کد را فقط در وب D BOT وارد کنید. پس از فعال‌سازی، لینک خصوصی مدیر انتخابی ساخته می‌شود.' : 'Enter the key only in D BOT web. Activation creates a private link for the selected reviewer.'}</p>
          {reviewerField}
          <button className="btn primary" type="submit" disabled={busy || !licenseCode.trim()}>
            {fa ? 'فعال‌سازی لایسنس' : 'Activate license'}
          </button>
        </form>}
      </div>}
      {config?.enabled && !licensed && <button className="btn danger" type="button" disabled={busy} onClick={()=>void stopAuto(true)}>
        {fa?'توقف فوری تأیید خودکار همهٔ کارت‌ها':'Pause automatic approval on all cards'}</button>}
      {config?.enabled && licensed && <>
        <form className="form-grid" onSubmit={generate}>
          <label className="form-field">{fa ? 'نقش گوشی' : 'Device role'}
            <select disabled={busy} value={role} onChange={event => {setRole(event.target.value as Role);setToken('');}}>
              <option value="review">{label('review')}</option><option value="device">{label('device')}</option>
            </select>
          </label>
          {role === 'review' ? reviewerField : <>
            <label className="form-field">{fa ? 'کارت مقصد' : 'Destination bank card'}
              <select required disabled={busy} value={cardId} onChange={event => selectCard(event.target.value)}>
                <option value="">{fa ? 'انتخاب کارت' : 'Select card'}</option>
                {config.cards.map(card => <option key={card.id} value={card.id}>{card.name} · ••{card.suffix}</option>)}
              </select>
            </label>
            <label className="form-field">{fa?'بانک کارت مقصد':'Destination bank'}
              <select disabled={busy||!cardId} value={bank} required onChange={e=>{setBank(e.target.value);setToken('');}}>
                <option value="">{fa?'انتخاب بانک':'Select bank'}</option>
                {(config.banks||[]).map(b=><option key={b.bank_id} value={b.bank_id}>{fa?b.fa:b.en}</option>)}
              </select>
            </label>
            <p>{fa?'پس از اتصال گوشی، «افزودن منبع» را بزنید و نمونهٔ واقعی را با گردش حساب تطبیق دهید. عنوان و شناسهٔ برنامه روی گوشی تشخیص داده می‌شوند.':'Pair the phone, choose Add source, then check a real sample against your statement. The phone detects the package and title.'}</p>
          </>}
          {paired&&<p role="status">{fa?'این گوشی ثبت شده است و لینک تازه لازم ندارد.':'This phone is paired. No new link is needed.'}</p>}
          {role==='review'&&<p className="muted">{fa?'برای دریافت اعلان روی گوشی مالک، در تنظیمات DApp منابع بانکی را باز کنید. نقش گوشی اعلان برای دستگاه جداگانه است.':'Owners can open Bank sources in DApp on this phone. Choose Notification device for a separate phone.'}</p>}
          <button className="btn primary" type="submit" disabled={busy || paired || (role==='review' ? !reviewer : !cardId||!bank)}><KeyRound size={16}/>{fa ? 'تولید لینک لایسنس' : 'Generate licence link'}</button>
        </form>
        {role==='device' && config.cards.find(card=>String(card.id)===cardId)?.configured && <form className="form-grid" onSubmit={savePolicy}>
          <h3>{fa?'منابع همین کارت':'Sources on this card'}</h3>
          <p>{config.devices.some(d=>d.role==='device' && String(d.card_id)===cardId)
            ?(fa?'دسترسی دستگاه ثبت شده است. وضعیت آنلاین را در گوشی بررسی کنید.':'Device paired. Check online status on the phone.')
            :(fa?'گوشی اعلان متصل نیست.':'No notification phone paired.')}</p>
          <button type="button" className="btn danger" disabled={busy} onClick={()=>void stopAuto()}>{fa?'توقف فوری تأیید خودکار':'Stop automatic approvals'}</button>
          <p>{fa?'هر منبع را با یک واریز واقعی روی دستگاه ثبت کنید. برای حالت خودکار، منابع مجاز را جداگانه انتخاب کنید.':'Enroll each source with a real deposit and explicitly select sources for automatic approval.'}</p>
          {(config.cards.find(c=>String(c.id)===cardId)?.sources||[]).map(row=>
            <div className="kv" key={row.device+row.source_id}>
              {mode==='auto'&&<input type="checkbox" aria-label={row.notification_title}
                disabled={!row.sample_complete || row.valid_until*1000<=Date.now() || (channel!=='either'&&row.source_kind!==channel) ||
                  (!row.signing_cert && row.app_package!=='android.telephony.sms')}
                checked={selected.includes(row.source_id)}
                onChange={e=>setSelected(e.target.checked?[...selected,row.source_id]:selected.filter(id=>id!==row.source_id))}/>}
              <span><strong>{row.source_kind==='bank_sms' && row.notification_title==='09999987641' &&
                config.cards.find(c=>String(c.id)===cardId)?.bank_id==='saman' && (fa?'بلو بانک · ':'Blu Bank · ')}<bdi>{row.notification_title}</bdi></strong> · {row.source_kind==='bank_sms'?(fa?'پیامک':'SMS'):(fa?'اعلان بانک':'Bank app')}
                <br/><bdi dir="ltr">{row.app_package}</bdi> · {row.valid_until*1000>Date.now()?(fa?'معتبر تا':'Until'):(fa?'منقضی':'Expired')} {new Date(row.valid_until*1000).toLocaleDateString(fa?'fa-IR':'en-GB')}
                <br/>{row.sample_complete?(fa?'نمونهٔ محلی کامل':'Complete local sample'):(fa?'نمونهٔ محلی ناقص':'Incomplete local sample')} · {new Date(row.reviewed_at*1000).toLocaleDateString(fa?'fa-IR':'en-GB')}
                <br/>{row.signing_cert?<bdi dir="ltr" style={{overflowWrap:'anywhere'}}>SHA-256 · {row.signing_cert}</bdi>:(fa?'گواهی نامشخص':'Certificate unavailable')}</span>
              <button type="button" className="btn danger" disabled={busy} onClick={()=>void removeSource(row)}>{fa?'حذف منبع':'Remove source'}</button>
            </div>)}
          <button type="button" className="btn" disabled={busy} onClick={()=>void refreshLicense()}>{fa?'به‌روزرسانی منابع':'Refresh sources'}</button>
          <label className="form-field">{fa ? 'حالت تطبیق' : 'Matching mode'}
            <select value={mode} onChange={event=>setMode(event.target.value as typeof mode)}>
              <option value="manual">{fa ? 'دستی' : 'Manual'}</option><option value="suggest">{fa ? 'پیشنهاد' : 'Suggest'}</option>
              <option value="auto">{fa?'تأیید و تحویل خودکار':'Automatic approval and delivery'}</option>
            </select>
          </label>
          {mode==='auto'&&<>
            <label>{fa?'منبع مجاز':'Allowed channel'}<select value={channel} onChange={e=>{setChannel(e.target.value);setSelected([]);setRisk(false);}}>
              <option value="either">{fa?'هر یک به‌تنهایی':'Either one'}</option><option value="bank_sms">SMS</option>
              <option value="bank_notification">{fa?'اعلان بانک':'Bank app'}</option></select></label>
            <label><input type="checkbox" required checked={exclusive} onChange={e=>setExclusive(e.target.checked)}/>{fa?'این کارت فقط برای همین نصب استفاده می‌شود.':'This card is exclusive to this installation.'}</label>
            <label><input type="checkbox" required checked={risk} onChange={e=>setRisk(e.target.checked)}/>{fa?'پیامک، اعلان و عکس قابل جعل‌اند. خطر تحویل بدون استعلام بانک را می‌پذیرم.':'SMS, notifications and photos can be forged. I accept delivery without bank verification.'}</label>
          </>}
          <label className="form-field">{fa ? 'سقف مبلغ (تومان)' : 'Approval ceiling (toman)'}
            <input type="number" min={mode==='auto'?1:0} max={10000000000000} value={ceiling} onChange={e=>setCeiling(Number(e.target.value))} required/>
          </label>
          <label className="form-field">{fa ? 'بازه تطبیق (ثانیه)' : 'Match window (seconds)'}
            <input type="number" min={mode==='auto'?1:0} max={mode==='auto'?300:600} value={matchSeconds} onChange={e=>setMatchSeconds(Number(e.target.value))} required/>
          </label>
          <label className="form-field">{fa ? 'مهلت انتظار (ثانیه)' : 'Wait window (seconds)'}
            <input type="number" min={60} max={86400} value={waitSeconds} onChange={e=>setWaitSeconds(Number(e.target.value))} required/>
          </label>
          {mode==='auto'&&!selected.length&&<p>{fa?'حداقل یک منبع کامل را در بالا انتخاب کنید.':'Select at least one complete source above.'}</p>}
          <details><summary>{fa?'علت و وضعیت رسیدهای اخیر':'Recent receipt outcomes'}</summary>
            {config.cards.find(c=>String(c.id)===cardId)?.recent?.map(x=><p key={x.id}>#{x.id} · {paymentLabels[x.status]?.[fa?0:1]||x.status} · {paymentLabels[x.reason]?.[fa?0:1]||x.reason}</p>)}
          </details>
          <button type="submit" className="btn primary" disabled={busy||(mode==='auto'&&!selected.length)}>{fa ? 'ذخیره تنظیمات تطبیق' : 'Save matching policy'}</button>
        </form>}
        {token && <div className="form-grid">
          <label className="form-field">{fa ? 'لینک خصوصی یک‌بارمصرف را تا ۱۰ دقیقه در «تنظیمات ← لینک لایسنس» اپ وارد کنید.' : 'Paste this link in the app within 10 minutes.'}
            <input dir="ltr" readOnly value={token} onFocus={event => event.currentTarget.select()} autoComplete="off"/>
          </label>
          <button className="btn" type="button" onClick={async () => {
            try { await navigator.clipboard.writeText(token); setCopied(true); }
            catch {setError(fa ? 'لینک لایسنس را از کادر کپی کنید.' : 'Copy the link from the field.');}
          }}><Copy size={16}/>{copied ? (fa ? 'کپی شد' : 'Copied') : (fa ? 'کپی لینک لایسنس' : 'Copy link')}</button>
        </div>}
      </>}
      {config?.enabled && config.devices.length > 0 && <div className="kvs">
          <h3>{fa ? 'اتصال‌های لغونشده' : 'Unrevoked connections'}</h3>
          {config.devices.map(device => <div className="kv" key={device.id}>
            <span>{label(device.role)} <bdi>#{device.id}</bdi>{device.actor ? <> · <bdi>{device.actor}</bdi></> : null}</span>
            <button type="button" className="btn danger" disabled={busy} onClick={() => void revoke(device.id)}>{fa ? 'قطع دسترسی' : 'Revoke'}</button>
          </div>)}
        </div>}
    </section>
  </AdminDialog>;
}
