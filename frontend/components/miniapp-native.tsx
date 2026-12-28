'use client';
import { DeviceLimit } from './miniapp-device-limit';
import { useMiniAppCopy, type MiniAppCopy } from '@/lib/miniapp-copy';
import {uploadMiniAppReceipt} from '@/lib/miniapp-http';
import {MiniAppPaymentCard} from './miniapp-payment-card';
import {useEffect,useState} from 'react';
import {ArrowRight,Check,CreditCard,ImagePlus,RefreshCw,Wallet,Plus,ShieldCheck} from 'lucide-react';
import {MiniAppCheckout,type MiniAppOrder} from './miniapp-checkout';
type API=<T,>(path:string,body?:unknown)=>Promise<T>;
const fa=(n:number)=>new Intl.NumberFormat('fa-IR',{maximumFractionDigits:1}).format(n);
const titles = (copy: MiniAppCopy): Record<string, string> => ({
  create: copy('actions.text.titles_create'),
  add_volume: copy('actions.text.titles_add_volume'),
  add_days: copy('actions.text.titles_add_days'),
  renew: copy('actions.text.titles_renew'),
  delete: copy('actions.text.titles_delete'),
  revoke: copy('actions.text.titles_revoke'),
  hwid: copy('actions.text.titles_hwid'),
});
const operationKey=(action:string,sid?:number)=>`dbot_native_${new URLSearchParams(window.Telegram?.WebApp.initData||'').get('user')||'user'}_${action}_${sid||0}`;
export function MiniAppNativeAction({action,service,reseller,available,api,onDone,onBack}:{available?:number;action:string;service?:any;reseller:boolean;api:API;onDone:(service?:any)=>void;onBack:()=>void}){
 const copy = useMiniAppCopy();
 const [servers,setServers]=useState<{id:number;name:string;provider:string}[]>([]),[server,setServer]=useState(''),[name,setName]=useState(''),[volume,setVolume]=useState('20'),[days,setDays]=useState('30'),[hwid,setHwid]=useState('1');
 const [restoring,setRestoring]=useState(!!service?.panel_id);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[operation,setOperation]=useState<any>(null),[key]=useState(()=>{const slot=operationKey(action,service?.id);const previous=sessionStorage.getItem(slot);const key=previous||crypto.randomUUID();sessionStorage.setItem(slot,key);return key});
 useEffect(()=>{if(!service?.panel_id)return;let live=true;api<any>(`/panels/${service.panel_id}/configurations/${service.panel_operation_id}/actions/${key}`).then(r=>{if(live&&r.id){setOperation(r);if(r.request?.volume)setVolume(String(r.request.volume));if(r.request?.days)setDays(String(r.request.days))}}).catch(()=>{}).finally(()=>{if(live)setRestoring(false)});return()=>{live=false}},[api,key,service?.panel_id,service?.panel_operation_id]);
 useEffect(()=>{if(!reseller||action!=='create')return;let alive=true;api<{servers:typeof servers}>('/reseller/catalog').then(r=>{if(alive){setServers(r.servers);setServer(String(r.servers[0]?.id||''))}}).catch(e=>setError(e.message));return()=>{alive=false}},[api,reseller,action]);
 useEffect(()=>{if(!operation||!['queued','processing'].includes(operation.status))return;let alive=true,inFlight=false;
 const refresh=async()=>{if(inFlight||document.visibilityState==='hidden')return;inFlight=true;try{const r=await api<any>(`/operations/${operation.id}`);if(alive)setOperation(r)}catch(e){if(alive)setError((e as Error).message)}finally{inFlight=false}};
 const timer=setInterval(()=>void refresh(),2500);return()=>{alive=false;clearInterval(timer)};
 },[operation?.id,operation?.status,api]);
 async function submit(){if(busy)return;setBusy(true);setError('');try{const body={key,action,service_id:service?.id,server_id:action==='create'?Number(server):undefined,username:name,volume:Number(operation?.request?.volume||volume),days:Number(operation?.request?.days||days),hwid_limit:Number(hwid),confirmed:true};const r=await api<any>(service?.panel_id?`/panels/${service.panel_id}/configurations/${service.panel_operation_id}/actions`:reseller?'/reseller/actions':`/services/${service.id}/actions`,body);setOperation(r)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 const finished=operation?.status==='done',failed=['failed','review'].includes(operation?.status),pending=operation&&['queued','processing'].includes(operation.status);
 return <section className="ma-operation" data-action={action}><div className="ma-page-title"><button className="ma-icon" onClick={onBack} aria-label={copy('actions.text.back')}><ArrowRight/></button><h1>{titles(copy)[action]}</h1></div><div className="ma-card ma-checkout">
 {error&&<p className="ma-error" role="alert">{error}</p>}
 {operation?<><p className="ma-order-status" role="status">{finished?copy('actions.text.5c52616718'):failed?copy('actions.text.53c49ec80a'):copy('actions.text.716e124d07')}</p>{operation.result?.message&&<p>{operation.result.message}</p>}{pending&&<p className="ma-muted">{copy('actions.text.789ddc2f38')}</p>}{finished&&<button className="ma-primary" onClick={()=>{sessionStorage.removeItem(operationKey(action,service?.id));onDone(operation.result?.service)}}><Check/>{copy('actions.button.33cb61ca36')}</button>}{(failed||pending)&&service?.panel_id&&operation.result?.retryable&&<button className="ma-primary" disabled={busy} onClick={()=>void submit()}><RefreshCw/>{copy('actions.button.03c7513d90')}</button>}{failed&&<button className="ma-secondary" onClick={onBack}>{copy('actions.button.84cb484081')}</button>}</>:<>
 {service&&<p>{copy('actions.text.f2dabef730')} <bdi>{service.username}</bdi></p>}
 {action==='create'&&<><label>{copy('actions.text.f019da3ec8')}<select value={server} onChange={e=>setServer(e.target.value)}>{servers.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>{!servers.length&&<p className="ma-muted">{copy('actions.text.95a7c0b035')}</p>}<label>{copy('actions.text.8dd76cd53c')}<input value={name} dir="ltr" maxLength={32} onChange={e=>setName(e.target.value)} placeholder="MyCustomer"/></label></>}
 {['create','renew','add_volume','add_days'].includes(action) && <div className="ma-grid">
 {['create','renew','add_volume'].includes(action)&&<label>{action==='add_volume'||service?.panel_id?copy('actions.text.09332798d7'):copy('actions.text.e8cd7667e6')}<input type="number" inputMode="decimal" value={volume} min={service?.panel_id?1:0.1} step={service?.panel_id?1:0.1} max="1000000" onChange={e=>setVolume(e.target.value)}/></label>}
 {['create','renew','add_days'].includes(action)&&<label>{action==='add_days'?copy('actions.text.077acb1e4d'):copy('actions.text.472aaff9de')}<input type="number" inputMode="numeric" min="1" max="3650" value={days} onChange={e=>setDays(e.target.value)}/></label>}
 </div>}
 {action==='create'&&<DeviceLimit label={copy('actions.text.6766bd7c12')} value={hwid} disabled={busy} onChange={setHwid} />}
 {action === 'create' && available != null && Number(volume) > 0 && Number(volume) * 1024**3 <= available && (
   <div className="ma-total ma-row">
     <span><ShieldCheck size={17} />{copy('home.text.new_balance')}</span>
     <strong>{fa(available / 1024**3 - Number(volume))} گیگ</strong>
   </div>
 )}
 {service?.panel_id&&action==='renew'&&<p className="ma-muted">{copy('actions.text.36697d3eec')}</p>}{action==='delete'&&<p className="ma-error">{reseller?copy('actions.text.e6242b8d78'):copy('actions.text.8cee386881')}</p>}
 {action==='revoke'&&<p className="ma-muted">{copy('actions.text.d88dbcab73')}</p>}
 {action==='hwid'&&<p className="ma-muted">{copy('actions.text.25b50ba6af')}</p>}
 <button className="ma-primary" disabled={busy||restoring||(action==='create'&&(!server||!name.trim()))} onClick={()=>void submit()}>{busy?<RefreshCw className="ma-spin"/>:<Check/>}{copy('actions.button.1a0200c1ce')} {titles(copy)[action]}</button>
 </>}
 </div></section>
}

type Fund={id:number;key:string;kind:string;status:string;title:string;amount:number;card?:{number:string;owner:string};receipt_uploaded:boolean;rejection_reason?:string};
export function MiniAppFunding({kind,payg,credit,available,api,initialId,panelId,onBack,onDone,refreshKey=0}:{credit?:number|null;available?:number;kind:string;payg:boolean;api:API;initialId?:number;panelId?:number;refreshKey?:number;onBack:()=>void;onDone:()=>void}){
 const copy = useMiniAppCopy();
 const [packages,setPackages]=useState<{id:number;title:string;price:string;volume_gb:number;server_id:number;custom_tariff?:any}[]>([]),[pid,setPid]=useState(''),[amount,setAmount]=useState('100000'),[discount,setDiscount]=useState(''),[quote,setQuote]=useState<any>(null),[order,setOrder]=useState<Fund|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[file,setFile]=useState<File|null>(null);
 const [servers,setServers]=useState<{id:number;name:string}[]>([]),[serverId,setServerId]=useState('');
 const [key]=useState(()=>crypto.randomUUID());
 useEffect(()=>{if(!refreshKey||!order||busy)return;let alive=true;api<Fund>(`/funding/${order.id}`).then(r=>{if(alive)setOrder(r)}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[refreshKey]);
 useEffect(()=>{let alive=true;if(initialId)api<Fund>(`/funding/${initialId}`).then(o=>{if(alive)setOrder(o)}).catch(e=>setError(e.message));if(kind==='reseller_package')api<{packages:typeof packages;servers:typeof servers;default_server_id:number}>('/reseller/catalog').then(r=>{if(alive){setPackages(r.packages);setServers(r.servers);const sid=String(r.default_server_id||r.servers[0]?.id||'');setServerId(sid);setPid(String(r.packages.find(p=>p.server_id===Number(sid))?.id||''))}}).catch(e=>setError(e.message));return()=>{alive=false}},[api,kind,initialId]);
 useEffect(()=>{if(!order||order.status!=='waiting_approval')return;let alive=true,inFlight=false;const timer=setInterval(async()=>{if(document.visibilityState==='hidden'||inFlight)return;inFlight=true;try{const o=await api<Fund>(`/funding/${order.id}`);if(alive)setOrder(o)}catch(e){if(alive)setError((e as Error).message)}finally{inFlight=false}},5000);return()=>{alive=false;clearInterval(timer)}},[order?.id,order?.status,api]);
 const custom=packages.find(p=>p.id===Number(pid))?.custom_tariff;
 const [customGB,setCustomGB]=useState(''),[customDays,setCustomDays]=useState('');
 useEffect(()=>{setCustomGB(String(custom?.min_gb||''));setCustomDays(String(custom?.min_days||''));setQuote(null)},[pid]);
 const payload={volume_gb:custom?Number(customGB):undefined,duration_days:custom?Number(customDays):undefined,key,kind,panel_id:panelId,server_id:kind==='reseller_package'?Number(serverId):undefined,package_id:kind==='reseller_package'?Number(pid):undefined,amount:Number(amount),discount_code:discount};
 async function price(){if(busy)return;setBusy(true);setError('');try{setQuote(await api<any>('/funding/quote',payload))}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function buy(method:string){if(busy||!quote)return;setBusy(true);setError('');try{setOrder(await api<Fund>('/funding',{...payload,method,expected_amount:quote.amount}))}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function upload(){if(!file||!order||busy)return;setBusy(true);setError('');try{setOrder(await uploadMiniAppReceipt<Fund>(api,`/funding/${order.id}/receipt`,`/funding/${order.id}`,file));setFile(null)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
  const selectedPackage = packages.find(p => p.id === Number(pid) && p.server_id === Number(serverId));
  return (
    <section className="ma-funding" data-fund={order ? 'receipt' : quote ? 'quote' : kind}>
      <div className="ma-page-title">
        <button className="ma-icon" onClick={onBack} aria-label={copy('actions.text.back')}>
          <ArrowRight />
        </button>
        <h1>
          {kind === 'reseller_package'
            ? copy('actions.text.2e1b536a53')
            : kind === 'wallet_topup'
              ? copy('actions.text.ea3291e63c')
              : kind === 'panel_wallet'
                ? copy('actions.text.d4a4aa9e38')
                : copy('actions.text.6ba359372c')}
        </h1>
        {!order && !quote && credit != null && (
          <div className="ma-current"><small>{copy('home.text.balance')}</small>
            <strong>{fa(credit)} {copy('actions.text.306eba5069')}</strong></div>
        )}
        {!order && !quote && available != null && (
          <div className="ma-current"><small>{copy('home.text.current_volume')}</small>
            <strong>{fa(available / 1024**3)} گیگ</strong></div>
        )}
      </div>
      <div className="ma-card ma-checkout">
        {error && (
          <p className="ma-error" role="alert">
            {error}
          </p>
        )}
        {order ? (
          <>
            <h2>{order.title}</h2>
            <p>
              {fa(order.amount)} {copy('actions.text.306eba5069')}
            </p>
            <p
              className={'ma-order-status ' + (order.status === 'rejected' ? 'ma-rejected' : '')}
              role="status"
            >
              {(
                {
                  waiting_receipt: copy('actions.text.b561a38c73'),
                  waiting_approval: copy('actions.text.df25593c51'),
                  paid: copy('actions.text.dbb5d10fd7'),
                  rejected: copy('actions.text.83ac20913e'),
                } as Record<string, string>
              )[order.status] || order.status}
            </p>
            {order.rejection_reason && (
              <p className={order.status === 'rejected' ? 'ma-rejected' : ''}>
                {copy('actions.text.25cb4bdd45')} {order.rejection_reason}
              </p>
            )}
            {order.status === 'waiting_receipt' && (
              <>
                <MiniAppPaymentCard card={order.card} />
                <label className="ma-receipt-input">
                  <ImagePlus />
                  <span>{file?.name || copy('actions.text.79d04d97f3')}</span>
                  <input
                    type="file"
                    disabled={busy}
                    accept="image/jpeg,image/png,image/webp"
                    onChange={(e) => setFile(e.target.files?.[0] || null)}
                  />
                </label>
                <button className="ma-primary" disabled={busy || !file} onClick={() => void upload()}>
                  {copy('actions.button.817c48b942')}
                </button>
              </>
            )}
            {order.status === 'waiting_approval' && (
              <>
                <p className="ma-muted">{copy('actions.text.edcdedd059')}</p>
                <button className="ma-secondary" onClick={onDone}>
                  {copy('actions.button.37ba1f7455')}
                </button>
              </>
            )}
            {order.status === 'paid' && (
              <button className="ma-primary" onClick={onDone}>
                {copy('actions.button.fd83292118')}
              </button>
            )}
          </>
        ) : quote ? (
          <>
            <h2>{quote.title}</h2>
            <p>
              {copy('actions.text.e6c51a5ef1')} {fa(quote.amount)} {copy('actions.text.306eba5069')}
            </p>
            <p className="ma-muted">
              {copy('actions.text.4f7d611ca7')} {fa(quote.balance)} {copy('actions.text.306eba5069')}
            </p>
            {quote.methods.includes('wallet') && (
              <button
                className="ma-primary"
                disabled={busy || quote.balance < quote.amount}
                onClick={() => void buy('wallet')}
              >
                <Wallet />
                {copy('actions.button.f22a5b1569')}
              </button>
            )}
            {quote.methods.includes('card') && (
              <button className="ma-secondary" disabled={busy} onClick={() => void buy('card')}>
                <CreditCard />
                {copy('actions.button.f7aea907e3')}
              </button>
            )}
            {!quote.methods.length && <p className="ma-error">{copy('actions.text.726b162fda')}</p>}
            <button className="ma-text" disabled={busy} onClick={() => setQuote(null)}>
              {copy('actions.button.ac60ae7a68')}
            </button>
          </>
        ) : (
          <>
            {kind === 'reseller_package' ? (
              <>
                <label>
                  {copy('actions.text.f3bfe93fc0')}
                  <select
                    value={serverId}
                    onChange={(e) => {
                      setServerId(e.target.value);
                      setPid(String(packages.find((p) => p.server_id === Number(e.target.value))?.id || ''));
                      setQuote(null);
                    }}
                  >
                    {servers.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </label>
                <fieldset className="ma-pick">
                  <legend>{copy('actions.text.b6e8395389')}</legend>
                  {packages.filter((p) => p.server_id === Number(serverId)).map((p) => (
                    <label className={'ma-choice ma-card' + (p.id === Number(pid) ? ' is-chosen' : '')} key={p.id}>
                      <Wallet size={19} />
                      <span className="ma-option"><strong>{p.title}</strong>
                        {!p.custom_tariff && <small>{fa(p.volume_gb)} گیگ</small>}
                      </span>
                      <b className="ma-price">{p.price}</b>
                      <input type="radio" name="package" checked={p.id === Number(pid)}
                        disabled={busy} onChange={() => setPid(String(p.id))} />
                    </label>
                  ))}
                </fieldset>
                <>
                  {custom && (
                    <>
                      <label>
                        {copy('actions.text.92eb221dbe')}
                        <input
                          type="number"
                          min={custom.min_gb}
                          max={custom.max_gb}
                          value={customGB}
                          onChange={(e) => setCustomGB(e.target.value)}
                        />
                      </label>
                      <label>
                        {copy('actions.text.c48a4b443d')}
                        <input
                          type="number"
                          min={custom.min_days}
                          max={custom.max_days}
                          value={customDays}
                          onChange={(e) => setCustomDays(e.target.value)}
                        />
                      </label>
                    </>
                  )}
                </>
                <label>
                  {copy('actions.text.64b010fb5b')}
                  <input dir="ltr" value={discount} onChange={(e) => setDiscount(e.target.value)} />
                </label>
              </>
            ) : (
              <>
                {kind === 'wallet_topup' && (
                  <div className="ma-panel-amounts" role="group" aria-label={copy('actions.text.8aa61be419')}>
                    {[100000, 200000, 500000].map((value) => (
                      <button
                        type="button"
                        key={value}
                        aria-pressed={Number(amount) === value}
                        disabled={busy}
                        onClick={() => setAmount(String(value))}
                      >
                        {fa(value)}
                      </button>
                    ))}
                  </div>
                )}
                {kind === 'panel_wallet' && (
                  <div className="ma-panel-amount-picker">
                    <div className="ma-row">
                      <span className="ma-panel-wallet-icon">
                        <Wallet size={22} />
                      </span>
                      <div>
                        <b>{copy('actions.text.621534fe9d')}</b>
                        <p>{copy('actions.text.c486e27680')}</p>
                      </div>
                    </div>
                    <div
                      className="ma-panel-amounts"
                      role="group"
                      aria-label={copy('actions.text.240611948d')}
                    >
                      {[100000, 200000, 500000, 1000000].map((value) => (
                        <button
                          type="button"
                          key={value}
                          disabled={busy}
                          aria-pressed={Number(amount) === value}
                          onClick={() => setAmount(String(value))}
                        >
                          <Plus size={16} />
                          <b>{fa(value)}</b>
                          <small>{copy('actions.text.306eba5069')}</small>
                        </button>
                      ))}
                    </div>
                    <small className="ma-panel-safe">
                      <ShieldCheck size={14} /> {copy('actions.text.948759e2f5')}
                    </small>
                  </div>
                )}
                <label>
                  {copy('actions.text.8aa61be419')}
                  <input
                    type="number"
                    min="10000"
                    max="10000000000"
                    inputMode="numeric"
                    value={amount}
                    onChange={(e) => setAmount(e.target.value)}
                  />
                </label>
              </>
            )}
            {kind === 'reseller_package' && selectedPackage && !custom && (
              <div className="ma-total ma-row"><span>{copy('home.text.amount')}</span><strong>{selectedPackage.price}</strong></div>
            )}
            {(kind === 'wallet_topup' || kind === 'panel_wallet') && credit != null && Number(amount) >= 10000 && Number(amount) <= 10000000000 && (
              <div className="ma-total ma-row"><span>{copy('home.text.after_credit')}</span>
                <strong>{fa(Number(credit) + Number(amount))} {copy('actions.text.306eba5069')}</strong></div>
            )}
            <button
              className="ma-primary"
              disabled={busy || (kind === 'reseller_package' && !pid)}
              onClick={() => void price()}
            >
              {copy('actions.button.b069d41cf0')}
            </button>
          </>
        )}
      </div>
    </section>
  );
}

export function MiniAppRenewal({
  service,
  api,
  onDelivered,
  onBack,
  refreshKey = 0,
}: {
  service: any;
  api: API;
  onDelivered: (service: any) => void;
  onBack: () => void;
  refreshKey?: number;
}) {
  const copy = useMiniAppCopy();
  const [plans, setPlans] = useState<any[]>([]),
    [chosen, setChosen] = useState<any>(null),
    [category, setCategory] = useState(''),
    [error, setError] = useState('');
  useEffect(() => {
    let alive = true;
    api<any>(`/services/${service.id}/renewal-plans`)
      .then((r) => {
        if (alive) {
          setPlans(r.plans);
          setCategory(r.plans[0]?.category || '');
        }
      })
      .catch((e) => setError(e.message));
    return () => {
      alive = false;
    };
  }, [api, service.id]);
  return (
    <section className="ma-renewal">
      {!chosen && (
        <>
          <div className="ma-page-title">
            <button className="ma-icon" onClick={onBack} aria-label={copy('actions.text.back')}>
              <ArrowRight />
            </button>
            <h1>{copy('actions.text.144e4ae028')}</h1>
          </div>
          <p className="ma-muted">
            {copy('actions.text.1f87d9e769')} {service.server} · <bdi>{service.username}</bdi>
          </p>
          {error && <p className="ma-error">{error}</p>}
        </>
      )}
      {!chosen ? (
        <>
          <label className="ma-card">
            {copy('actions.text.307d325d73')}
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {Array.from(new Set(plans.map((p) => p.category))).map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          {plans
            .filter((p) => p.category === category)
            .map((p) => (
              <button key={p.id} className="ma-card ma-plan" onClick={() => setChosen(p)}>
                <div className="ma-row">
                  <b>{p.title}</b>
                  <b>{p.price}</b>
                </div>
                <p className="ma-muted">
                  {p.unlimited ? copy('actions.button.58c54168f8') : fa(p.volume_gb) + ' گیگ'} ·{' '}
                  {fa(p.duration_days)} {copy('actions.text.c48a4b443d')}
                </p>
              </button>
            ))}
          {!plans.length && !error && <p className="ma-muted">{copy('actions.text.ceb2f20fbf')}</p>}
        </>
      ) : (
        <MiniAppCheckout
          plan={chosen}
          api={api}
          refreshKey={refreshKey}
          renewalService={service}
          onBack={() => setChosen(null)}
          onDelivered={onDelivered}
        />
      )}
    </section>
  );
}

type Tracked=MiniAppOrder&{track_kind:string;track_id:number;can_resend:boolean;kind?:string};
export function MiniAppTracking({api,onSelect,onFunding,refreshKey=0}:{api:API;onSelect:(o:MiniAppOrder)=>void;onFunding:(kind:string,id:number)=>void;refreshKey?:number}){
 const copy = useMiniAppCopy();
 const [orders,setOrders]=useState<Tracked[]>([]),[busy,setBusy]=useState(''),[error,setError]=useState(''),[notice,setNotice]=useState(''),[loaded,setLoaded]=useState(false),[cooldown,setCooldown]=useState<Record<string,number>>({});
 useEffect(()=>{let alive=true,inFlight=false;async function load(){if(inFlight)return;inFlight=true;try{const r=await api<{orders:Tracked[]}>('/tracking');if(alive){setOrders(r.orders);setLoaded(true)}}catch(e){if(alive)setError((e as Error).message)}finally{inFlight=false}}void load();const timer=setInterval(()=>{if(document.visibilityState!=='hidden')void load()},5000);return()=>{alive=false;clearInterval(timer)}},[api,refreshKey]);
 async function resend(o:Tracked){const id=o.track_kind+o.track_id;if(busy)return;setBusy(id);setError('');setNotice('');try{const r=await api<any>(`/tracking/${o.track_kind}/${o.track_id}/resend`,{});setNotice(r.message||copy('actions.text.receipt_resent'));setCooldown(c=>({...c,[id]:Date.now()+300000}))}catch(e){setError((e as Error).message)}finally{setBusy('')}}
 const open=orders.filter(o=>!['paid','approved','cancelled'].includes(o.status));const latest=orders[0];
 const status=(o:Tracked)=>o.can_resend?copy('actions.text.await_admin'):({waiting_receipt:copy('actions.text.await_receipt'),waiting_approval:copy('actions.text.await_admin'),processing:copy('actions.text.building'),miniapp_queued:copy('actions.text.queued'),paid:copy('actions.text.complete'),failed:copy('actions.text.support_review'),rejected:copy('actions.text.rejected')} as Record<string,string>)[o.status]||copy('actions.text.reviewing');
 return <section aria-label={copy('actions.text.ce0acf058c')}><div className="ma-row ma-section"><h2>{copy('actions.text.ce0acf058c')}</h2></div>{error&&<p className="ma-error" role="alert">{error}</p>}{notice&&<p className="ma-toast" role="status">{notice}</p>}
 {latest&&<p className={latest.status==='rejected'?'ma-rejected':'ma-muted'}>{copy('actions.text.dae746848c')} {status(latest)}</p>}
 {!open.length?<div className="ma-card ma-empty"><p>{loaded?copy('actions.text.e64e0a621d'):copy('actions.text.d030ebca87')}</p></div>:open.map(o=><div className="ma-card" key={o.track_kind+o.track_id}><div className="ma-row"><b>{o.title||copy('actions.text.5f68cc59d8')}</b><small>#{fa(o.id)}</small></div><p>{fa(o.amount_irt)} {copy('actions.text.306eba5069')}</p><p className={'ma-order-status '+(o.status==='rejected'?'ma-rejected':'')} role="status">{status(o)}</p>{o.status==='rejected'&&<p className="ma-rejected" role="alert">{copy('actions.text.25cb4bdd45')} {o.rejection_reason||copy('actions.text.102759a40c')}</p>}<small className="ma-muted">{new Date(o.created_at).toLocaleString('fa-IR')}</small>{o.can_resend&&<button className="ma-secondary" disabled={!!busy||Date.now()<(cooldown[o.track_kind+o.track_id]||0)} onClick={()=>void resend(o)}><RefreshCw size={17}/>{copy('actions.button.f938f6f130')}</button>}{o.can_resend&&Date.now()<(cooldown[o.track_kind+o.track_id]||0)&&<small className="ma-muted">{copy('actions.text.637a474b97')}</small>}{o.track_kind==='funding'&&<button className="ma-text" onClick={()=>onFunding(o.kind||'wallet_topup',o.track_id)}>{copy('actions.button.9666a7b0c4')}</button>}{o.track_kind==='order'&&o.key&&<button className="ma-text" onClick={()=>onSelect(o)}>{copy('actions.button.9666a7b0c4')}</button>}</div>)}
 </section>
}
