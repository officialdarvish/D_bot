'use client';
import { useMiniAppCopy, type MiniAppCopy } from '@/lib/miniapp-copy';
import {uploadMiniAppReceipt} from '@/lib/miniapp-http';
import {MiniAppPaymentCard} from './miniapp-payment-card';
import {useEffect,useRef,useState} from 'react';
import {ArrowLeft,ArrowRight,Check,Clock3,Layers3,CreditCard,ImagePlus,RefreshCw,ShieldCheck,Wallet,Tag} from 'lucide-react';
import {MiniAppPurchaseSteps} from '@/components/miniapp-purchase-steps';
export type MiniAppOrder={id:number;plan_id:number;provider:string;key:string;status:string;amount_irt:number;username:string;title:string;method:string;receipt_uploaded:boolean;bridge?:{url?:string;invoice_id?:string;display:string};card?:{number:string;owner:string};created_at:string;rejection_reason?:string;service?:any};
type Order=MiniAppOrder;
type API=<T,>(path:string,body?:unknown)=>Promise<T>;
type Quote={amount_irt:number;base_amount_irt:number;username:string;balance:number;plan_title:string;methods:string[];bridge?:{amount_minor:number;display:string;currency:string};pricing:{currency:string;price_usd?:string;usd_rate_tmn?:number}};
const fa=(v:number)=>new Intl.NumberFormat('fa-IR').format(v);
const labels = (copy: MiniAppCopy): Record<string, string> => ({
  waiting_bridge: copy('checkout.text.labels_waiting_bridge'),
  waiting_receipt: copy('checkout.text.labels_waiting_receipt'),
  miniapp_queued: copy('checkout.text.labels_miniapp_queued'),
  processing: copy('checkout.text.labels_processing'),
  paid: copy('checkout.text.labels_paid'),
  rejected: copy('checkout.text.labels_rejected'),
  cancelled: copy('checkout.text.labels_cancelled'),
  failed: copy('checkout.text.labels_failed'),
});
export function MiniAppCheckout({plan,api,onDelivered,initialOrder,renewalService,onBack,refreshKey=0}:{initialOrder?:Order;renewalService?:{id:number;username:string};plan:{id:number;title:string;provider:string;custom_tariff?:{min_gb:number;max_gb:number;min_days:number;max_days:number}};api:API;onDelivered:(service:any)=>void;onBack?:()=>void;refreshKey?:number}){
 const copy = useMiniAppCopy();
 const storageKey=()=>{let tid='current';try{tid=String(JSON.parse(new URLSearchParams(window.Telegram?.WebApp.initData||'').get('user')||'{}').id||'current')}catch{}return `dbot_checkout_${tid}_${plan.id}_${renewalService?.id||'new'}`};
 const [name,setName]=useState(renewalService?.username||''),[password,setPassword]=useState(''),[discount,setDiscount]=useState(''),[quote,setQuote]=useState<Quote|null>(null),[order,setOrder]=useState<Order|null>(initialOrder||null),[key,setKey]=useState(''),[busy,setBusy]=useState(false),[restoring,setRestoring]=useState(true),[checking,setChecking]=useState(false),[error,setError]=useState(''),[file,setFile]=useState<File|null>(null),[preview,setPreview]=useState('');
 const [volume,setVolume]=useState(plan.custom_tariff?.min_gb||1),[duration,setDuration]=useState(plan.custom_tariff?.min_days||1);
 const live=useRef(true),pending=useRef(false);
 function clearStorage(){try{sessionStorage.removeItem(storageKey());sessionStorage.removeItem(storageKey()+':order')}catch{}}
 useEffect(()=>{live.current=true;setRestoring(true);let saved='',savedId='';try{saved=sessionStorage.getItem(storageKey())||'';savedId=sessionStorage.getItem(storageKey()+':order')||''}catch{}setKey(saved||crypto.randomUUID());
  const id=initialOrder?.id||Number(savedId);
  if(id){api<Order>(`/checkout/orders/${id}`).then(r=>{if(!live.current)return;if(r.status==='cancelled'){clearStorage();setOrder(null);setKey(crypto.randomUUID())}else{setOrder(r);setName(r.username)}}).catch(e=>{if(!live.current)return;if(!initialOrder){clearStorage();setKey(crypto.randomUUID());setOrder(null)}else setError(e.message)}).finally(()=>{if(live.current)setRestoring(false)})}
  else setRestoring(false);
  return()=>{live.current=false};
 },[plan.id,renewalService?.id,initialOrder?.id,api]);
 useEffect(()=>{if(!file){setPreview('');return}const url=URL.createObjectURL(file);setPreview(url);return()=>URL.revokeObjectURL(url)},[file]);
 async function refresh(open=false){if(!order||pending.current||busy||restoring)return;pending.current=true;setChecking(true);try{const r=await api<Order>(`/checkout/orders/${order.id}`);if(!live.current)return;setOrder(r);setError('');if(r.status==='paid')clearStorage();if(open&&r.status==='paid'&&r.service)onDelivered(r.service)}catch(e){if(live.current)setError((e as Error).message)}finally{pending.current=false;if(live.current)setChecking(false)}}
 useEffect(()=>{if(refreshKey&&order)void refresh(false)},[refreshKey]);
 useEffect(()=>{if(!order||!(['waiting_bridge','miniapp_queued','processing'].includes(order.status)||(order.status==='waiting_receipt'&&order.receipt_uploaded)))return;const timer=setInterval(()=>{if(document.visibilityState!=='hidden')void refresh(true)},6000);return()=>clearInterval(timer)},[order?.id,order?.status,order?.receipt_uploaded,api]);
 async function price(){if(busy||restoring)return;setBusy(true);setError('');try{setQuote(await api<Quote>('/checkout/quote',{plan_id:plan.id,volume_gb:plan.custom_tariff?volume:undefined,duration_days:plan.custom_tariff?duration:undefined,service_id:renewalService?.id,username:name,password,discount_code:discount}))}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function purchase(method:string){if(!quote||!key||busy||restoring)return;setBusy(true);setError('');try{try{sessionStorage.setItem(storageKey(),key)}catch{}const r=await api<Order>('/checkout',{plan_id:plan.id,volume_gb:plan.custom_tariff?volume:undefined,duration_days:plan.custom_tariff?duration:undefined,service_id:renewalService?.id,username:quote.username,password,discount_code:discount,key,method,expected_amount_irt:quote.amount_irt,expected_bridge_minor:method==='bridge'?quote.bridge?.amount_minor:undefined});try{sessionStorage.setItem(storageKey()+':order',String(r.id))}catch{}setOrder(r);if(method!=='card')setPassword('');if(r.status==='paid'&&r.service){clearStorage();onDelivered(r.service)}}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function upload(){if(!file||!order||busy)return;setBusy(true);setError('');try{setOrder(await uploadMiniAppReceipt<Order>(api,`/checkout/orders/${order.id}/receipt`,`/checkout/orders/${order.id}`,file));setPassword('');setFile(null)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 function fresh(){clearStorage();setKey(crypto.randomUUID());setOrder(null);setQuote(null);setError('');setFile(null);setPassword('')}
 async function cancel(exit=true){if(!order||busy)return;setBusy(true);setError('');try{await api(`/checkout/orders/${order.id}/cancel`,{});clearStorage();setKey(crypto.randomUUID());setOrder(null);setFile(null);if(exit){setQuote(null);onBack?.()}}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function back(){if(busy||restoring)return;if(order){if(order.status==='waiting_receipt'&&!order.receipt_uploaded)await cancel(false);else if(onBack)onBack();else fresh()}else if(quote)setQuote(null);else onBack?.()}
 useEffect(()=>{const listener=()=>void back();window.addEventListener('dbot:checkout-back',listener);return()=>window.removeEventListener('dbot:checkout-back',listener)},[busy,restoring,order,quote,onBack]);
  // Local choice only. The existing purchase handler still submits the server quote.
  const [pickedMethod, pickMethod] = useState<{ quote: Quote; method: string } | null>(null);
  const choices = quote ? [
    { id: 'wallet', icon: Wallet, name: copy('checkout.text.from_wallet'),
      hint: fa(quote.balance) + ' ' + copy('checkout.text.306eba5069'), disabled: quote.balance < quote.amount_irt },
    { id: 'bridge', icon: Layers3, name: 'Darvish Bridge', hint: quote.bridge?.display, disabled: !quote.bridge },
    { id: 'card', icon: CreditCard, name: copy('checkout.text.by_card'),
      hint: copy('checkout.text.receipt_hint'), disabled: false },
  ].filter((item) => quote.methods.includes(item.id) && (item.id !== 'bridge' || quote.bridge)) : [];
  const method = choices.find((item) =>
    !item.disabled && pickedMethod?.quote === quote && pickedMethod?.method === item.id
  ) ?? choices.find((item) => item.id === 'card' && !item.disabled);
  const step = order
    ? order.status === 'paid'
      ? 5
      : order.receipt_uploaded ||
          ['processing', 'miniapp_queued', 'failed', 'rejected'].includes(order.status)
        ? 4
        : 3
    : quote
      ? 3
      : 2;
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [step]);
  const titles = [
    copy('checkout.text.title_category'),
    copy('checkout.text.title_plan'),
    copy('checkout.text.title_name'),
    copy('checkout.text.title_payment'),
    copy('checkout.text.title_review'),
    copy('checkout.text.title_delivery'),
  ];
  return (
    <section className="ma-native-checkout" data-step={step}>
      <div className="ma-page-title">
        <button
          className="ma-back"
          aria-label={copy('checkout.text.previous_step')}
          disabled={busy || restoring}
          onClick={() => void back()}
        >
          <ArrowRight size={17} />
        </button>
        <h1>{step === 4 ? copy('checkout.text.title_review', undefined, copy('checkout.text.tracking')) :
          step === 3 && !order ? copy('checkout.text.title_payment', undefined, copy('checkout.text.method')) : titles[step]}</h1>
      </div>
      <MiniAppPurchaseSteps current={step} />
      {error && (
        <p role="alert" className="ma-error">
          {error}
        </p>
      )}
      {restoring ? (
        <div className="ma-card" role="status">
          {copy('checkout.text.26581b8b4b')}
        </div>
      ) : order ? (
        <div className="ma-card ma-order" data-status={order.status}>
          <div className="ma-row">
            <h2>
              {copy('checkout.text.bea6a97262')} {fa(order.id)}
            </h2>
            <ShieldCheck size={23} />
          </div>
          <p className="ma-muted">
            <bdi>{order.username}</bdi> ·{' '}
            {order.method === 'admin_free'
              ? copy('checkout.text.06eecb9d7e')
              : fa(order.amount_irt) + ' تومان'}
          </p>
          <p
            className={'ma-order-status ' + (order.status === 'rejected' ? 'ma-rejected' : '')}
            role="status"
          >
            {order.status === 'waiting_receipt' && order.receipt_uploaded
              ? copy('checkout.text.df25593c51')
              : labels(copy)[order.status] || copy('checkout.text.9f5e0f53a3')}
          </p>
          {order.status === 'waiting_bridge' && (
            <>
              <p>
                {copy('checkout.text.b4c18c7e02')} <bdi>{order.bridge?.display}</bdi>
              </p>
              {order.bridge?.url ? (
                <a className="ma-primary" href={order.bridge.url} target="_blank" rel="noreferrer">
                  {copy('checkout.button.e7f0ff4e3d')}
                </a>
              ) : null}
              <button
                className="ma-primary"
                disabled={busy}
                onClick={() =>
                  void (async () => {
                    setBusy(true);
                    setError('');
                    try {
                      setOrder(await api<Order>(`/checkout/orders/${order.id}/bridge-invoice`, {}));
                    } catch (e) {
                      setError((e as Error).message);
                    } finally {
                      setBusy(false);
                    }
                  })()
                }
              >
                {order.bridge?.url
                  ? copy('checkout.button.check_bridge')
                  : copy('checkout.button.311d9cf137')}
              </button>
              <p className="ma-muted">{copy('checkout.text.9f4df0761f')}</p>
            </>
          )}
          {order.status === 'waiting_receipt' && !order.receipt_uploaded && (
            <>
              <MiniAppPaymentCard card={order.card} />
              <p className="ma-muted">
                {copy('checkout.text.9115b7941a')} {fa(order.amount_irt)} {copy('checkout.text.eee330922b')}
              </p>
              <label className="ma-receipt-input">
                <ImagePlus size={26} />
                <span>{file ? file.name : copy('checkout.text.79d04d97f3')}</span>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  disabled={busy}
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                />
              </label>
              {preview && (
                <img className="ma-receipt-preview" src={preview} alt={copy('checkout.text.3be8be81f1')} />
              )}
              <button className="ma-primary" disabled={busy || !file} onClick={() => void upload()}>
                {busy ? <RefreshCw className="ma-spin" /> : <Check />}
                {copy('checkout.button.817c48b942')}
              </button>
              <button className="ma-text" disabled={busy} onClick={() => void cancel()}>
                {copy('checkout.button.ad7ec9d6a5')}
              </button>
            </>
          )}
          {order.receipt_uploaded && order.status === 'waiting_receipt' && (
            <>
              <ol className="ma-trail">
                <li>
                  <Check size={18} />
                  {copy('checkout.text.received')}
                </li>
                <li aria-current="step">
                  <Clock3 size={18} />
                  <span>
                    {copy('checkout.text.df25593c51')}
                    <small>{copy('checkout.text.fea8244b5d')}</small>
                  </span>
                </li>
                <li>
                  <Layers3 size={18} />
                  {copy('checkout.text.delivery_pending')}
                </li>
              </ol>
              <button className="ma-primary" disabled={busy || checking} onClick={() => void refresh(true)}>
                <RefreshCw size={17} className={checking ? 'ma-spin' : ''} />
                {copy('checkout.button.7bd1d8f702')}
              </button>
            </>
          )}
          {['processing', 'miniapp_queued'].includes(order.status) && (
            <p className="ma-muted">{copy('checkout.text.bb762679c9')}</p>
          )}
          {order.status === 'rejected' && (
            <p className="ma-rejected" role="alert">
              {copy('checkout.text.51cbbbc39f')} {order.rejection_reason || copy('checkout.text.102759a40c')}
            </p>
          )}
          {order.status === 'failed' && <p className="ma-muted">{copy('checkout.text.4ad3e27265')}</p>}
          {order.status === 'paid' && order.service && (
            <button className="ma-primary" onClick={() => onDelivered(order.service)}>
              <ShieldCheck />
              {copy('checkout.button.bb6c2f402b')}
            </button>
          )}
          {!['waiting_receipt', 'cancelled'].includes(order.status) &&
            (order.receipt_uploaded || order.method !== 'card') && (
              <button className="ma-secondary" disabled={busy || checking} onClick={() => void refresh(true)}>
                <RefreshCw size={17} className={checking ? 'ma-spin' : ''} />
                {copy('checkout.button.7bd1d8f702')}
              </button>
            )}
          {['rejected', 'paid'].includes(order.status) && (
            <button className="ma-text" onClick={fresh}>
              {copy('checkout.button.f8d0fb9ce3')}
            </button>
          )}
        </div>
      ) : (
        <div className="ma-card ma-checkout">
          {!quote ? (
            <>
              <div className="ma-summary">
                <Layers3 size={22} />
                <strong>{plan.title}</strong>
              </div>
              {plan.custom_tariff && (
                <>
                  <label>
                    {copy('checkout.text.4ea21c8752')}
                    <input
                      type="number"
                      min={plan.custom_tariff.min_gb}
                      max={plan.custom_tariff.max_gb}
                      value={volume}
                      onChange={(e) => setVolume(Number(e.target.value))}
                    />
                  </label>
                  <label>
                    {copy('checkout.text.25ea06227a')}
                    <input
                      type="number"
                      min={plan.custom_tariff.min_days}
                      max={plan.custom_tariff.max_days}
                      value={duration}
                      onChange={(e) => setDuration(Number(e.target.value))}
                    />
                  </label>
                </>
              )}
              {renewalService && <p className="ma-muted">{copy('checkout.text.23afae696e')}</p>}
              <label>
                {copy('checkout.text.8dd76cd53c')}
                <input
                  disabled={!!renewalService}
                  dir="ltr"
                  value={name}
                  maxLength={32}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="MyConnection"
                  autoComplete="off"
                />
              </label>
              <small className="ma-muted">{copy('checkout.text.91d57ab843')}</small>
              {!renewalService && plan.provider === 'mikrotik' && (
                <label>
                  {copy('checkout.text.a04dcbda5c')}
                  <input
                    type="password"
                    dir="ltr"
                    value={password}
                    maxLength={128}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete="new-password"
                  />
                </label>
              )}
              <label>
                {copy('checkout.text.64b010fb5b')}
                <input
                  dir="ltr"
                  value={discount}
                  maxLength={64}
                  onChange={(e) => setDiscount(e.target.value)}
                  autoComplete="off"
                />
              </label>
              <button
                className="ma-primary"
                disabled={
                  busy || !name.trim() || (!renewalService && plan.provider === 'mikrotik' && !password)
                }
                onClick={() => void price()}
              >
                {busy ? <RefreshCw className="ma-spin" /> : <CreditCard />}
                {copy('checkout.button.052da5fc32')}
              </button>
            </>
          ) : (
            <>
              <dl className="ma-ledger">
                <div><dt><Tag />{copy('checkout.text.name')}</dt><dd><bdi>{quote.username}</bdi></dd></div>
                <div><dt><Layers3 />{copy('checkout.text.plan')}</dt><dd>{quote.plan_title}</dd></div>
                {!quote.methods.includes('admin_free') && (
                  <div><dt><Wallet />{copy('checkout.text.ebd5a0ee37')}</dt>
                    <dd>{fa(quote.amount_irt)} {copy('checkout.text.306eba5069')}</dd></div>
                )}
              </dl>
              {quote.methods.includes('admin_free') ? (
                <>
                  <p className="ma-order-status">{copy('checkout.text.caf93635ba')}</p>
                  <button className="ma-primary" disabled={busy} onClick={() => void purchase('admin_free')}>
                    <ShieldCheck />
                    {copy('checkout.button.b571331efa')}
                  </button>
                </>
              ) : (
                <>
                  {quote.base_amount_irt !== quote.amount_irt && (
                    <p className="ma-muted">
                      {copy('checkout.text.7cb388337d')} {fa(quote.base_amount_irt)}{' '}
                      {copy('checkout.text.306eba5069')}
                    </p>
                  )}
                  {quote.pricing.currency === 'USD' && (
                    <p className="ma-muted">
                      {copy('checkout.text.582560631b')}
                      {quote.pricing.price_usd} {copy('checkout.text.8417c18b69')}{' '}
                      {fa(quote.pricing.usd_rate_tmn || 0)} {copy('checkout.text.306eba5069')}
                    </p>
                  )}
                  <fieldset className="ma-pick">
                    <legend className="sr-only">{copy('checkout.text.method')}</legend>
                    {choices.map(({ id, name, hint, icon: Icon, disabled }) => (
                      <label key={id} className={'ma-choice ma-card' + (method?.id === id ? ' is-chosen' : '')}>
                        <Icon size={21} />
                        <strong>{name}</strong>
                        <small>{hint}</small>
                        <input type="radio" name="payment" checked={method?.id === id}
                          disabled={busy || disabled} onChange={() => pickMethod({ quote, method: id })} />
                      </label>
                    ))}
                  </fieldset>
                  {quote.balance < quote.amount_irt && quote.methods.includes('wallet') && (
                    <small className="ma-muted">{copy('checkout.text.05142b5ac6')}</small>
                  )}
                  {!choices.length && <p className="ma-error" role="alert">{copy('actions.text.726b162fda')}</p>}
                  <button className="ma-primary" disabled={busy || !method}
                    onClick={() => method && void purchase(method.id)}>
                    {busy ? <RefreshCw size={18} className="ma-spin" /> : <ArrowLeft size={18} />}
                    {method?.id === 'wallet'
                      ? <>{copy('checkout.button.29444d5c43')} {fa(quote.amount_irt)} {copy('checkout.button.d3aa444d11')}</>
                      : copy('checkout.button.continue_payment')}
                  </button>
                </>
              )}
            </>
          )}
        </div>
      )}
      {!order && !restoring && (
        <button className="ma-text ma-return" disabled={busy} onClick={() => void back()}>
          <ArrowRight size={16} />{copy('home.text.back')}
        </button>
      )}
    </section>
  );
}

export function MiniAppOrderHistory({api,onSelect}:{api:<T,>(path:string,body?:unknown)=>Promise<T>;onSelect:(order:MiniAppOrder)=>void}){
 const copy = useMiniAppCopy();
 const [orders,setOrders]=useState<MiniAppOrder[]>([]),[error,setError]=useState('');
 const [cursor,setCursor]=useState(0),[fetching,setFetching]=useState(false);
 async function load(before=0){
  if(fetching)return;
  setFetching(true);
  try{
   const r=await api<{orders:MiniAppOrder[];next?:number}>('/checkout/orders'+(before?'?before='+before:''));
   const visible=r.orders.filter(o=>!['paid','cancelled'].includes(o.status));
   setOrders(old=>before?[...old,...visible.filter(o=>!old.some(i=>i.id===o.id))]:visible);
   setCursor(r.next||0);setError('');
  }catch(e){setError((e as Error).message)}finally{setFetching(false)}
 }
 useEffect(()=>{void load()},[api]);
 return <details className="ma-checkout-history"><summary>{copy('checkout.text.7d46baa740')} {orders.length?`(${fa(orders.length)})`:''}</summary><button className="ma-text" onClick={()=>void load()}><RefreshCw size={15}/>{copy('checkout.button.126c729936')}</button>{error&&<p className="ma-muted">{error}</p>}{cursor>0&&<button className="ma-text" disabled={fetching} onClick={()=>void load(cursor)}>سفارش‌های قدیمی‌تر</button>}{orders.map(o=><button key={o.id} className="ma-card ma-history-row" onClick={()=>onSelect(o)}><span><b>{o.title}</b><small><bdi>{o.username}</bdi> {copy('checkout.text.6fe78d4843')} {fa(o.id)}</small></span><small>{labels(copy)[o.status]||o.status}</small></button>)}{!orders.length&&!error&&<p className="ma-muted">{copy('checkout.text.eb7ce94565')}</p>}</details>
}


export function MiniAppLatestOrder({api,onSelect}:{api:<T,>(path:string,body?:unknown)=>Promise<T>;onSelect:(order:MiniAppOrder)=>void}){
 const copy = useMiniAppCopy();
 const [order,setOrder]=useState<MiniAppOrder|null>(null),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[loaded,setLoaded]=useState(false);
 useEffect(()=>{let alive=true,inFlight=false;
  async function load(){if(inFlight)return;inFlight=true;try{const r=await api<{order:MiniAppOrder|null}>('/orders/latest');if(alive){setOrder(r.order);setError('');setLoaded(true)}}catch(e){if(alive)setError((e as Error).message)}finally{inFlight=false}}
  void load();const timer=setInterval(()=>{if(document.visibilityState!=='hidden')void load()},6000);
  return()=>{alive=false;clearInterval(timer)};
 },[api]);
 async function resend(){if(!order||busy)return;setBusy(true);setError('');setNotice('');try{const r=await api<{order:MiniAppOrder;message:string}>(`/orders/${order.id}/resend`,{});setOrder(r.order);setNotice(r.message)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 const pending=order?.status==='waiting_receipt'&&order.receipt_uploaded;
 const status=order?pending?copy('checkout.text.await_admin'):labels(copy)[order.status]||({pending:copy('checkout.text.await_payment'),approved:copy('checkout.text.approved')} as Record<string,string>)[order.status]||copy('checkout.text.reviewing'):'';
 return <section aria-label={copy('checkout.text.8c18d795de')}><div className="ma-row ma-section"><h2>{copy('checkout.text.8c18d795de')}</h2></div><div className="ma-card">
 {error&&<p className="ma-error" role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 {order?<><div className="ma-row"><b>{copy('checkout.text.73845f9aea')} {fa(order.id)}</b><span>{fa(order.amount_irt)} {copy('checkout.text.306eba5069')}</span></div><p>{order.title||copy('checkout.text.5f68cc59d8')}</p><small className="ma-muted">{new Date(order.created_at).toLocaleString('fa-IR')}</small><p className={'ma-order-status '+(order.status==='rejected'?'ma-rejected':'')} role="status">{status}</p>{order.status==='rejected'&&<p className="ma-rejected">{copy('checkout.text.25cb4bdd45')} {order.rejection_reason||copy('checkout.text.bf857167e4')}</p>}
 {pending&&<button className="ma-secondary" disabled={busy} onClick={()=>void resend()}><RefreshCw size={17} className={busy?'ma-spin':''}/>{copy('checkout.button.34ca62c04b')}</button>}
 {(order.service||order.key)&&<button className="ma-text" onClick={()=>onSelect(order)}>{order.service?copy('checkout.button.bb6c2f402b'):copy('checkout.button.588cd0bd05')}</button>}
 </>:<p className="ma-muted">{loaded?copy('checkout.text.e919a2ec1f'):copy('checkout.text.d2b072664e')}</p>}
 </div></section>
}
