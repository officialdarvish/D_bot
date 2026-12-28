'use client';
import { useMiniAppCopy, type MiniAppCopy } from '@/lib/miniapp-copy';
import {validateReceipt} from '@/lib/miniapp-http';
import {MiniAppPaymentCard} from './miniapp-payment-card';
import {useEffect,useState} from 'react';
import {ArrowRight,Check,ImagePlus,RefreshCw} from 'lucide-react';
type API=<T,>(path:string,body?:unknown)=>Promise<T>;
const labels = (copy: MiniAppCopy): Record<string, string> => ({
  volume: copy('reseller.text.labels_volume'),
  panel: copy('reseller.text.labels_panel'),
  payg: copy('reseller.text.labels_payg'),
});
const number=(n:number)=>new Intl.NumberFormat('fa-IR').format(n);
export function MiniAppResellerJoin({api,onBack,onDone}:{api:API;onBack:()=>void;onDone:()=>void}){
 const copy = useMiniAppCopy();
 const [catalog,setCatalog]=useState<any>(null),[kind,setKind]=useState(''),[mode,setMode]=useState(''),[server,setServer]=useState(''),[pkg,setPkg]=useState(''),[username,setUsername]=useState(''),[password,setPassword]=useState(''),[credentials,setCredentials]=useState(false),[quote,setQuote]=useState<any>(null),[order,setOrder]=useState<any>(null),[file,setFile]=useState<File|null>(null),[key]=useState(()=>crypto.randomUUID());
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{let live=true;api<any>('/reseller-join').then(r=>{if(live){setCatalog(r);if(r.order)setOrder(r.order)}}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[api]);
 useEffect(()=>{if(!order||!['pending','processing'].includes(order.status))return;let live=true,inFlight=false;const timer=setInterval(async()=>{if(inFlight||document.visibilityState==='hidden')return;inFlight=true;try{const r=await api<any>(`/reseller-join/${order.id}`);if(live)setOrder(r)}catch(e){if(live)setError((e as Error).message)}finally{inFlight=false}},3000);return()=>{live=false;clearInterval(timer)}},[api,order?.id,order?.status]);
 const request={key,kind,mode:kind==='panel'?mode:kind,server_id:Number(server),package_id:Number(pkg),username,password};
 async function validateCredentials(){if(busy)return;setBusy(true);setError('');try{await api('/reseller-join/credentials',request);setCredentials(true)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function preview(){if(busy)return;setBusy(true);setError('');try{setQuote(await api<any>('/reseller-join/quote',request))}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function purchase(){if(busy)return;setBusy(true);setError('');try{setOrder(await api<any>('/reseller-join',{...request,expected_amount:quote.amount}));setPassword('')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function upload(){if(!file||!order||busy)return;setBusy(true);setError('');try{validateReceipt(file);const form=new FormData();form.append('file',file);setOrder(await api<any>(`/reseller-join/${order.id}/receipt`,form));setFile(null)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function cancel(){setBusy(true);try{await api(`/reseller-join/${order.id}/cancel`,{});setOrder(null);setQuote(null);setKind('')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 function back(){if(order){onBack();return}if(quote){setQuote(null);return}if(kind){setKind('');setCredentials(false);setPassword('');setMode('');setServer('');setPkg('');return}onBack()}
 const [preferred, setPreferred] = useState('');
 const selected = catalog?.options?.includes(preferred) ? preferred : catalog?.options?.[0];
 const currentMode=kind==='panel'?mode:kind;
 return <section className="ma-reseller-join" data-stage={order ? 'receipt' : quote ? 'quote' : kind || 'choose'}><div className="ma-page-title"><button className="ma-icon" onClick={back} aria-label={copy('reseller.text.back')}><ArrowRight/></button><h1>{copy('reseller.text.reseller_request')}</h1></div><div className="ma-card ma-checkout">{error&&<p className="ma-error" role="alert">{error}</p>}
 {order?<><h2>{order.quote.title}</h2><p>{copy('reseller.text.0964f75bb5')} {number(order.id)}</p>{order.status==='waiting_receipt'?<><p>{copy('reseller.text.5d7a154ec5')} <b>{number(order.quote.amount)} {copy('reseller.text.306eba5069')}</b></p><MiniAppPaymentCard card={order.quote.card}/><label className="ma-upload"><ImagePlus/>{copy('reseller.text.79d04d97f3')}<input type="file" accept="image/*" onChange={e=>setFile(e.target.files?.[0]||null)}/>{file&&<small>{file.name}</small>}</label><button className="ma-primary" disabled={busy||!file} onClick={()=>void upload()}>{busy?copy('reseller.button.775273e443'):copy('reseller.button.5e78a22574')}</button><button className="ma-secondary" disabled={busy} onClick={()=>void cancel()}>{copy('reseller.button.48133f69ad')}</button></>:<><p className={order.status==='rejected'?'ma-rejected':'ma-order-status'} role="status">{order.message||({pending:copy('reseller.text.a3e8d9e184'),processing:copy('reseller.text.c647634c9e'),review:copy('reseller.text.49251ef0de'),done:copy('reseller.text.2f63b324ec')} as Record<string,string>)[order.status]||order.status}</p>{order.status==='done'&&<button className="ma-primary" onClick={onDone}><Check/>{copy('reseller.button.4125a5dbec')}</button>}</>}</>:quote?<><h2>{copy('reseller.text.fc427c1e80')}</h2><p>{quote.title} · {quote.server_name}</p><p>{copy('reseller.text.35065880f2')} {quote.mode==='volume'?copy('reseller.text.d745d5b8e0'):copy('reseller.text.15dacf05cc')}</p>{quote.kind==='panel'&&<p>{copy('reseller.text.3415881880')} {number(quote.setup_amount)} {copy('reseller.text.306eba5069')}</p>}{quote.mode==='volume'?<><p>{quote.package_title} · {number(quote.volume_bytes/1024**3)} {copy('reseller.text.a8839176bc')}</p><p>{copy('reseller.text.1f2099f905')} {number(quote.days)} {copy('reseller.text.c48a4b443d')}</p></>:<><p>{copy('reseller.text.b7b3c0f305')} {number(quote.rate)} {copy('reseller.text.306eba5069')}</p>{quote.min_initial_gb&&<p>{copy('reseller.text.08b3e28599')} {number(quote.min_initial_gb)} {copy('reseller.text.a8839176bc')}</p>}<p>{copy('reseller.text.de645ab11b')} {number(quote.initial_credit)} {copy('reseller.text.306eba5069')}</p></>}<p><strong>{copy('reseller.text.e6c51a5ef1')} {number(quote.amount)} {copy('reseller.text.306eba5069')}</strong></p><p className="ma-muted">{copy('reseller.text.24e8fd4683')}</p><button className="ma-primary" disabled={busy} onClick={()=>void purchase()}>{busy?copy('reseller.button.03e4d57d5a'):copy('reseller.button.c3b8a25f9a')}</button><button className="ma-secondary" disabled={busy} onClick={()=>setQuote(null)}>{copy('reseller.button.be2864e0eb')}</button></>:!catalog?<p>{copy('reseller.text.884760ff41')}</p>:!kind?<><p className="ma-muted">{copy('reseller.text.ec57f97784')}</p>{!catalog.options.length&&<p>{copy('reseller.text.c939b28cc3')}</p>}{!!catalog.options.length && (
   <>
    <fieldset className="ma-pick">
     <legend className="sr-only">{copy('reseller.text.ec57f97784')}</legend>
     {catalog.options.map((k:string) => (
       <label key={k} className={'ma-choice ma-card' + (selected === k ? ' is-chosen' : '')}>
         <span className="ma-mode" data-mode={k} aria-hidden="true" />
         <span className="ma-option">
           <strong>{labels(copy)[k]}</strong>
           <small>{copy(k==='panel' ? 'reseller.text.description_panel' :
             k==='volume' ? 'reseller.text.description_volume' : 'reseller.text.description_payg')}</small>
         </span>
         <input type="radio" name="reseller" checked={selected === k} onChange={() => setPreferred(k)} />
       </label>
     ))}
    </fieldset>
    <button className="ma-primary" disabled={!selected} onClick={() => {
      setKind(selected);
      setMode('');
      setServer(selected === 'panel' ? String(catalog.panel_server_id) : '');
      setPkg('');
    }}>{copy('reseller.button.next')} <ArrowRight size={18}/></button>
   </>
 )}</>:kind==='panel'&&!credentials?<><h2>{copy('reseller.text.a947e9cc9a')}</h2><label>{copy('reseller.text.558f2e3254')}<input dir="ltr" value={username} maxLength={32} onChange={e=>setUsername(e.target.value)} autoComplete="off"/></label><small className="ma-muted">{copy('reseller.text.a3c801e57b')}</small><label>{copy('reseller.text.92629ff613')}<input type="password" dir="ltr" value={password} maxLength={72} onChange={e=>setPassword(e.target.value)} autoComplete="new-password"/></label><p className="ma-muted">{copy('reseller.text.1662107e09')}</p><button className="ma-primary" disabled={busy||!/^[a-zA-Z][a-zA-Z0-9_]{3,31}$/.test(username)||password.length<12} onClick={()=>void validateCredentials()}>{copy('reseller.button.e50b46cd62')}</button></>:<><h2>{labels(copy)[kind]}</h2>{kind==='panel'?<label>{copy('reseller.text.0e989f462c')}<select value={mode} onChange={e=>{setMode(e.target.value);setPkg('')}}><option value="">{copy('reseller.text.e50b46cd62')}</option>{catalog.panel_modes.map((m:string)=><option key={m} value={m}>{m==='volume'?copy('reseller.text.d745d5b8e0'):copy('reseller.text.15dacf05cc')}</option>)}</select></label>:<label>{copy('reseller.text.f3bfe93fc0')}<select value={server} onChange={e=>{setServer(e.target.value);setPkg('')}}><option value="">{copy('reseller.text.0e2d474454')}</option>{catalog.servers.filter((v:any)=>v.modes.includes(kind)).map((v:any)=><option key={v.id} value={v.id}>{v.name}</option>)}</select></label>}{currentMode==='volume'&&server&&<label>{copy('reseller.text.b6e8395389')}<select value={pkg} onChange={e=>setPkg(e.target.value)}><option value="">{copy('reseller.text.056073f20f')}</option>{catalog.packages.filter((p:any)=>p.server_id===Number(server)).map((p:any)=><option key={p.id} value={p.id}>{p.title} · {p.price}</option>)}</select></label>}{currentMode==='payg'&&<p className="ma-muted">{kind==='panel'?copy('reseller.text.dfac5a650e', {value1: number(catalog.panel_min_gb), value2: number(catalog.panel_rate)}):copy('reseller.text.6060277f88', {value1: number(catalog.payg_min_credit)})}</p>}<button className="ma-primary" disabled={busy||!server||!currentMode||currentMode==='volume'&&!pkg} onClick={()=>void preview()}><RefreshCw/>{busy?copy('reseller.button.3d31e47555'):copy('reseller.button.611992e2b3')}</button></>}
 </div></section>
}
