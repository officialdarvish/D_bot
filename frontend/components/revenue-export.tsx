'use client';
import {useState} from 'react';
import {Download} from 'lucide-react';
import {publicWebPath} from '../lib/web-path';

export function RevenueExport({cycleStart, language}: {cycleStart?: string; language: 'en' | 'fa'}) {
  const fa = language === 'fa';
  const t = (en: string, persian: string) => fa ? persian : en;
  const today = new Date().toISOString().slice(0, 10);
  const [start, setStart] = useState(cycleStart?.slice(0, 10) || today);
  const [end, setEnd] = useState(today);
  const valid = !!start && !!end && start <= end;
  const path = publicWebPath('/admin/orders-report/pdf');
  return <div className="revenue-export" data-no-i18n="true" dir={fa ? 'rtl' : 'ltr'}>
    <a className="btn" href={path + '?all=1'}><Download size={15} />{t('Export All History', 'خروجی کل سابقه')}</a>
    <form className="revenue-export-dates" action={path} method="get" onSubmit={(event) => {
      if (!valid) event.preventDefault();
    }}>
      <label className="form-field">{t('Start date (UTC)', 'تاریخ شروع (UTC)')}<input type="date" name="start_date" required value={start} onChange={(event) => setStart(event.target.value)} dir="ltr" /></label>
      <label className="form-field">{t('End date (UTC)', 'تاریخ پایان (UTC)')}<input type="date" name="end_date" required value={end} onChange={(event) => setEnd(event.target.value)} dir="ltr" /></label>
      <button className="btn" type="submit" disabled={!valid}><Download size={15} />{t('Export Selected Dates', 'خروجی بازه انتخابی')}</button>
      {!valid && <span className="muted" role="status">{t('Choose a valid date range.', 'یک بازه تاریخی معتبر انتخاب کنید.')}</span>}
    </form>
  </div>;
}
