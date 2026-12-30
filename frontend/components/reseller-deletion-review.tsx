'use client';
import {useState} from 'react';
import {submitForm} from '@/lib/api';
import {useUiLanguage} from '@/lib/ui-language';

export type ResellerDeletionReviewItem = {
 id:number;service_id:number;username:string;server_id:number|null;
 last_confirmed_used_bytes:string;state:'pending'|'review';panel_status:string;
};

export function ResellerDeletionReview({rid,items,onChanged,onAuthRequired}:{
 rid:number;items:ResellerDeletionReviewItem[];onChanged:()=>Promise<void>;onAuthRequired:()=>void;
}){
 const {language}=useUiLanguage();const fa=language==='fa';const t=(en:string,per:string)=>fa?per:en;
 const [chosen,setChosen]=useState<number|null>(null);
 const [used,setUsed]=useState('');const [note,setNote]=useState('');const [verified,setVerified]=useState(false);
 const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [result,setResult]=useState('');
 if(!items.length&&!result)return null;
 const current=items.find(item=>item.id===chosen);
 async function settle(e:React.FormEvent<HTMLFormElement>){
  e.preventDefault();if(!current||busy||!verified||!/^[0-9]{1,19}$/.test(used)||note.trim().length<8)return;
  setBusy(true);setError('');setResult('');
  try{
   const response=await submitForm('/admin/resellers/'+rid+'/deletions/'+current.id+'/settle',{
    final_used_bytes:used,verification_reference:note,verified_all_nodes:'1'});
   setResult(response.already_settled?t('Already settled; nothing was credited again.','قبلاً تسویه شده؛ اعتبار دوباره اضافه نشد.'):t('Deletion settlement recorded.','تسویه حذف ثبت شد.'));
   setChosen(null);await onChanged();
  }catch(err){const message=err instanceof Error?err.message:String(err);if(message==='AUTH_REQUIRED')onAuthRequired();else setError(message);}
  finally{setBusy(false);}
 }
 return <section className="card" dir={fa?'rtl':'ltr'} data-no-i18n="true">
  <h3>{t('Unsettled reseller deletions','حذف‌های نمایندگی در انتظار تسویه')}</h3>
  <p>{t('A refund is never guessed. Use only a verified final cycle counter and confirm absence on the master and all relevant nodes. For PAYG the verified additional usage is billed, not refunded.','حجم برگشتی بر اساس حدس محاسبه نمی‌شود. مصرف قطعی دوره و نبود کانفیگ در پنل اصلی و تمام نودهای مرتبط را بررسی کنید. در PAYG مصرف جدید قطعی تسویه می‌شود، نه حجم برگشتی.')}</p>
  {result&&<p role="status">{result}</p>}
  {items.map(item=><div key={item.id} className="filterbar">
   <b dir="auto">{item.username||'#'+item.service_id}</b>
   <span dir="ltr">#{item.id}</span>
   <span className="badge">{item.state==='review'?t('Review required','نیازمند بررسی'):t('Pending','در انتظار')}</span>
   <button type="button" className="btn" disabled={busy} onClick={()=>{setChosen(item.id);setUsed('');setNote('');setVerified(false);setError('');setResult('');}}>
    {t('Review and settle','بررسی و تسویه')}
   </button>
  </div>)}
  {current&&<form onSubmit={settle}>
   <p>{t('Last confirmed cycle usage (bytes):','آخرین مصرف قطعی دوره (بایت):')} <b dir="ltr">{current.last_confirmed_used_bytes}</b></p>
   <label>{t('Verified final cycle usage in bytes','مصرف قطعی نهایی همین دوره به بایت')}
    <input required inputMode="numeric" pattern="[0-9]{1,19}" dir="ltr" value={used} onChange={e=>setUsed(e.target.value)}/>
   </label>
   <label>{t('Evidence reference or verification note (8–500 chars; no credentials)','شناسه مدرک یا توضیح بررسی (۸ تا ۵۰۰ حرف؛ بدون اطلاعات ورود)')}
    <textarea required minLength={8} maxLength={500} value={note} onChange={e=>setNote(e.target.value)}/>
   </label>
   <label className="checkline"><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)}/>{t('I verified final usage and absence on the original panel and every relevant node.','مصرف نهایی و نبود کانفیگ را در پنل اصلی و تمام نودهای مرتبط تأیید کردم.')}</label>
   {error&&<p role="alert">{error}</p>}
   <button type="submit" className="btn primary" disabled={busy||!verified||!/^[0-9]{1,19}$/.test(used)||note.trim().length<8}>{t('Confirm and settle once','تأیید و تسویه یک‌باره')}</button>
   <button type="button" className="btn" disabled={busy} onClick={()=>setChosen(null)}>{t('Cancel','انصراف')}</button>
  </form>}
 </section>
}
