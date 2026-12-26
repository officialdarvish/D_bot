'use client';

import {submitForm} from '@/lib/api';

export function reviewerId(ids: number[] = [], selected = '', owner?: number|null) {
  if (selected) return ids.some(id => String(id) === selected) ? selected : '';
  if (owner !== undefined) return owner && ids.includes(owner) ? String(owner) : '';
  return ids.length === 1 ? String(ids[0]) : '';
}

export function ReviewerField({ids, value, busy, fa, onChange, names, owners}: {
  names?:Record<string,string>; owners?:number[]; ids:number[]; value:string; busy:boolean; fa:boolean; onChange:(value:string)=>void;
}) {
  if (!ids.length) return <p role="status">{fa ? 'برای ساخت لینک، ابتدا مدیر بررسی رسید را در پنل تعریف کنید.' : 'Configure a receipt reviewer to create an APK link.'}</p>;
  return <label className="form-field">{fa ? 'مدیر بررسی رسید در اپ' : 'APK reviewer'}
    <select required disabled={busy} value={value} onChange={event=>onChange(event.target.value)}>
      <option value="">{fa ? 'انتخاب مدیر' : 'Select reviewer'}</option>
      {ids.map(id=><option key={id} value={id}>{names?.[String(id)]} {owners?(owners.includes(id)?(fa?'مالک':'Owner'):(fa?'مدیر فروش':'Seller')):''} {id}</option>)}
    </select>
  </label>;
}

export async function reviewerLink(actor:string, fa:boolean, deadline?:(time:number)=>void):Promise<string> {
  const start=Date.now();
  const result=await submitForm('/admin/api/v2/receipt-app/tokens',{role:'review',reviewer_id:actor});
  const link=result.token;
  // Only surface the panel's own HTTPS pairing URL. Never echo malformed responses.
  let url:URL | undefined;
  try { if (typeof link==='string') url=new URL(link); } catch { /* reject below */ }
  if (!url || url.protocol!=='https:' || url.origin!==window.location.origin ||
      url.username || url.password || url.search || url.pathname!=='/api/receipts/v1/pair' ||
      !/^#[A-Za-z0-9_-]{32}$/.test(url.hash)) {
    throw new Error(fa ? 'لینک اتصال پنل معتبر نیست.' : 'Invalid panel pairing link.');
  }
  deadline?.(start+1000*Math.min(600,Math.max(0,Number(result.expires_seconds??600)||0)));
  return link;
}
