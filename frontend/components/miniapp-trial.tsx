'use client';
import { useMiniAppCopy } from '@/lib/miniapp-copy';
import {useCallback,useEffect,useRef,useState} from 'react';
import './miniapp-trial.css';
import {ArrowRight,Gift,RefreshCw,ChevronLeft,Layers3,FlaskConical,Folder} from 'lucide-react';
import {errorMessage} from '@/lib/error-message';
import {canRequestTrial,trialServices,type TrialInfo,type TrialOperation} from '@/lib/miniapp-trial-state';

type API=<T,>(path:string,body?:unknown)=>Promise<T>;
export function MiniAppTrial({api,onBack,onService,onCompleted,refreshKey=0}:{api:API;onBack:()=>void;onService:(s:any)=>void;onCompleted?:()=>void;refreshKey?:number}){
 const copy = useMiniAppCopy();
 const [kind,setKind]=useState('');
 const [info,setInfo]=useState<TrialInfo|null>(null),[op,setOp]=useState<TrialOperation|null>(null);
 const [error,setError]=useState(''),[busy,setBusy]=useState(false);
 const key=useRef(''),requesting=useRef(false),version=useRef(0),mounted=useRef(true),completed=useRef(0),onCompletedRef=useRef(onCompleted);
 onCompletedRef.current=onCompleted;
 const running=op?.status==='queued'||op?.status==='processing';
 const selected=info?.types.find(t=>t.id===kind);
 const back=useCallback(()=>{
   if(selected&&!busy&&!running&&canRequestTrial(info,op)){setKind('');key.current='';setError('');}
   else onBack();
 },[selected,busy,running,info,op,onBack]);
 useEffect(()=>{
   window.addEventListener('dbot:trial-back',back);
   return ()=>window.removeEventListener('dbot:trial-back',back);
 },[back]);
 const load=useCallback(async()=>{
  const current=++version.current;
  try{
   const result=await api<TrialInfo>('/trial');
   if(!mounted.current||current!==version.current)return;
   setInfo(result);setOp(result.operation);setError('');
  }catch(e){if(mounted.current&&current===version.current){setInfo(null);setError(errorMessage(e,copy('trial.text.88809848e5'),'fa'));}}
 },[api]);
 useEffect(()=>{mounted.current=true;void load();return()=>{mounted.current=false;version.current++;}},[load,refreshKey]);
 useEffect(()=>{
  const refresh=()=>{if(document.visibilityState==='visible'&&!requesting.current)void load();};
  document.addEventListener('visibilitychange',refresh);
  const timer=setInterval(()=>{if(!running)refresh();},15000);
  return()=>{document.removeEventListener('visibilitychange',refresh);clearInterval(timer);};
 },[load,running]);
 useEffect(()=>{
  if(!running||!op)return;
  let live=true,inFlight=false;
  const timer=setInterval(async()=>{
   if(inFlight||document.visibilityState==='hidden')return;
   inFlight=true;
   const current=++version.current;
   try{
    const result=await api<TrialOperation>('/operations/'+op.id);
    if(!live||!mounted.current||current!==version.current)return;
    setOp(result);setError('');
   }catch(e){if(live&&mounted.current&&current===version.current)setError(errorMessage(e,copy('trial.text.88809848e5'),'fa'));}
   finally{inFlight=false;}
  },2000);
  return()=>{live=false;clearInterval(timer);};
 },[api,op?.id,running]);
 useEffect(()=>{
  if(!op||!['done','failed'].includes(op.status)||completed.current===op.id)return;
  completed.current=op.id;key.current='';
  void load();
  if(op.status==='done')onCompletedRef.current?.();
 },[op?.id,op?.status,load]);
 async function request(categoryId?:number){
  const checking=categoryId===undefined;
  if(requesting.current||running||!info)return;
  if(checking?!op?.result.review:!selected||!canRequestTrial(info,op))return;
  requesting.current=true;setBusy(true);setError('');
  const current=++version.current;
  const route=`${info.generation}/${selected?.id}/${categoryId}`;
  try{
   if(!key.current.startsWith(route+':'))key.current=route+':'+crypto.randomUUID();
   const result=checking?
    await api<TrialOperation>('/trial/'+op!.id+'/check',{}):
    await api<TrialOperation>('/trial',{key:key.current.split(':')[1],service_type:selected!.id,category_id:categoryId,generation:info.generation});
   if(mounted.current&&current===version.current){completed.current=0;setOp(result);}
  }catch(e){
   if(mounted.current&&current===version.current){
    await load();
    if(mounted.current)setError(errorMessage(e,copy('trial.text.61e3ae3083'),'fa'));
   }
  }finally{requesting.current=false;if(mounted.current)setBusy(false);}
 }
 const services=trialServices(info,op);
 const choose=info&&canRequestTrial(info,op);
 return <section className="ma-card ma-trial" dir="rtl">
  <button className="ma-text" onClick={back}><ArrowRight size={17}/>{copy('trial.button.back')}</button>
  <div className="ma-trial-head"><FlaskConical size={26}/><div>
   <h1>{copy('trial.text.trial')}</h1>
   {info&&<small>{info.volume_gb.toLocaleString('fa-IR')} {copy('trial.text.21f6e6a1ec')} {info.duration_days.toLocaleString('fa-IR')} {copy('trial.text.days')}</small>}
  </div></div>
  {error&&<div role="alert" className="ma-error">{error}<button className="ma-text" disabled={busy} onClick={()=>void load()}>{copy('trial.button.a20e1822c1')}</button></div>}
  {running||busy?<p role="status"><RefreshCw className="ma-spin" size={18}/>{copy(op?.result.review?'trial.text.review':'trial.text.ca7830eb60')}</p>:<>
   {op?.result.review&&<><p role="status">{copy('trial.text.review')}</p><button className="ma-secondary" onClick={()=>void request()}><RefreshCw size={17}/>{copy('trial.button.a20e1822c1')}</button></>}
   {op?.status==='failed'&&!op.result.review&&<p role="alert" className="ma-error">{copy('trial.text.failed',undefined,op.result.message)}</p>}
   {op?.status==='done'&&services.length>0&&<p role="status">{copy('trial.text.ready')}</p>}
   {info?.used&&!op?.result.review&&(!services.length||op?.status!=='done')&&<p>{copy('trial.text.2957d8f92b')}{services.length?copy('trial.text.90ead8e7c6'):''}</p>}
   {services.map(service=><button key={service.id} className="ma-secondary" onClick={()=>onService({...service,source:'trial',source_label:copy('trial.text.default_service_name'),checkout_delivery:true})}>
     <Gift size={18}/><bdi>{service.username}</bdi> {copy('trial.button.e6c3bbdc76')}</button>)}
   {choose&&<div className="ma-trial-choices">
     {selected&&<bdi>{selected.name}</bdi>}
     <p aria-live="polite">{copy(selected?'trial.text.choose_category':'trial.text.choose_type')}</p>
     {selected?selected.categories.map(c=><button className="ma-secondary" key={c.id} onClick={()=>void request(c.id)}>
       <Folder size={18}/><bdi>{c.name}</bdi><ChevronLeft size={17}/></button>):
      info.types.map(item=><button className="ma-secondary" key={item.id} onClick={()=>{setKind(item.id);setError('');}}>
       <Layers3 size={18}/><bdi>{item.name}</bdi><ChevronLeft size={17}/></button>)}
     <small className="ma-muted">{copy('trial.text.536f88c519')}</small>
   </div>}
   {info&&!info.used&&!info.types.length&&<p className="ma-muted">{copy('trial.text.empty')}</p>}
   {!info&&!error&&<p>{copy('trial.text.4711825cc9')}</p>}
  </>}
 </section>;
}
