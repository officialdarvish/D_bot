'use client';

import {useEffect, useState, type FormEvent} from 'react';
import {Copy, KeyRound, X} from 'lucide-react';
import {AdminDialog} from '@/components/admin-dialog';
import {fetchJson, submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';

const apiPath = '/admin/api/v2/receipt-app';
type Role = 'review' | 'device';
type BankCard = {id:number; name:string; suffix:string; package:string; title:string};
type License = {state:string; days_left?:number | null; id?:string};
type Config = {
  license?:License;
  enabled:boolean; reviewers:number[]; cards:BankCard[];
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
      setReviewer(result.reviewers?.[0]?.toString() || '');
    }).catch(error => { if (!controller.signal.aborted) fail(error); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!token) return;
    const timeout = window.setTimeout(() => setToken(''), 600_000);
    return () => window.clearTimeout(timeout);
  }, [token]);

  function selectCard(value: string) {
    setCardId(value);
    const card = config?.cards.find(card => String(card.id) === value);
    setPackageName(card?.package || '');
    setTitle(card?.title || '');
  }

  async function refreshLicense() {
    setBusy(true);
    setError('');
    setToken('');
    setLicenseCode('');
    try {
      const result = await fetchJson<Config>(apiPath);
      setConfig(result);
      setReviewer(result.reviewers?.[0]?.toString() || '');
      setCardId('');
      setPackageName('');
      setTitle('');
    } catch (error) {
      setConfig(current => current && ({...current, license:{state:'unavailable'}}));
      fail(error);
    } finally { setBusy(false); }
  }

  async function activateLicense(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      await submitForm(apiPath + '/license', {code: licenseCode.trim()});
      await refreshLicense();
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    setToken('');
    setCopied(false);
    try {
      const result = await submitForm(apiPath + '/tokens', {
        role, reviewer_id: Number(reviewer), card_id: Number(cardId),
        source_package: packageName, source_title: title,
      });
      setToken(result.token);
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
      {config && !config.enabled && <p>{fa ? 'ماژول مدیریت رسید در سرور فعال نیست.' : 'The receipts module is disabled on this server.'}</p>}
      {config?.enabled && license && license.state !== 'test' && licenseLabel && <div className="kvs">
        <div className="kv">
          <span>{fa ? 'لایسنس اپ رسید' : 'Receipts app license'}</span>
          <strong>{licenseLabel[fa ? 0 : 1]}{license.days_left != null && <> · <bdi>{license.days_left}</bdi> {fa ? 'روز' : 'days'}</>}</strong>
        </div>
        <button type="button" className="btn" disabled={busy} onClick={() => void refreshLicense()}>
          {fa ? 'بررسی دوبارهٔ لایسنس و دستگاه‌ها' : 'Refresh license and devices'}
        </button>
        {!licensed && ['unused','expired','revoked','binding_mismatch','suspended'].includes(license.state) && <form className="form-grid" onSubmit={activateLicense}>
          <label className="form-field">{fa ? 'کد لایسنس' : 'License key'}
            <input dir="ltr" type="password" value={licenseCode} onChange={event => setLicenseCode(event.target.value)}
              maxLength={60} autoComplete="off" placeholder="DBR1-…" required/>
          </label>
          <button className="btn primary" type="submit" disabled={busy || !licenseCode.trim()}>
            {fa ? 'فعال‌سازی لایسنس' : 'Activate license'}
          </button>
        </form>}
      </div>}
      {config?.enabled && licensed && <>
        <form className="form-grid" onSubmit={generate}>
          <label className="form-field">{fa ? 'نقش گوشی' : 'Device role'}
            <select value={role} onChange={event => {setRole(event.target.value as Role);setToken('');}}>
              <option value="review">{label('review')}</option><option value="device">{label('device')}</option>
            </select>
          </label>
          {role === 'review' ? <label className="form-field">{fa ? 'آیدی تلگرام بررسی‌کننده' : 'Reviewer Telegram ID'}
            <select required value={reviewer} onChange={event => setReviewer(event.target.value)}>
              {config.reviewers.map(id => <option key={id} value={id}>{id}</option>)}
            </select>
          </label> : <>
            <label className="form-field">{fa ? 'کارت مقصد' : 'Destination bank card'}
              <select required value={cardId} onChange={event => selectCard(event.target.value)}>
                <option value="">{fa ? 'انتخاب کارت' : 'Select card'}</option>
                {config.cards.map(card => <option key={card.id} value={card.id}>{card.name} · ••{card.suffix}</option>)}
              </select>
            </label>
            <label className="form-field">{fa ? 'شناسه برنامهٔ اعلان' : 'Notification source package'}
              <input dir="ltr" value={packageName} onChange={event => setPackageName(event.target.value)} maxLength={200} required/>
            </label>
            <label className="form-field">{fa ? 'عنوان دقیق اعلان' : 'Exact notification title'}
              <input value={title} onChange={event => setTitle(event.target.value)} maxLength={100} required/>
            </label>
          </>}
          <button className="btn primary" type="submit" disabled={busy || (role === 'review' && !reviewer)}><KeyRound size={16}/>{fa ? 'تولید توکن' : 'Generate token'}</button>
        </form>
        {token && <div className="form-grid">
          <label className="form-field">{fa ? 'توکن را در اپ وارد کنید. اعتبار 10 دقیقه.' : 'Paste this token in the app within 10 minutes.'}
            <input dir="ltr" readOnly value={token} onFocus={event => event.currentTarget.select()} autoComplete="off"/>
          </label>
          <button className="btn" type="button" onClick={async () => {
            try { await navigator.clipboard.writeText(token); setCopied(true); }
            catch {setError(fa ? 'توکن را از کادر کپی کنید.' : 'Copy the token from the field.');}
          }}><Copy size={16}/>{copied ? (fa ? 'کپی شد' : 'Copied') : (fa ? 'کپی توکن' : 'Copy token')}</button>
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
