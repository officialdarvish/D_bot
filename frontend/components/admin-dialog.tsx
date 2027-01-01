'use client';
import {useState,useEffect,useRef,type ReactNode} from 'react';

import {createPortal} from 'react-dom';
import {Info,Trash2,X} from 'lucide-react';

/** Keep focus and scrolling inside admin dialogs; restore both on close. */
export function AdminDialog({label,onClose,children,busy=false}:{label:string;onClose:()=>void;children:ReactNode;busy?:boolean}) {
 const root=useRef<HTMLDivElement>(null),close=useRef(onClose),pending=useRef(busy);
 close.current=onClose;pending.current=busy;
 useEffect(()=>{
  const token=Symbol();layers.push(token);
  const previous=document.activeElement as HTMLElement|null;
  if(layers.length===1)overflow=document.body.style.overflow;
  document.body.style.overflow='hidden';
  const dialog=root.current;
  const controls=()=>Array.from(dialog?.querySelectorAll<HTMLElement>('button:not(:disabled),a[href],input:not(:disabled):not([type="hidden"]),select:not(:disabled),textarea:not(:disabled),[tabindex="0"]')||[]).filter(n=>n.getClientRects().length>0);
  const frame=requestAnimationFrame(()=>(dialog?.querySelector<HTMLElement>('input:not([type="hidden"]):not(:disabled),select:not(:disabled),textarea:not(:disabled)')||controls()[0]||dialog)?.focus());
  const dismiss=()=>{
   if(pending.current)return;
   if(!dialog?.animate||window.matchMedia('(prefers-reduced-motion: reduce)').matches)return close.current();
   const fade=dialog.animate([{opacity:1},{opacity:0}],{duration:120,easing:'ease-in'});
   fade.onfinish=()=>{if(layers.at(-1)===token&&!pending.current)close.current()};
  };
  const onKey=(e:KeyboardEvent)=>{
   if(layers.at(-1)!==token)return;
   if(e.key==='Escape'){
    if(e.target instanceof Element&&window.CSS?.supports('selector(:open)')&&e.target.closest('select:open'))return;
    e.preventDefault();e.stopPropagation();dismiss();return;
   }
   if(e.key!=='Tab')return;
   const nodes=controls(),first=nodes[0],last=nodes[nodes.length-1];
   if(!first){e.preventDefault();dialog?.focus();return;}
   if(!dialog?.contains(document.activeElement)||(e.shiftKey&&document.activeElement===first)||(!e.shiftKey&&document.activeElement===last)){e.preventDefault();(e.shiftKey?last:first).focus();}
  };
  document.addEventListener('keydown',onKey,true);
  return()=>{layers.splice(layers.indexOf(token),1);cancelAnimationFrame(frame);document.removeEventListener('keydown',onKey,true);if(!layers.length)document.body.style.overflow=overflow;if(previous?.isConnected)previous.focus();};
 },[]);
 return <div ref={root} className="modal-backdrop" aria-busy={busy} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1}>{children}</div>;
}

const layers:symbol[]=[];
let overflow='';
type Options={code?:string;phrase?:string;capture?:(v:string)=>void;execute?:()=>Promise<void>};
type Question=Options & {message:string;resolve:(result:boolean)=>void};
let ask:((question:Question)=>void)|undefined;

export function confirmAction(message:string,options:Options={}):Promise<boolean>{
 return new Promise(resolve=>ask?ask({message,resolve,...options}):resolve(false));
}

export function ConfirmationHost(){
 const [item,set]=useState<Question>();
 const [busy,lock]=useState(false),[error,fail]=useState(''),[value,type]=useState('');
 const current=useRef<Question|undefined>(undefined);
 useEffect(()=>{
  ask=q=>{if(current.current)return q.resolve(false);current.current=q;set(q);fail('');type('')};
  return ()=>{ask=undefined;current.current?.resolve(false);current.current=undefined};
 },[]);
 if(!item)return null;
 const fa=document.documentElement.lang==='fa';
 const cancel=fa?'انصراف':'Cancel';
 const title=item.code?(fa?'حذف کد تخفیف':'Delete discount code'):(fa?'تأیید عملیات':'Confirm action');
 function finish(ok=false){current.current=undefined;set(undefined);item?.resolve(ok)}
 async function accept(){
  if(!item||busy||item.phrase&&value!==item.phrase)return;
  lock(true);fail('');
  try{item.capture?.(value);await item.execute?.();finish(true)}
  catch(e){fail(e instanceof Error?e.message:String(e))}
  finally{lock(false)}
 }
 return createPortal(<AdminDialog label={title} busy={busy} onClose={()=>finish()}>
  <section className="modal-card decision" dir={fa?'rtl':'ltr'} data-no-i18n="true">
   <header className="panel-head"><h2>{item.code&&<Trash2 size={18}/>} {title}</h2>
   <button className="btn icon" disabled={busy} aria-label={cancel} onClick={()=>finish()}><X size={18}/></button></header>
   {item.code&&<bdi>{item.code}</bdi>}<p>{item.message}</p>
   {item.phrase&&<input aria-label={item.phrase} autoComplete="off" dir="ltr" value={value} onChange={e=>type(e.target.value)}/>}
   {error&&<p role="alert">{error}</p>}
   <footer className="card-actions"><button className="btn" disabled={busy} onClick={()=>finish()}>{cancel}</button>
   <button className={item.code||item.phrase?'btn danger':'btn primary'} disabled={busy||!!item.phrase&&item.phrase!==value} onClick={accept}>{busy?'…':item.code?(fa?'حذف':'Delete'):(fa?'تأیید':'Confirm')}</button></footer>
  </section>
 </AdminDialog>,document.body)
}

export function InfoButton({title,children}:{title:string;children:ReactNode}){
 const [visible,set]=useState(false);
 return <><button type="button" className="btn outline" aria-haspopup="dialog" onClick={()=>set(true)}><Info size={16}/> INFO</button>
 {visible&&createPortal(<AdminDialog label={title} onClose={()=>set(false)}>
 <section className="modal-card decision"><header className="panel-head"><h2>{title}</h2>
 <button type="button" className="btn icon" aria-label={document.documentElement.lang==='fa'?'بستن':'Close'} onClick={()=>set(false)}><X size={18}/></button></header>
 {children}</section></AdminDialog>,document.body)}</>
}
