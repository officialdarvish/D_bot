'use client';
import {confirmAction} from '@/components/admin-dialog';
import {useEffect, useState} from 'react';
import {Activity, CheckCircle2, Download, RefreshCw, Save, Search} from 'lucide-react';
import {fetchJson, submitForm} from '@/lib/api';
import {publicWebPath} from '@/lib/web-path';
import {useSettingsLanguage} from '@/lib/settings-language';
import {ErrorLogSettings} from './error-log-settings';
import styles from './incident-center.module.css';

type Props={emblem?:React.ReactNode;reloadKey:number; show:(text:string,good?:boolean)=>void; setAuthRequired:(value:boolean)=>void};
type Row={ref:string;code:number;level:number;title:string;ids:string;created:string;updated:string;resolved?:string;delivery:string;count:number;attempts?:number;due?:string;same_route:boolean};
type Policy={days:number;level:number;hour:number};
type Result={items:Row[];total:number;open:Record<number,number>;closed:number;local_pending:number;timezone:string;policy:Policy};
const base='/admin/api/v2/incidents';
const tones=['var(--green)','var(--red)','var(--yellow)','var(--focus)'];

export function IncidentCenter(props:Props){
 const {reloadKey,show,setAuthRequired}=props;
 const {s,language,failure}=useSettingsLanguage();
 const fa=language==='fa';
 const [data,setData]=useState<Result>(),[policy,setPolicy]=useState<Policy>();
 const [filter,setFilter]=useState({q:'',status:'all',level:'0',day:''});
 const [page,setPage]=useState(1),[refresh,setRefresh]=useState(0);
 const [busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[error,setError]=useState('');
 const levels=[s('Closed','بسته‌شده'),s('Critical','بحرانی'),s('Important','مهم'),s('Warning','هشدار')];
 const states:Record<string,string>={pending:s('Queued','در صف'),sent:s('File sent','فایل ارسال شد'),filtered:s('Filtered','خارج از سطح ارسال'),off:s('Disabled','غیرفعال'),failed:s('Failed','ناموفق'),overflow:s('Queue full','صف پر است')};
 const date=(iso:string)=>new Date(iso).toLocaleString(fa?'fa-IR':'en-GB',{timeZone:data?.timezone,dateStyle:'short',timeStyle:'short'});
 function change(name:string,value:string){setFilter(prev=>({...prev,[name]:value}));setPage(1)}
 useEffect(()=>{
   const c=new AbortController();
   setLoading(true);
   const id=setTimeout(()=>{fetchJson<Result>(base+'?'+new URLSearchParams({...filter,page:String(page)}),c.signal)
      .then(result=>{if(c.signal.aborted)return;setData(result);setPolicy(p=>p??result.policy);setError('')})
      .catch(e=>{if(!c.signal.aborted){if(e.message==='AUTH_REQUIRED')setAuthRequired(true);setError(e.message)}})
      .finally(()=>{if(!c.signal.aborted)setLoading(false)})},240);
   return ()=>{clearTimeout(id);c.abort()};
 },[reloadKey,refresh,filter,page,setAuthRequired]);
 async function act(action:string,body:Record<string,number>={}){
   setBusy(true);
   try{await submitForm(base+'/'+action,body);show(action.endsWith('retry')?s('Scheduled for the next queue check.','در بررسی بعدی صف، ارسال فایل دوباره امتحان می‌شود.'):s('Saved.','ذخیره شد.'),true);setRefresh(r=>r+1)}
   catch(e){if(e instanceof Error&&e.message==='AUTH_REQUIRED')setAuthRequired(true);show(failure(e),false)}
   finally{setBusy(false)}
 }
 const counts=[data?.closed??0,...[1,2,3].map(n=>data?.open[n]??0)];
 return <div className={styles.center} dir={fa?'rtl':'ltr'} data-no-i18n="true">
   <section className="panel">
    <div className="panel-head"><h2 className="row-left">{props.emblem??<Activity size={19}/>}{s('Incident history','تاریخچه رخدادها')}</h2>
      <span className="muted">{s('Local queue','صف محلی')} {data?.local_pending??'—'} · {data?.timezone}</span></div>
    <div className={styles.summary}>{[1,2,3,0].map(i=><button type="button" key={i} onClick={()=>{setFilter({q:'',level:String(i),day:'',status:i?'open':'resolved'});setPage(1)}}>
     <span>{levels[i]} {i?s('· open','· باز'):''}</span><b>{data?counts[i]:'—'}</b>
     <i style={{width:100*counts[i]/Math.max(...counts,1)+'%',background:tones[i]}}/>
    </button>)}</div>
    <div className={styles.filters}>
     <label className="form-field"><span><Search size={14}/> {s('Code, incident, order, user or server','کد خطا، شناسه رخداد، سفارش، کاربر یا سرور')}</span>
       <input value={filter.q} maxLength={80} onChange={e=>change('q',e.target.value)} placeholder="DB-4002 / INC-… / #18452"/></label>
     <label className="form-field"><span>{s('Status','وضعیت')}</span><select value={filter.status} onChange={e=>change('status',e.target.value)}>
       <option value="all">{s('All','همه')}</option><option value="open">{s('Open','باز')}</option><option value="resolved">{levels[0]}</option><option value="pending">{states.pending}</option><option value="failed">{states.failed}</option></select></label>
     <label className="form-field"><span>{s('Severity','اهمیت')}</span><select value={filter.level} onChange={e=>change('level',e.target.value)}>
       <option value="0">{s('All','همه')}</option>{[1,2,3].map(n=><option key={n} value={n}>{levels[n]}</option>)}</select></label>
     <label className="form-field"><span>{s('Date','تاریخ میلادی')}</span><input type="date" value={filter.day} onChange={e=>change('day',e.target.value)}/></label>
    </div>
    {error?<p role="alert">{failure(error)}</p>:loading?<p role="status">{s('Loading…','در حال بارگذاری…')}</p>:!data?.items.length?<p>{s('No matching incidents.','رخدادی با این مشخصات پیدا نشد.')}</p>:
    data.items.map(row=><article key={row.ref} className={styles.row} style={{borderInlineStartColor:tones[row.resolved?0:row.level]}}>
      <div><strong>{row.title}</strong> · {levels[row.level]} · {row.resolved?levels[0]:s('Open','باز')}
        <div><bdi dir="ltr">DB-{row.code} · INC-{row.ref}</bdi> · {s('Occurrences','تکرار')} {row.count}</div>
        {row.ids&&<small dir="ltr">{row.ids}</small>}
      </div>
      <div><span>{date(row.created)}</span>{row.resolved&&<div>{levels[0]} {date(row.resolved)}</div>}
      <div>{states[row.delivery]}{row.due&&<div>{row.same_route?s('Next check','نوبت بررسی')+' '+date(row.due):s('Original destination changed','مقصد اولیه تغییر کرده است')} · {s('Retries','تلاش مجدد')} {row.attempts}</div>}</div></div>
      <div className="card-actions">
       <a className="btn" href={publicWebPath(base+'/'+row.ref+'/file')} download><Download size={15}/>{s('File','فایل')}</a>
       {row.due&&row.same_route&&<button className="btn" disabled={busy||Date.now()-Date.parse(row.created)<30000} onClick={()=>void act(row.ref+'/retry')}><RefreshCw size={15}/>{s('Retry file','تلاش مجدد ارسال فایل')}</button>}
       {!row.resolved&&<button className="btn" disabled={busy} onClick={async()=>{if(await confirmAction(s('Close the incident? This does not change the order or repeat any operation.','رفع خطا ثبت شود؟ وضعیت سفارش عوض نمی‌شود و عملیات تکرار نخواهد شد.')))void act(row.ref+'/resolve')}}><CheckCircle2 size={15}/>{s('Resolve','ثبت رفع خطا')}</button>}
      </div>
    </article>)}
    <div className="card-actions">
      <button className="btn" disabled={page<=1||loading} onClick={()=>setPage(page-1)}>{s('Previous','قبلی')}</button>
      <span>{page} / {Math.max(1,Math.ceil((data?.total||0)/25))}</span>
      <button className="btn" disabled={page*25>=(data?.total||0)||loading} onClick={()=>setPage(page+1)}>{s('Next','بعدی')}</button>
    </div>
   </section>
   {policy&&<form className="panel" onSubmit={e=>{e.preventDefault();void act('policy',{...policy})}}>
    <h2>{s('Delivery policy','تنظیمات گزارش‌ها')}</h2>
    <p className="muted">{s('Retention applies to new reports. The daily summary covers the preceding 24 hours.','مدت نگهداری برای گزارش‌های جدید اعمال می‌شود. گزارش روزانه مربوط به ۲۴ ساعت اخیر است.')}</p>
    <div className="form-grid">
      <label className="form-field"><span>{s('Keep for (days)','مدت نگهداری به روز')}</span><input type="number" required min={1} max={30} value={policy.days||''} onChange={e=>setPolicy({...policy,days:Number(e.target.value)})}/></label>
      <label className="form-field"><span>{s('Send files for','ارسال فایل به تلگرام')}</span><select value={policy.level} onChange={e=>setPolicy({...policy,level:Number(e.target.value)})}><option value={1}>{levels[1]}</option><option value={2}>{levels[1]} + {levels[2]}</option><option value={3}>{s('All levels','همه سطوح')}</option></select></label>
      <label className="form-field"><span>{s('Daily summary','گزارش روزانه')} · {data?.timezone}</span><select value={policy.hour} onChange={e=>setPolicy({...policy,hour:Number(e.target.value)})}><option value={-1}>{states.off}</option>{Array.from({length:24},(_,n)=><option key={n} value={n}>{String(n).padStart(2,'0')}:00</option>)}</select></label>
    </div>
    <button className="btn primary" disabled={busy}><Save size={15}/>{s('Save policy','ذخیره تنظیمات گزارش')}</button>
   </form>}
   <ErrorLogSettings {...props} reloadKey={reloadKey+refresh}/>
 </div>
}
