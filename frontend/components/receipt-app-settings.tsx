'use client';

import {useEffect, useState, type FormEvent} from 'react';
import {Copy, KeyRound, X} from 'lucide-react';
import {AdminDialog} from '@/components/admin-dialog';
import {ReviewerField, reviewerId, reviewerLink} from './receipt-link';
import {fetchJson, submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';

const apiPath = '/admin/api/v2/receipt-app';
type Role = 'review' | 'device';
type BankCard = {id:number; name:string; suffix:string; package:string; title:string; configured:boolean;
  primary_kind:'bank_notification'|'bank_sms'; sms_package:string; sms_title:string;
  mode:'manual'|'suggest'|'auto'; paused:boolean; match_seconds:number; wait_seconds:number;
  ceiling:number; auto_enabled:boolean; exclusive_card:boolean};
type License = {state:string; days_left?:number | null; id?:string};
type Config = {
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
  const [packageName, setPackageName] = useState('');
  const [title, setTitle] = useState('');
  const [primaryKind,setPrimaryKind] = useState<'bank_notification'|'bank_sms'>('bank_notification');
  const [smsPackage,setSmsPackage] = useState('');
  const [smsTitle,setSmsTitle] = useState('');
  const [mode,setMode] = useState<'manual'|'suggest'|'auto'>('suggest');
  const [paused,setPaused] = useState(true);
  const [autoEnabled,setAutoEnabled] = useState(false);
  const [exclusive,setExclusive] = useState(false);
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
    setError(message);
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
    setPackageName(card?.package || '');
    setTitle(card?.title || '');
    loadPolicy(card);
  }

  function loadPolicy(card?:BankCard) {
    setPrimaryKind(card?.primary_kind || 'bank_notification');
    setSmsPackage(card?.sms_package || '');
    setSmsTitle(card?.sms_title || '');
    setMode(card?.mode || 'suggest'); setPaused(card?.paused ?? true);
    setAutoEnabled(card?.auto_enabled ?? false); setExclusive(card?.exclusive_card ?? false);
    setMatchSeconds(card?.match_seconds ?? 60); setWaitSeconds(card?.wait_seconds ?? 1800);
    setCeiling(card?.ceiling ?? 0);
  }

  async function savePolicy(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(''); setNotice(''); setToken('');
    try {
      const result = await submitForm(apiPath + '/policy', {
        card_id:Number(cardId), primary_kind:primaryKind,
        sms_package:primaryKind === 'bank_sms' ? '' : smsPackage,
        sms_title:primaryKind === 'bank_sms' ? '' : smsTitle,
        enabled:autoEnabled, exclusive_card:exclusive, mode, paused,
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
      setCardId('');
      setPackageName('');
      setTitle('');
      loadPolicy();
      if (activating && result.license?.state==='active') {
        setRole('review');
        if (actor) {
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

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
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
        source_package: packageName, source_title: title,
      });
      const updated=await fetchJson<Config>(apiPath);
      setConfig(updated);loadPolicy(updated.cards.find(card=>String(card.id)===cardId));
      if(updated.license?.state===config?.license?.state) setToken(result.token);
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  async function revoke(id: number) {
    setBusy(true);
    setError('');
    try {
      await submitForm(apiPath + '/devices/' + id + '/revoke', {});
      setConfig(current => current && ({...current,devices:current.devices.filter(device => device.id !== id)}));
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
            <label className="form-field">{fa ? 'شناسه برنامهٔ اعلان' : 'Notification source package'}
              <input dir="ltr" disabled={busy} value={packageName} onChange={event => {setToken('');setPackageName(event.target.value);}} maxLength={200} required/>
            </label>
            <label className="form-field">{fa ? 'عنوان دقیق اعلان' : 'Exact notification title'}
              <input disabled={busy} value={title} onChange={event => {setToken('');setTitle(event.target.value);}} maxLength={100} required/>
            </label>
          </>}
          <button className="btn primary" type="submit" disabled={busy || (role === 'review' && !reviewer)}><KeyRound size={16}/>{fa ? 'تولید لینک لایسنس' : 'Generate licence link'}</button>
        </form>
        {role==='device' && config.cards.find(card=>String(card.id)===cardId)?.configured && <form className="form-grid" onSubmit={savePolicy}>
          <h3>{fa ? 'منابع بانکی و تأیید خودکار' : 'Bank sources and automatic approval'}</h3>
          <label className="form-field">{fa ? 'نوع منبع اصلی' : 'Primary source type'}
            <select value={primaryKind} onChange={event=>setPrimaryKind(event.target.value as typeof primaryKind)}>
              <option value="bank_notification">{fa ? 'اعلان برنامهٔ بانک' : 'Bank notification'}</option>
              <option value="bank_sms">{fa ? 'اعلان پیامک واریز بانک' : 'Bank deposit SMS notification'}</option>
            </select>
          </label>
          {primaryKind==='bank_notification' && <>
            <label className="form-field">{fa ? 'شناسه برنامهٔ پیامک (اختیاری)' : 'SMS app package (optional)'}
              <input dir="ltr" value={smsPackage} onChange={event=>setSmsPackage(event.target.value)} maxLength={200}/>
            </label>
            <label className="form-field">{fa ? 'عنوان دقیق فرستنده بانک در اعلان پیامک' : 'Exact bank sender title in SMS notification'}
              <input value={smsTitle} onChange={event=>setSmsTitle(event.target.value)} maxLength={100}/>
            </label>
          </>}
          <label className="form-field">{fa ? 'حالت تطبیق' : 'Matching mode'}
            <select value={mode} onChange={event=>setMode(event.target.value as typeof mode)}>
              <option value="manual">{fa ? 'دستی' : 'Manual'}</option><option value="suggest">{fa ? 'پیشنهاد' : 'Suggest'}</option>
              <option value="auto">{fa ? 'خودکار' : 'Automatic'}</option>
            </select>
          </label>
          <label className="form-field">{fa ? 'سقف مبلغ (تومان)' : 'Approval ceiling (toman)'}
            <input type="number" min={0} max={10000000000000} value={ceiling} onChange={e=>setCeiling(Number(e.target.value))} required/>
          </label>
          <label className="form-field">{fa ? 'بازه تطبیق (ثانیه)' : 'Match window (seconds)'}
            <input type="number" min={0} max={600} value={matchSeconds} onChange={e=>setMatchSeconds(Number(e.target.value))} required/>
          </label>
          <label className="form-field">{fa ? 'مهلت انتظار (ثانیه)' : 'Wait window (seconds)'}
            <input type="number" min={60} max={86400} value={waitSeconds} onChange={e=>setWaitSeconds(Number(e.target.value))} required/>
          </label>
          <label><input type="checkbox" checked={paused} onChange={e=>setPaused(e.target.checked)}/> {fa ? 'توقف فوری تطبیق خودکار' : 'Pause automatic matching'}</label>
          <label><input type="checkbox" checked={exclusive} onChange={e=>setExclusive(e.target.checked)}/> {fa ? 'این کارت فقط برای همین پروژه است؛ در پروژه دیگری استفاده نمی‌شود.' : 'This card is exclusive to this project, never used in another project.'}</label>
          <label><input type="checkbox" checked={autoEnabled} onChange={e=>setAutoEnabled(e.target.checked)}/> {fa ? 'پس از آزمون واقعی، تأیید خودکار زنده را فعال کن.' : 'Enable live automatic approval after real validation.'}</label>
          <p>{fa ? 'فقط یک اعلان معتبر با شناسه پیگیری منطبق و یکتا کافی است. رسید مبهم یا مشترک باید دستی بررسی شود. پیامک به‌تنهایی قابل جعل است؛ ابتدا با گردش حساب واقعی آزمایش کنید.' : 'One valid, uniquely matched bank event is sufficient. Ambiguous or shared-card cases stay manual. SMS senders can be spoofed; validate against real bank transactions first.'}</p>
          <button type="submit" className="btn primary" disabled={busy}>{fa ? 'ذخیره تنظیمات تطبیق' : 'Save matching policy'}</button>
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
