'use client';

import {useEffect, useState} from 'react';
import {createPortal} from 'react-dom';
import {Search, X} from 'lucide-react';
import {AdminDialog} from '@/components/admin-dialog';
import {fetchJson} from '@/lib/api';
import {toman} from '@/lib/format';
import {useUiLanguage} from '@/lib/ui-language';

const states = {
  approved: ['Approved', 'تأییدشده'],
  pending: ['In review', 'در انتظار بررسی'],
  awaiting_receipt: ['Awaiting receipt', 'در انتظار رسید'],
  rejected: ['Rejected', 'ردشده'],
  cancelled: ['Cancelled', 'لغوشده'],
  failed: ['Failed', 'ناموفق'],
  unknown: ['Unverified', 'نامشخص'],
};
const kinds = {
  buy: ['Purchase', 'خرید'], renew: ['Renewal', 'تمدید'],
  reseller: ['Reseller', 'نمایندگی'], unknown: ['Unknown', 'نامشخص'],
};
type Event = {
  full_name: string | null;
  username: string | null;
  telegram_id: number | null;
  used_at: string;
  user_uses: number;
  kind: keyof typeof kinds;
  status: keyof typeof states;
  order_id: number | null;
  amount_irt: number | null;
};
type History = {
  items: Event[];
  page: number;
  page_size: number;
  total: number;
  timezone: string;
  unique_users: number;
  confirmed_uses: number;
  pending: number;
  remaining: number | null;
  unknown: number;
  untracked: number;
};

export function DiscountHistory({discount, onClose, onAuthRequired}: {
  discount: {id: number; code: string};
  onClose: () => void;
  onAuthRequired: (value: boolean) => void;
}) {
  const fa = useUiLanguage().language === 'fa';
  const lang = fa ? 1 : 0;
  const title = fa ? 'تاریخچه استفاده' : 'Usage History';
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [history, setHistory] = useState<History>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError('');
    const params = new URLSearchParams({page: String(page), q: query.trim(), status});
    const timer = window.setTimeout(async () => {
      try {
        const data = await fetchJson<History>('/admin/api/v2/discounts/' + discount.id + '/history?' + params, controller.signal);
        if (!controller.signal.aborted) setHistory(data);
      } catch (err) {
        if (controller.signal.aborted) return;
        const message = (err as Error).message;
        if (message === 'AUTH_REQUIRED') onAuthRequired(true);
        setError(message);
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    }, query ? 250 : 0);
    return () => {controller.abort(); window.clearTimeout(timer);};
  }, [discount.id, page, query, status, onAuthRequired]);

  const pages = history ? Math.ceil(history.total / history.page_size) : 0;
  const searchLabel = fa ? 'نام، یوزرنیم، آیدی یا شماره سفارش' : 'Name, Telegram handle, ID or order';
  return createPortal(<AdminDialog label={title} onClose={onClose}>
    <section className="modal-card discount-history" dir={fa ? 'rtl' : 'ltr'} data-no-i18n="true">
      <div className="modal-head">
        <h2>{title} · <bdi>{discount.code}</bdi></h2>
        <button type="button" className="icon-btn" onClick={onClose} aria-label={fa ? 'بستن' : 'Close'}><X size={18}/></button>
      </div>
      {history && <>
        <div className="discount-stats">
          <div>{fa ? 'کاربران تأییدشده' : 'Unique approved users'}<b>{history.unique_users}</b></div>
          <div>{fa ? 'مصرف تأییدشده' : 'Approved uses'}<b>{history.confirmed_uses}</b></div>
          <div>{fa ? 'در انتظار' : 'Pending'}<b>{history.pending}</b></div>
          <div>{fa ? 'ظرفیت باقی‌مانده' : 'Remaining'}<b>{history.remaining ?? (fa ? 'نامحدود' : 'Unlimited')}</b></div>
        </div>
        {(history.unknown > 0 || history.untracked > 0) && <p className="muted">
          {fa ? 'وضعیت نامشخص' : 'Unverified records'} {history.unknown} · {fa ? 'مصرف بدون جزئیات' : 'Uses without records'} {history.untracked}
        </p>}
      </>}
      <div className="discount-filters">
        <label className="inline-input"><Search size={16}/><input type="search" maxLength={128}
          aria-label={searchLabel} placeholder={searchLabel} value={query} onChange={event => {
            setQuery(event.target.value); setPage(1);
          }}/></label>
        <label className="form-field"><select aria-label={fa ? 'وضعیت سفارش' : 'Order status'} value={status} onChange={event => {
          setStatus(event.target.value); setPage(1);
        }}>
          <option value="">{fa ? 'همه وضعیت‌ها' : 'All statuses'}</option>
          {Object.entries(states).map(([key, value]) => <option key={key} value={key}>{value[lang]}</option>)}
        </select></label>
      </div>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">{fa ? 'در حال دریافت…' : 'Loading…'}</p>}
      {!busy && !error && history && <>
        <p className="muted">{history.total} {fa ? 'رکورد' : 'records'} · <bdi>{history.timezone}</bdi></p>
        {!history.items.length && <p>{fa ? 'سابقه‌ای پیدا نشد.' : 'No records found.'}</p>}
        <div className="discount-rows">
          {history.items.map((row, index) => <article key={index}>
            <div>
              <strong><bdi>{row.full_name || '—'}</bdi></strong>
              <small dir="ltr">{row.username ? '@' + row.username : '—'} · {row.telegram_id ?? '—'}</small>
            </div>
            <div>{kinds[row.kind][lang]} <bdi>{row.order_id == null ? '—' : '#' + row.order_id}</bdi>
              <small>{row.amount_irt == null ? '—' : toman(row.amount_irt)}</small>
            </div>
            <div><time dir="ltr" dateTime={row.used_at}>{row.used_at.slice(0, 19).replace('T', ' ')}</time>
              <small>{fa ? 'مصرف تأییدشده کاربر' : 'User approved uses'} · {row.user_uses}</small>
            </div>
            <span className={'badge ' + (row.status === 'approved' ? 'green' :
              ['rejected','cancelled','failed'].includes(row.status) ? 'red' : 'purple')}>
              {states[row.status][lang]}
            </span>
          </article>)}
        </div>
        {pages > 1 && <div className="pagination-card">
          <button className="btn" disabled={page === 1} onClick={() => setPage(page - 1)}>{fa ? 'قبلی' : 'Previous'}</button>
          <bdi>{page} / {pages}</bdi>
          <button className="btn" disabled={page >= pages} onClick={() => setPage(page + 1)}>{fa ? 'بعدی' : 'Next'}</button>
        </div>}
      </>}
    </section>
  </AdminDialog>, document.querySelector('.shell') ?? document.body);
}
