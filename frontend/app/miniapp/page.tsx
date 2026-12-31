'use client';
import { AlpineTitle, CapacityBar, PlanChoices } from './alpine';
import { Rocket, Clock3, Gauge, Coins, Calendar, ArrowLeftRight, CalendarDays, ChevronLeft, BookOpen, Database, Fingerprint, Link2Off, ReceiptText, ScrollText, ShoppingCart, UserRoundCheck } from 'lucide-react';
import {miniAppRequest} from '@/lib/miniapp-http';
import {MiniAppCopyContext, miniAppText, type CopyOverrides, type MiniAppCopy} from '@/lib/miniapp-copy';
import {NxProfiles} from '@/components/nx-profiles';
import {RebeccaLinks} from '@/components/rebecca-links';
import {MiniAppContent} from '@/components/miniapp-content';
import {errorMessage} from '@/lib/error-message';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Check, Copy, Crown, ExternalLink, Headphones, Home, Layers3, Plus, QrCode, RefreshCw, Search, Server, Settings2, ShieldCheck, Trash2, Users, Wallet, X, Zap } from 'lucide-react';
import './miniapp.css';
import {MiniAppConversion} from '@/components/miniapp-conversion';
import {MiniAppResellerJoin} from '@/components/miniapp-reseller-join';
import {MiniAppOwnership} from '@/components/miniapp-ownership';
import {MiniAppTrial} from '@/components/miniapp-trial';
import {PanelConfigCreate} from '@/components/panel-config-create';
import {MiniAppNativeAction,MiniAppFunding,MiniAppRenewal,MiniAppTracking} from '@/components/miniapp-native';
import {MiniAppPurchaseSteps} from '@/components/miniapp-purchase-steps';
import { MiniAppCheckout, type MiniAppOrder } from '@/components/miniapp-checkout';

type TelegramApp = {
 initData:string; ready:()=>void; expand:()=>void; close:()=>void; isVersionAtLeast?:(v:string)=>boolean;
 setHeaderColor?:(c:string)=>void; setBackgroundColor?:(c:string)=>void; setBottomBarColor?:(c:string)=>void;
 requestFullscreen?:()=>void; openTelegramLink:(url:string)=>void; openLink?:(url:string)=>void;
 safeAreaInset?:{top:number;bottom:number;left:number;right:number};contentSafeAreaInset?:{top:number;bottom:number;left:number;right:number};
 onEvent?:(name:string,cb:()=>void)=>void;offEvent?:(name:string,cb:()=>void)=>void;
 BackButton:{show:()=>void;hide:()=>void;onClick:(cb:()=>void)=>void;offClick:(cb:()=>void)=>void};
 HapticFeedback?:{selectionChanged:()=>void;notificationOccurred?:(v:string)=>void};
};
declare global { interface Window { Telegram?:{WebApp:TelegramApp} } }
type Service={id:number;username:string;title:string;server:string;provider:string;total_bytes:number;used_bytes:number;remaining_bytes:number|null;unlimited:boolean;active:boolean;expires_at:string|null;created_at:string|null;reseller?:boolean;source?:string;source_label?:string;panel_id?:number;panel_operation_id?:number;stale?:boolean;cached?:boolean;checkout_delivery?:boolean;password?:string;connection_server?:string;ipsec_secret?:string};
type Plan={custom_tariff?:{min_gb:number;max_gb:number;min_days:number;max_days:number};id:number;title:string;volume_gb:number;duration_days:number;unlimited:boolean;price:string;category:string;server:string;provider:string};
type Category={badge_color?:string;key:string;title:string;type_key:string;type_label:string;plan_ids:number[]};
type Config={welcome:string;animations:boolean;fullscreen:boolean;show_support:boolean;support_url:string;links:{label:string;url:string}[]};
type Partner={billing_mode?:'volume'|'payg';wallet_balance_irt?:number;last_settlement?:string|null;tariffs?:{server_id:number;server_name:string;rate_irt_per_gb:number}[];active:boolean;available_bytes:number;reserved_bytes:number;used_bytes:number;expires_at:string|null;services:Service[]};
type PurchasedPanel={theme?:string;holder?:string;billing_mode?:string;available_bytes?:number;transition?:number;id:number;username:string;server:string;login_url:string;balance:number;suspended:boolean;traffic_bytes:number;billable_seconds:number;charged:number;gb_price:number;hourly_price:number;max_users:number;active:boolean;meter_ready:boolean};
type Snapshot={panels?:PurchasedPanel[];user:{name:string;telegram_id:number;username:string|null;balance:number|null;can_transfer_ownership?:boolean};config:Config;text_overrides?:CopyOverrides;reseller:Partner|null;services:Service[];buttons:Record<string,boolean>;button_labels?:Record<string,string>;orders:{id:number;amount:number;status:string;created_at:string}[];synced_at:string};
type Page='home'|'buy'|'services'|'wallet'|'reseller'|'panels';
const fa=(n:number)=>new Intl.NumberFormat('fa-IR',{maximumFractionDigits:1}).format(n);
const gb=(n:number)=>fa(n/1024**3)+' گیگ';
const date=(s:string|null)=>s?new Date(s).toLocaleDateString('fa-IR'):'بدون انقضا';
const days=(s:string|null)=>s?Math.max(0,Math.ceil((new Date(s).getTime()-Date.now())/86400000)):null;
const pct=(s:Service)=>!s.unlimited&&s.total_bytes?Math.min(100,Math.max(0,s.used_bytes/s.total_bytes*100)):0;

export default function MiniApp(){
 const [data,setData]=useState<Snapshot|null>(null),[plans,setPlans]=useState<Plan[]>([]),[categories,setCategories]=useState<Category[]>([]);
 const [page,setPage]=useState<Page>('home'),[selected,setSelected]=useState<Service|null>(null),[chosen,setChosen]=useState<number|null>(null),[category,setCategory]=useState<string|null>(null);
 const [nativeAction,setNativeAction]=useState<{action:string;service?:Service;reseller:boolean}|null>(null),[funding,setFunding]=useState<{kind:string;id?:number;panelId?:number}|null>(null),[renewal,setRenewal]=useState<Service|null>(null);
 const [conversion,setConversion]=useState<Service|null>(null);
 const [resellerJoin,setResellerJoin]=useState(false);
 const [ownership,setOwnership]=useState<Service|null>(null);
 const [trial,setTrial]=useState(false);
 const [content,setContent]=useState<'rules'|'tutorials'|null>(null);
 const [outsideEnglish,setOutsideEnglish]=useState(false);
 const [refreshKey,setRefreshKey]=useState(0);
 const [panelCreate,setPanelCreate]=useState<number|null>(null);
 const [resumeOrder,setResumeOrder]=useState<MiniAppOrder|null>(null);
 const [query,setQuery]=useState(''),[error,setError]=useState(''),[notice,setNotice]=useState(''),[loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[qr,setQr]=useState(''),[happ,setHapp]=useState('');
 const copy: MiniAppCopy = (key, variables, fallback) => miniAppText(data?.text_overrides, key, variables, fallback);
 const telegram=useRef<TelegramApp|null>(null),qrRef=useRef(''),loadVersion=useRef(0),alive=useRef(true),root=useRef<HTMLElement|null>(null);
 const api=useCallback(<T,>(path:string,body?:unknown):Promise<T>=>miniAppRequest<T>(path,telegram.current?.initData||'',body),[]);
 const load=useCallback(async(force=false)=>{const version=++loadVersion.current;setLoading(true);setError('');try{
   let result=await api<Snapshot>('/session?cached=true');
   if(force&&result.buttons.my_services)result=await api<Snapshot>('/usage');
   if(!alive.current||version!==loadVersion.current)return;
   // Apply permissions and menu immediately, independently of catalog health.
   setData(result);if(!result.buttons.buy){setPlans([]);setCategories([])}
   setSelected(old=>{if(!old)return null;const latest=[...result.services,...(result.reseller?.services||[])].find(s=>s.id===old.id&&!!s.reseller===!!old.reseller);return latest?{...latest,checkout_delivery:old.checkout_delivery}:old.checkout_delivery?old:null});
   if(result.buttons.buy){const catalog=await api<{plans:Plan[];categories:Category[]}>('/plans');if(alive.current&&version===loadVersion.current){setPlans(catalog.plans);setCategories(catalog.categories)}}
 }catch(e){if(alive.current&&version===loadVersion.current)setError((e as Error).message)}finally{if(alive.current&&version===loadVersion.current)setLoading(false)}},[api]);
 useEffect(()=>{alive.current=true;let tries=0;let timer:number;
   const connect=()=>{const tg=window.Telegram?.WebApp;if(!tg&&tries++<40){timer=window.setTimeout(connect,100);return;}setOutsideEnglish(!tg?.initData && /^en/i.test(navigator.language));telegram.current=tg||null;tg?.ready();tg?.expand();tg?.setHeaderColor?.('#011224');tg?.setBackgroundColor?.('#001324');if(tg?.isVersionAtLeast?.('7.10'))tg.setBottomBarColor?.('#001121');void load();};timer=window.setTimeout(connect,0);
   return()=>{alive.current=false;clearTimeout(timer);if(qrRef.current)URL.revokeObjectURL(qrRef.current)};
 },[load]);
 useEffect(()=>{if(!data)return;let live=true,inFlight=false;const timer=setInterval(async()=>{if(document.visibilityState==='hidden'||inFlight)return;inFlight=true;const version=loadVersion.current;try{const r=await api<{panels:PurchasedPanel[]}>('/panels');if(live&&version===loadVersion.current)setData(old=>old?{...old,panels:r.panels}:old)}catch{}finally{inFlight=false}},10000);return()=>{live=false;clearInterval(timer)}},[!!data,api]);
 useEffect(()=>{if(!data||!data.buttons.my_services)return;let live=true,inFlight=false;
   const refresh=async()=>{if(inFlight||document.visibilityState==='hidden')return;inFlight=true;const version=loadVersion.current;
     try{const result=await api<Snapshot>('/session?cached=true');if(!live||!alive.current||version!==loadVersion.current)return;
       setData(result);setSelected(old=>{if(!old)return null;const latest=[...result.services,...(result.reseller?.services||[])].find(s=>s.id===old.id&&!!s.reseller===!!old.reseller);return latest?{...latest,checkout_delivery:old.checkout_delivery}:old.checkout_delivery?old:null});
     }catch{}finally{inFlight=false}};
   void refresh();const timer=setInterval(()=>void refresh(),60000);
   const onVisible=()=>{if(document.visibilityState==='visible')void refresh()};document.addEventListener('visibilitychange',onVisible);
   return()=>{live=false;clearInterval(timer);document.removeEventListener('visibilitychange',onVisible)};
 },[!!data,!!data?.buttons.my_services,api]);
 useEffect(()=>{const tg=telegram.current;if(!tg)return;const safe=()=>{const a=tg.safeAreaInset,c=tg.contentSafeAreaInset;root.current?.style.setProperty('--tg-top',((a?.top||0)+(c?.top||0))+'px');root.current?.style.setProperty('--tg-bottom',Math.max(a?.bottom||0,c?.bottom||0)+'px');root.current?.style.setProperty('--tg-left',Math.max(a?.left||0,c?.left||0)+'px');root.current?.style.setProperty('--tg-right',Math.max(a?.right||0,c?.right||0)+'px');};safe();const events=['safeAreaChanged','contentSafeAreaChanged','fullscreenChanged','viewportChanged'];events.forEach(e=>tg.onEvent?.(e,safe));if(data?.config.fullscreen&&tg.isVersionAtLeast?.('8.0'))tg.requestFullscreen?.();return()=>events.forEach(e=>tg.offEvent?.(e,safe));},[data?.config.fullscreen,!!data]);
 useEffect(()=>{const tg=telegram.current;const back=()=>{if(content){setContent(null);return;}if(document.querySelector('.ma-native-checkout')){window.dispatchEvent(new Event('dbot:checkout-back'));return;}if(ownership){window.dispatchEvent(new Event('dbot:ownership-back'));return;}if(resellerJoin){setResellerJoin(false);return;}if(conversion){setConversion(null);return;}if(panelCreate)setPanelCreate(null);else if(nativeAction)setNativeAction(null);else if(funding)setFunding(null);else if(renewal)setRenewal(null);else if(qr)setQr('');else if(selected)setSelected(null);else if(trial)window.dispatchEvent(new Event('dbot:trial-back'));else if(page==='buy'&&category){setCategory(null);setChosen(null)}else setPage('home')};if(ownership||resellerJoin||conversion||trial||panelCreate||nativeAction||funding||renewal||selected||page!=='home'||qr)tg?.BackButton.show();else tg?.BackButton.hide();tg?.BackButton.onClick(back);return()=>tg?.BackButton.offClick(back)},[content,selected,page,qr,category,loading,nativeAction,funding,renewal,panelCreate,trial,conversion,resellerJoin,ownership]);
 useEffect(()=>{if(!notice)return;const t=setTimeout(()=>setNotice(''),3300);return()=>clearTimeout(t)},[notice]);
 useEffect(()=>{setHapp('');setQr('')},[selected?.id,selected?.reseller]);
 // The Mini App can scroll far below the fold. Open a new view at its heading.
 useEffect(()=>{window.scrollTo(0,0)},[page,category,chosen,content,selected?.id,trial,renewal?.id,nativeAction?.action,funding?.kind,conversion?.id,ownership?.id,panelCreate,resellerJoin]);
 const go=(next:Page)=>{setContent(null);telegram.current?.HapticFeedback?.selectionChanged();setPage(next);setOwnership(null);setResellerJoin(false);setConversion(null);setTrial(false);setPanelCreate(null);setSelected(null);setNativeAction(null);setFunding(null);setRenewal(null);setQuery('');setError('')};
 const openLink=(url:string)=>{const tg=telegram.current;try{if(url.startsWith('https://t.me/')&&tg?.openTelegramLink){tg.openTelegramLink(url);return;}if(tg?.openLink){tg.openLink(url);return;}}catch{/* Older Telegram clients can expose unsupported methods. */}window.open(url,'_blank','noopener,noreferrer')};
 const support=()=>{if(data?.config.support_url)openLink(data.config.support_url)};
  const getLink = async (action: 'copy' | 'happ' | 'qr', target: Service | null = selected) => {
    if (!target || busy) return;
    setBusy(true);
    setError('');
    const prefix = target.reseller ? '/reseller' : '';
    const servicePath = target.panel_id
      ? `/panels/${target.panel_id}/configurations/${target.panel_operation_id}`
      : `${prefix}/services/${target.id}`;
    try {
      if (action === 'qr') {
        const r = await fetch(`/api/miniapp${servicePath}/qr`, {
          headers: { 'X-Telegram-Init-Data': telegram.current?.initData || '' },
          cache: 'no-store',
          credentials: 'omit',
        });
        if (!r.ok) {
          const result = await r.json();
          throw new Error(errorMessage(result, copy('home.text.a1ba0979f1'), 'fa'));
        }
        if (qrRef.current) URL.revokeObjectURL(qrRef.current);
        qrRef.current = URL.createObjectURL(await r.blob());
        setQr(qrRef.current);
      } else {
        const r = await api<{ link: string; happ_url: string }>(`${servicePath}/link`);
        if (action === 'copy') {
          await navigator.clipboard.writeText(r.link);
          setNotice(copy('home.text.a5bef364c5'));
          telegram.current?.HapticFeedback?.notificationOccurred?.('success');
        } else {
          setHapp(window.location.origin + '/happ-launch#' + encodeURIComponent(r.happ_url));
          setNotice(copy('home.text.ebbc2e4dc5'));
        }
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const services = [...(data?.services || []), ...(data?.reseller?.services || [])],
    active = services.filter((s) => s.active),
    partner = data?.reseller;
  const panels = data?.panels || [];
  const payg = partner?.billing_mode === 'payg';
  const partnerCanBuild = !!partner?.active && (!payg || Number(partner.wallet_balance_irt) > 0);
  const selectedCategory = categories.find((c) => c.key === category),
    filtered = selectedCategory ? plans.filter((p) => selectedCategory.plan_ids.includes(p.id)) : [],
    plan = resumeOrder
      ? { id: resumeOrder.plan_id, title: resumeOrder.title, provider: resumeOrder.provider }
      : filtered.find((p) => p.id === chosen);
  const tabs = [
    { id: 'home' as Page, label: copy('home.button.tab_home'), icon: Home, enabled: true },
    { id: 'buy' as Page, label: copy('home.button.tab_buy'), icon: ShoppingCart, enabled: data?.buttons.buy },
    {
      id: 'services' as Page,
      label: copy('home.button.tab_services'),
      icon: Settings2,
      enabled: data?.buttons.my_services,
    },
    {
      id: 'wallet' as Page,
      label: copy('home.button.tab_wallet'),
      icon: Wallet,
      enabled: data?.buttons.account,
    },
    { id: 'reseller' as Page, label: copy('home.button.tab_reseller'), icon: Crown, enabled: !!partner },
    { id: 'panels' as Page, label: copy('home.button.tab_panels'), icon: Crown, enabled: panels.length > 0 },
  ].filter((t) => t.enabled);
  const usage = (service: Service) =>
    service.unlimited
      ? copy('home.text.usage_unlimited', { used: gb(service.used_bytes) })
      : copy('home.text.usage_limited', { used: gb(service.used_bytes), total: gb(service.total_bytes) });
  const search = (rows: Service[]) =>
    rows.filter((s) => [s.username, s.title, s.server].join(' ').toLowerCase().includes(query.toLowerCase()));
  const startPurchase = () => {
    setResumeOrder(null);
    setChosen(null);
    setCategory(null);
    go('buy');
  };
  const remaining = (s: Service) =>
    s.remaining_bytes === null ? copy('home.text.58c54168f8') : gb(s.remaining_bytes);
  const timeLeft = (s: Service) => {
    const count = days(s.expires_at);
    return count === null
      ? copy('home.button.b52eb3df67')
      : copy('home.text.days_remaining', { days: fa(count) });
  };
  const card = (s: Service) => {
    const customer = page === 'reseller';
    const home = page === 'home';
    const open = () => {
      setSelected(s);
      setError('');
      telegram.current?.HapticFeedback?.selectionChanged();
    };
    const personal = !s.panel_id && !s.reseller;
    const origin =
      s.source_label || (s.reseller ? copy('home.button.cb281458d2') : copy('home.button.202a5a0d44'));
    if (customer || home) {
      return (
        <button
          key={[s.panel_id, s.reseller, s.id].join('-')}
          className={home ? 'ma-card ma-featured' : 'ma-card ma-client'}
          onClick={open}
          title={copy('home.button.d0a7d1f83d')}
        >
          <span className="ma-sub-name">
            <span className={'ma-badge ' + (s.active ? '' : 'off')}>
              {s.active ? copy('home.button.6f63796667') : copy('home.button.d9ba416811')}
            </span>
            <strong><bdi>{s.username}</bdi></strong>
            {s.title && s.title !== s.username && <small><bdi>{s.title}</bdi></small>}
          </span>
          <span className="ma-sub-info">
            <span><Layers3 size={17} />{remaining(s)}</span>
            <span><CalendarDays size={17} />{timeLeft(s)}</span>
          </span>
          {home && !s.unlimited && s.remaining_bytes !== null && <CapacityBar remaining={100 - pct(s)} />}
          {customer && <ChevronLeft size={17} />}
          {s.stale && <small className="ma-stale">{copy('home.text.64ad5cc2e6')}</small>}
          {s.cached && <small className="ma-stale">{copy('home.text.cached_panel_usage')}</small>}
          <span className="sr-only">{s.server} · {origin} · {usage(s)} · {copy('home.button.d0a7d1f83d')}</span>
        </button>
      );
    }
    return (
      <article
        key={[s.panel_id, s.reseller, s.id].join('-')}
        className="ma-card ma-service"
      >
        <button className="ma-service-open" onClick={open} title={copy('home.button.d0a7d1f83d')}>
          <span className="ma-row">
            <span className="ma-tile">
              <ShieldCheck size={22} />
            </span>
            <span className="ma-service-title">
              <strong dir="auto">{s.username}</strong>
              <small>
                {s.title !== s.username && (
                  <>
                    <bdi>{s.title}</bdi> ·{' '}
                  </>
                )}
                {s.server} · {origin}
              </small>
            </span>
            <span className={'ma-badge ' + (s.active ? '' : 'off')}>
              {s.active ? copy('home.button.6f63796667') : copy('home.button.d9ba416811')}
            </span>
          </span>
          {!s.unlimited && s.remaining_bytes !== null && <CapacityBar remaining={100 - pct(s)} />}
          <span className="ma-row ma-service-meta">
            <span><Database size={16} />{remaining(s)}</span>
            <span><CalendarDays size={16} />{timeLeft(s)}</span>
          </span>
          {s.stale && <small className="ma-stale">{copy('home.text.64ad5cc2e6')}</small>}
          {s.cached && <small className="ma-stale">{copy('home.text.cached_panel_usage')}</small>}
          <span className="sr-only">
            {copy('home.button.d0a7d1f83d')} · {usage(s)}
          </span>
        </button>
        {personal && (
          <div className="ma-service-actions">
            <button
              className="ma-primary"
              disabled={busy}
              onClick={() => setRenewal(s)}
            >
              <RefreshCw size={17} />
              {copy('home.button.quick_renew')}
            </button>
            {s.active && s.provider !== 'mikrotik' && (
              <button className="ma-secondary" disabled={busy} onClick={() => void getLink('copy', s)}>
                <Copy size={17} />
                {copy('home.button.ac0faf914a')}
              </button>
            )}
          </div>
        )}
      </article>
    );
  };
  const searchbox = (
    <label className="ma-search">
      <Search size={18} />
      <input
        aria-label={copy('home.text.7fd8b30eb5')}
        placeholder={copy('home.text.370d163a36')}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
    </label>
  );
  return (
    <MiniAppCopyContext.Provider value={data?.text_overrides ?? {}}>
      <main
        ref={root}
        className={
          'miniapp ' + (partner ? 'ma-partner ' : '') + (data?.config.animations === false ? 'ma-still' : '')
        }
        dir={outsideEnglish ? 'ltr' : 'rtl'}
        lang={outsideEnglish ? 'en' : 'fa'}
        data-no-i18n="true"
      >
        <header className="ma-header">
          <span
            className="ma-logo"
            title={
              outsideEnglish
                ? 'Telegram Mini App'
                : partner
                  ? copy('home.text.b93f015faf')
                  : copy('home.text.046b9d88a5')
            }
          >
            {partner ? <Crown size={21} /> : <Zap size={21} />}
          </span>
          <b dir="ltr">D BOT</b>
          <button
            className="ma-icon"
            aria-label={outsideEnglish ? 'Refresh' : copy('home.text.c576dcf139')}
            disabled={loading || busy}
            onClick={() => {
              setRefreshKey((value) => value + 1);
              void load(true);
            }}
          >
            <RefreshCw size={19} className={loading ? 'ma-spin' : ''} />
          </button>
        </header>
        {notice && (
          <div role="status" className="ma-toast">
            <Check size={18} />
            {notice}
          </div>
        )}
        {error && !outsideEnglish && (
          <div role="alert" className="ma-error">
            {error}
            <button onClick={() => void load()}>{copy('home.button.retry')}</button>
          </div>
        )}
        {loading && !data ? (
          <div className="ma-empty">
            <div className="ma-loading-orbit">
              <Zap />
            </div>
            <h1>{outsideEnglish ? 'Loading…' : copy('home.text.d598ca38fe')}</h1>
          </div>
        ) : !data ? (
          <div className="ma-empty">
            <ShieldCheck size={48} />
            {outsideEnglish ? (
              <section lang="en" dir="ltr">
                <h1>Open D BOT in Telegram</h1>
                <p>Use the menu button in your chat with the bot to open this Mini App.</p>
                <button className="ma-text" onClick={() => window.location.reload()}>
                  Retry
                </button>
              </section>
            ) : (
              <>
                <h1>{copy('home.text.95bb589280')}</h1>
                <p>در چت ربات، دکمهٔ کنار کادر تایپ را بزنید تا مینی‌اپ باز شود.</p>
              </>
            )}
          </div>
        ) : (
          <>
            {content ? (
              <MiniAppContent api={api} kind={content} onBack={() => setContent(null)} />
            ) : ownership ? (
              <MiniAppOwnership
                service={ownership}
                api={api}
                onBack={() => setOwnership(null)}
                onTransferred={() => {
                  setOwnership(null);
                  setSelected(null);
                  setPage('services');
                  void load();
                }}
              />
            ) : resellerJoin ? (
              <MiniAppResellerJoin
                api={api}
                onBack={() => setResellerJoin(false)}
                onDone={() => {
                  setResellerJoin(false);
                  void load();
                  setPage('home');
                }}
              />
            ) : conversion ? (
              <MiniAppConversion
                service={conversion}
                api={api}
                onBack={() => setConversion(null)}
                onDelivered={(service) => {
                  setConversion(null);
                  setSelected(service);
                  void load();
                }}
              />
            ) : trial && !selected && !nativeAction && !renewal ? (
              <MiniAppTrial
                refreshKey={refreshKey}
                api={api}
                onBack={() => setTrial(false)}
                onCompleted={() => void load()}
                onService={(service) => {
                  setSelected(service);
                  setError('');
                  void load();
                }}
              />
            ) : panelCreate ? (
              <PanelConfigCreate
                panelId={panelCreate}
                api={api}
                onBack={() => setPanelCreate(null)}
                onCreated={() => void load()}
              />
            ) : nativeAction ? (
              <MiniAppNativeAction
                {...nativeAction}
                available={!payg ? partner?.available_bytes : undefined}
                api={api}
                onBack={() => setNativeAction(null)}
                onDone={(service) => {
                  setNativeAction(null);
                  if (service) setSelected(service);
                  else setSelected(null);
                  void load();
                }}
              />
            ) : funding ? (
              <MiniAppFunding
                refreshKey={refreshKey}
                key={funding.kind + ':' + (funding.id || 'new')}
                kind={funding.kind}
                credit={funding.kind === 'wallet_topup' ? data.user.balance :
                  funding.kind === 'reseller_wallet' ? partner?.wallet_balance_irt :
                  panels.find((p) => p.id === funding.panelId && p.billing_mode !== 'volume')?.balance}
                available={funding.kind === 'reseller_package' ? partner?.available_bytes : undefined}
                payg={!!payg}
                initialId={funding.id}
                panelId={funding.panelId}
                api={api}
                onBack={() => setFunding(null)}
                onDone={() => {
                  setFunding(null);
                  go('home');
                  void load();
                }}
              />
            ) : renewal ? (
              <MiniAppRenewal
                refreshKey={refreshKey}
                service={renewal}
                api={api}
                onBack={() => setRenewal(null)}
                onDelivered={(service) => {
                  setRenewal(null);
                  setSelected({ ...service, checkout_delivery: true });
                  void load();
                }}
              />
            ) : selected ? (
              <section className="ma-detail" data-client={!!(selected.reseller || selected.panel_id)}>
                <AlpineTitle
                  context={selected.username}
                  title={copy('home.text.7f1fb3358b', undefined,
                    copy(selected.reseller || selected.panel_id ? 'home.text.client' : 'home.text.details'))}
                  back={() => setSelected(null)}
                />
                {selected.checkout_delivery && selected.source !== 'trial' && (
                  <MiniAppPurchaseSteps current={5} />
                )}
                <div className="ma-detail-hero">
                  {!selected.reseller && !selected.panel_id && (
                    <div className="ma-meter" style={{ backgroundImage:
                      'conic-gradient(var(--ma-accent) ' +
                      (selected.unlimited ? 100 : 100 - pct(selected)) + '%, #345474 0)' }}>
                      <b>{selected.unlimited ? '∞' : fa(100 - pct(selected)) + '٪'}</b>
                    </div>
                  )}
                  <div className="ma-owner">
                    <h2><bdi>{selected.username}</bdi></h2>
                    <span className={'ma-badge ' + (selected.active ? '' : 'off')}>
                      {selected.active ? copy('home.text.6f63796667') : copy('home.text.d9ba416811')}
                    </span>
                    <small>
                      {selected.title && selected.title !== selected.username && <><bdi>{selected.title}</bdi> · </>}
                      {selected.server} · {selected.source_label ||
                        (selected.reseller ? copy('home.text.cb281458d2') : copy('home.text.202a5a0d44'))}
                    </small>
                  </div>
                  <div className="ma-stats">
                    <div><small><Layers3 size={16} /> {copy('home.text.acc620dd99')}</small>
                      <b>{remaining(selected)}</b>
                    </div>
                    <div><small><CalendarDays size={16} /> {copy('home.text.validity')}</small>
                      <b>{timeLeft(selected)}</b>
                    </div>
                  </div>
                  <div className="ma-row ma-muted ma-detail-usage">
                    <span>{usage(selected)}</span>
                    <span>{copy('home.text.c1185c0e7c')} · {date(selected.expires_at)}</span>
                  </div>
                  {selected.stale && <small className="ma-stale">{copy('home.text.64ad5cc2e6')}</small>}
                  {selected.cached && <small className="ma-stale">{copy('home.text.cached_panel_usage')}</small>}
                </div>
                {selected.provider === 'mikrotik' && (
                  <div className="ma-card ma-credentials">
                    <h2>{copy('home.text.e51254cb06')}</h2>
                    {[
                      [copy('home.text.connection_username'), selected.username],
                      [copy('home.text.connection_password'), selected.password],
                      [copy('home.text.connection_server'), selected.connection_server],
                      ['IPsec Secret', selected.ipsec_secret],
                    ]
                      .filter(([, v]) => v)
                      .map(([label, value]) => (
                        <div key={label}>
                          <small>{label}</small>
                          <code dir="ltr">{value}</code>
                          <button
                            className="ma-text"
                            onClick={() =>
                              void navigator.clipboard
                                .writeText(value || '')
                                .catch(() => setError(copy('home.button.56df47ddf8')))
                            }
                          >
                            {copy('home.button.8fd7256000')}
                          </button>
                        </div>
                      ))}
                    <button
                      className="ma-secondary"
                      onClick={() =>
                        void (async () => {
                          try {
                            const r = await fetch(`/api/miniapp/services/${selected.id}/profile`, {
                              headers: { 'X-Telegram-Init-Data': telegram.current?.initData || '' },
                              credentials: 'omit',
                            });
                            if (!r.ok) throw Error(copy('home.button.33925ef251'));
                            const u = URL.createObjectURL(await r.blob());
                            const a = document.createElement('a');
                            a.href = u;
                            a.download = 'profile.ovpn';
                            a.click();
                            setTimeout(() => URL.revokeObjectURL(u), 30000);
                          } catch (e) {
                            setError((e as Error).message);
                          }
                        })()
                      }
                    >
                      {copy('home.button.958a020923')}
                    </button>
                  </div>
                )}
                {selected.provider === 'rebecca' && (
                  <RebeccaLinks key={selected.id} serviceId={selected.id} api={api} openLink={openLink} />
                )}
                {selected.provider === 'nx' && (
                  <NxProfiles key={selected.id} serviceId={selected.id} api={api} />
                )}
                {selected.provider !== 'mikrotik' && (
                  <>
                    <div className="ma-connect">
                      <button className="ma-secondary" disabled={busy} onClick={() => void getLink('happ')}>
                        <ArrowUpRight size={20} />
                        {copy('home.button.69e3a2eefc')}
                      </button>
                      <button className="ma-secondary" disabled={busy} onClick={() => void getLink('copy')}>
                        <Copy size={18} />
                        {copy('home.button.ac0faf914a')}
                      </button>
                      <button className="ma-secondary" disabled={busy} onClick={() => void getLink('qr')}>
                        <QrCode size={18} />
                        {copy('home.button.9dadc0483d')}
                      </button>
                    </div>
                    {happ && (
                      <button
                        className="ma-primary"
                        onClick={() => {
                          const tg = telegram.current;
                          if (tg?.openLink) tg.openLink(happ);
                          else window.open(happ, '_blank', 'noopener,noreferrer');
                        }}
                      >
                        {copy('home.button.491a239671')}
                      </button>
                    )}
                  </>
                )}
                {selected.panel_id ? (
                  <>
                    <div className="ma-section">
                      <h2>{copy('home.text.ac4aea1a1f')}</h2>
                    </div>
                    <div className="ma-tools">
                      {[
                        { action: 'add_volume', label: copy('home.button.add_volume'), icon: Plus },
                        { action: 'add_days', label: copy('home.button.add_days'), icon: Plus },
                        { action: 'renew', label: copy('home.button.renew'), icon: RefreshCw },
                        { action: 'revoke', label: copy('home.button.revoke'), icon: Settings2 },
                        { action: 'hwid', label: copy('home.button.hwid_reset'), icon: ShieldCheck },
                      ].map((a) => (
                        <button
                          key={a.action}
                          disabled={busy}
                          className={'ma-tool ' + (a.action === 'delete' ? 'danger' : '')}
                          onClick={() =>
                            setNativeAction({ action: a.action, service: selected, reseller: true })
                          }
                        >
                          <a.icon size={22} />
                          <span>{a.label}</span>
                          <ChevronLeft size={17} />
                        </button>
                      ))}
                    </div>
                    {selected.stale && <p className="ma-muted">{copy('home.text.d0cf0c4323')}</p>}
                  </>
                ) : selected.reseller ? (
                  <>
                    <div className="ma-section">
                      <h2>{copy('home.text.1582ff6c48')}</h2>
                    </div>
                    <div className="ma-tools">
                      {[
                        { action: 'add_volume', label: copy('home.button.add_volume'), icon: Plus },
                        { action: 'add_days', label: copy('home.button.add_days'), icon: Plus },
                        { action: 'renew', label: copy('home.button.renew'), icon: RefreshCw },
                        { action: 'revoke', label: copy('home.button.revoke'), icon: Settings2 },
                        ...(['xui', 'pasarguard', 'nx'].includes(selected.provider)
                          ? [{ action: 'hwid', label: copy('home.button.hwid_reset'), icon: ShieldCheck }]
                          : []),
                      ].map((a) => (
                        <button
                          key={a.action}
                          disabled={busy || !partner?.active}
                          className={'ma-tool ' + (a.action === 'delete' ? 'danger' : '')}
                          onClick={() =>
                            setNativeAction({ action: a.action, service: selected, reseller: true })
                          }
                        >
                          <a.icon size={22} />
                          <span>{a.label}</span>
                          <ChevronLeft size={17} />
                        </button>
                      ))}
                    </div>
                    <p className="ma-footnote">{copy('home.text.98ebc4ad48')}</p>
                  </>
                ) : (
                  <div className="ma-action-list">
                    <button className="ma-action" disabled={busy} onClick={() => setRenewal(selected)}>
                      <RefreshCw />
                      {copy('home.button.144e4ae028')}
                      <ChevronLeft />
                    </button>
                    {data.buttons.convert &&
                      ['xui', 'pasarguard', 'nx', 'rebecca'].includes(selected.provider) && (
                        <button className="ma-action" disabled={busy} onClick={() => setConversion(selected)}>
                          <ArrowLeftRight />
                          {copy('home.button.0930a4a7b6')}
                          <ChevronLeft />
                        </button>
                      )}
                    <details className="ma-access">
                      <summary className="ma-action">
                        <Settings2 />
                        {copy('home.text.access')}
                        <ChevronLeft />
                      </summary>
                      <button
                        className="ma-action"
                        disabled={busy}
                        onClick={() =>
                          setNativeAction({ action: 'revoke', service: selected, reseller: false })
                        }
                      >
                        <Link2Off />
                        {copy('home.button.6e3f64b403')}
                      </button>
                      {['xui', 'pasarguard', 'nx'].includes(selected.provider) && (
                        <button
                          className="ma-action"
                          disabled={busy}
                          onClick={() =>
                            setNativeAction({ action: 'hwid', service: selected, reseller: false })
                          }
                        >
                          <Fingerprint />
                          {copy('home.button.249405576a')}
                        </button>
                      )}
                      {data.user.can_transfer_ownership && !selected.reseller && !selected.panel_id && (
                        <button className="ma-action" disabled={busy} onClick={() => setOwnership(selected)}>
                          <UserRoundCheck />
                          {copy('home.button.7413146e15')}
                        </button>
                      )}
                    </details>
                  </div>
                )}

                <button
                  className="ma-delete-config"
                  disabled={busy}
                  onClick={() =>
                    setNativeAction({
                      action: 'delete',
                      service: selected,
                      reseller: !!(selected.reseller || selected.panel_id),
                    })
                  }
                >
                  <Trash2 size={22} />
                  <span>
                    <b>{copy('home.button.4dcd09bcbb')}</b>
                    <small>{copy('home.text.d2d7ad6495')}</small>
                  </span>
                  <ArrowUpRight size={18} />
                </button>
              </section>
            ) : page === 'home' ? (
              <section className="ma-home">
                <div className="ma-welcome">
                  {data.text_overrides?.[partner ? 'home.text.911e4a98e8' : 'home.text.9aea9b005a'] && (
                    <small>{partner ? copy('home.text.911e4a98e8') : copy('home.text.9aea9b005a')}</small>
                  )}
                  <h1>{copy('home.text.greeting', { name: data.user.name })}</h1>
                  <p>{data.config.welcome || copy('home.text.intro')}</p>
                </div>
                {data.buttons.account && (
                  <div className="ma-card ma-wallet">
                    <Wallet size={28} />
                    <div>
                      <small>{copy('home.text.92dd818ac3')}</small>
                      <strong>
                        {fa(data.user.balance || 0)} <small>{copy('home.text.306eba5069')}</small>
                      </strong>
                    </div>
                    {data.buttons.wallet_topup && (
                      <button
                        className="ma-small-primary"
                        disabled={busy}
                        onClick={() => setFunding({ kind: 'wallet_topup' })}
                      >
                        {copy('home.button.top_up')}
                      </button>
                    )}
                  </div>
                )}

                {data.buttons.buy && (
                  <button className="ma-primary" onClick={startPurchase}>
                    <Plus />
                    {copy('home.button.purchase')}
                  </button>
                )}
                {partner && (
                  <button className="ma-partner-invite" onClick={() => go('reseller')}>
                    <Crown size={27} />
                    <span>
                      <b>{copy('home.button.3b8d04c044')}</b>
                      <small>
                        {fa(partner.services.length)} {copy('home.text.3430df461c')}{' '}
                        {payg
                          ? copy('home.text.partner_wallet', { balance: fa(partner.wallet_balance_irt || 0) })
                          : copy('home.text.partner_capacity', { available: gb(partner.available_bytes) })}
                      </small>
                    </span>
                    <ArrowUpRight />
                  </button>
                )}
                {!!panels.length && (
                  <div className="ma-card">
                    <div className="ma-row">
                      <h2>{copy('home.text.db20495cb7')}</h2>
                      <Crown />
                    </div>
                    <p className="ma-muted">
                      PasarGuard ·{' '}
                      {panels[0].billing_mode === 'volume' ? copy('home.text.d745d5b8e0') : 'Pay As You Go'}
                    </p>
                    <div className="ma-row">
                      <span>{copy('home.text.f01266a08d')}</span>
                      <b>
                        {panels[0].billing_mode === 'volume'
                          ? gb(panels[0].available_bytes || 0)
                          : fa(panels[0].balance) + ' تومان'}
                      </b>
                    </div>
                    <p className="ma-muted">
                      {fa(panels.length)} {copy('home.text.a71127a884')}
                    </p>
                    <button className="ma-primary" onClick={() => go('panels')}>
                      {copy('home.button.f61ca75379')}
                    </button>
                  </div>
                )}
                {data.buttons.my_services && (
                  <>
                    <div className="ma-row ma-section">
                      <h2><Layers3 size={20} /> {copy('home.text.567d19e848')}</h2>
                      <button className="ma-text" onClick={() => go('services')}>
                        {copy('home.button.view_all')} <ChevronLeft size={15} />
                      </button>
                    </div>
                    {services.length ? (
                      services.slice(0, 1).map(card)
                    ) : (
                      <div className="ma-card ma-empty">
                        <Server />
                        <p>{copy('home.text.1de329b96d')}</p>
                      </div>
                    )}
                  </>
                )}

                <div className="ma-shortcuts ma-quick">
                  {data.buttons.tutorials && (
                    <button onClick={() => setContent('tutorials')}>
                      <BookOpen size={23} />
                      {copy('home.button.tutorials', undefined, copy('home.text.guide_short'))}
                    </button>
                  )}
                  {data.config.show_support && data.config.support_url && (
                    <button title={copy('home.text.4164823b31')} onClick={support}>
                      <Headphones size={23} />
                      {copy('home.button.support', undefined, copy('home.text.support_short'))}
                    </button>
                  )}
                  {data.buttons.test_account && (
                    <button title={copy('home.text.9e3b609e32')} onClick={() => setTrial(true)}>
                      <Rocket size={23} />
                      {copy('home.button.trial', undefined, data.button_labels?.test_account || copy('home.text.trial_short'))}
                    </button>
                  )}
                </div>
                {!!data.config.links.length && (
                  <div className="ma-shortcuts">
                    {data.config.links.map((l) => (
                      <button key={l.url + l.label} onClick={() => openLink(l.url)}>
                        <ExternalLink size={19} />
                        {l.label}
                        <ArrowUpRight size={16} />
                      </button>
                    ))}
                  </div>
                )}
                {data.buttons.my_services && (
                  <div className="ma-grid">
                    <div className="ma-card ma-stat">
                      <ShieldCheck />
                      <small>{copy('home.text.8b6f037bce')}</small>
                      <b>{fa(active.length)}</b>
                    </div>
                    <div className="ma-card ma-stat">
                      <Server />
                      <small>{copy('home.text.3e1e89492d')}</small>
                      <b>
                        {active.some((s) => s.remaining_bytes === null)
                          ? copy('home.text.58c54168f8')
                          : gb(active.reduce((n, s) => n + (s.remaining_bytes || 0), 0))}
                      </b>
                    </div>
                  </div>
                )}
                {data.buttons.rules && (
                  <button className="ma-action" onClick={() => setContent('rules')}>
                    <ScrollText size={21} />
                    {copy('home.button.rules', undefined, 'قوانین استفاده')}
                    <ChevronLeft size={18} />
                  </button>
                )}
                {data.buttons.reseller_request && !partner && !panels.length && (
                  <button className="ma-action" onClick={() => setResellerJoin(true)}>
                    <Users size={20} />
                    {copy('home.button.reseller_request')}
                  </button>
                )}
                <MiniAppTracking
                  api={api}
                  refreshKey={refreshKey}
                  onSelect={(order) => {
                    setResumeOrder(order);
                    go('buy');
                  }}
                  onFunding={(kind, id) => setFunding({ kind, id })}
                />
              </section>
            ) : page === 'buy' ? (
              <section className="ma-store">
                {!plan && (
                  <>
                    <AlpineTitle
                      context={selectedCategory ? copy('home.button.tab_buy') : copy('home.text.category')}
                      title={
                        selectedCategory
                          ? copy('home.text.a162f5e489', undefined, copy('home.text.choose_plan'))
                          : copy('home.text.315c72aead')
                      }
                      back={() => {
                        if (selectedCategory) {
                          setCategory(null);
                          setChosen(null);
                        } else go('home');
                      }}
                    />
                    <MiniAppPurchaseSteps current={selectedCategory ? 1 : 0} />
                    {!selectedCategory ? (
                      <div className="ma-categories">
                        {categories.map((c, i) => (
                          <button
                            className="ma-category"
                            key={c.key}
                            onClick={() => {
                              setCategory(c.key);
                              setChosen(null);
                              setResumeOrder(null);
                              telegram.current?.HapticFeedback?.selectionChanged();
                            }}
                          >
                            <span className="ma-category-orb">
                              {i % 3 === 0 ? <Layers3 /> : i % 3 === 1 ? <Zap /> : <ShieldCheck />}
                            </span>
                            <span className="ma-category-copy">
                              <small style={c.badge_color ? { color: c.badge_color } : undefined}>
                                {c.type_label}
                              </small>
                              <h2>{c.title}</h2>
                            </span>
                            <span className="ma-category-bottom">
                              {c.plan_ids.length
                                ? copy('home.button.tariff_count', { count: fa(c.plan_ids.length) })
                                : copy('home.button.8df4b41b3d')}
                              <ChevronLeft size={18} />
                            </span>
                          </button>
                        ))}
                      </div>
                    ) : (
                      <PlanChoices
                        key={selectedCategory.key}
                        items={filtered}
                        category={selectedCategory.title}
                        onBack={() => {
                          setCategory(null);
                          setChosen(null);
                        }}
                        onChoose={(id) => {
                          setResumeOrder(null);
                          setChosen(id);
                        }}
                      />
                    )}
                    {!categories.length && (
                      <div className="ma-empty">
                        <Layers3 size={40} />
                        <p>{copy('home.text.8607357137')}</p>
                      </div>
                    )}
                  </>
                )}
                {plan && (
                  <MiniAppCheckout
                    key={String(plan.id) + ':' + (resumeOrder?.id || 'new')}
                    refreshKey={refreshKey}
                    initialOrder={resumeOrder || undefined}
                    plan={plan}
                    api={api}
                    onBack={() => {
                      setChosen(null);
                      setResumeOrder(null);
                    }}
                    onDelivered={(service) => {
                      setSelected({ ...service, checkout_delivery: true });
                      setError('');
                      void load();
                    }}
                  />
                )}
              </section>
            ) : page === 'services' ? (
              <section className="ma-configs">
                <AlpineTitle
                  context={copy('home.text.9d20a5d6c7', undefined, copy('home.text.subscription'))}
                  title={copy('home.text.3b4a484688')}
                  back={() => go('home')}
                />
                {searchbox}
                {services.length ? (
                  search(services).map(card)
                ) : (
                  <div className="ma-empty">
                    <Server size={40} />
                    <p>{copy('home.text.e423e92664')}</p>
                  </div>
                )}
                {services.length > 0 && !search(services).length && (
                  <div className="ma-empty">{copy('home.text.a2186438a0')}</div>
                )}
                {data.buttons.buy && (
                  <button className="ma-primary" onClick={startPurchase}>
                    <Plus />
                    {copy('home.button.purchase')}
                  </button>
                )}
              </section>
            ) : page === 'panels' ? (
              <section className="ma-panels">
                <AlpineTitle
                  context={copy('home.text.44e84e7aba', undefined, copy('home.button.tab_reseller'))}
                  title={copy('home.text.db20495cb7', undefined, copy('home.text.panels'))}
                  back={() => go('home')}
                />
                {panels.map((panel) => {
                  const volume = panel.billing_mode === 'volume';
                  return (
                    <article key={panel.id} className="ma-sales">
                      <div className="ma-sales-face" data-theme={panel.theme}>
                        <h2><bdi>{panel.username}</bdi></h2>
                        <small>{panel.server}</small>
                        <span className={'ma-badge ' + (panel.active && !panel.suspended ? '' : 'off')}>
                          {panel.active && !panel.suspended ? copy('home.text.6f63796667') : copy('home.text.d9ba416811')}
                        </span>
                        <small>{copy(volume ? 'home.text.volume' : 'home.text.balance')}</small>
                        <strong>{volume ? gb(panel.available_bytes || 0) : fa(panel.balance) + ' ' + copy('home.text.306eba5069')}</strong>
                        <small><bdi>{panel.holder || data.user.name}</bdi> · #{fa(panel.id)}</small>
                      </div>
                      <div className="ma-grid">
                        <button className="ma-primary"
                          disabled={!!panel.transition || !panel.active ||
                            (volume ? (panel.available_bytes || 0) < 1024 ** 3 : panel.balance <= 0)}
                          onClick={() => setPanelCreate(panel.id)}>
                          <Plus size={18} /> {copy('home.button.46e627cc25')}
                        </button>
                        <button className="ma-secondary" disabled={!!panel.transition}
                          onClick={() => setFunding({ kind: 'panel_wallet', panelId: panel.id })}>
                          <Coins size={18} /> {copy('wallet.button.d4a4aa9e38')}
                        </button>
                      </div>
                      {panel.suspended && <p className="ma-error">{copy('home.text.59af21c99e')}</p>}
                      <dl className="ma-card ma-ledger">
                        <div><dt><Layers3 />{copy('home.text.d68461d9f6')}</dt><dd>{gb(panel.traffic_bytes)}</dd></div>
                        <div><dt><ReceiptText />{copy('home.text.026e85dd54')}</dt><dd>{fa(panel.charged)} {copy('home.text.306eba5069')}</dd></div>
                        <div><dt><Gauge />{copy('home.text.rate')}</dt><dd>{fa(panel.gb_price)} {copy('home.text.306eba5069')}</dd></div>
                        <div><dt><Clock3 />{copy('home.text.hour_rate')}</dt><dd>{fa(panel.hourly_price)} {copy('home.text.306eba5069')}</dd></div>
                        <div><dt><Calendar />{copy('home.text.hours')}</dt><dd>{fa(panel.billable_seconds / 3600)}</dd></div>
                        <div><dt><Users />{copy('home.text.limit')}</dt><dd>{panel.max_users ? fa(panel.max_users) : copy('home.text.58c54168f8')}</dd></div>
                      </dl>
                      {panel.login_url && (
                        <button className="ma-text ma-open-panel" onClick={() => openLink(panel.login_url)}>
                          <ExternalLink size={18} />{copy('home.button.08523c24ae', undefined, copy('home.button.open_panel'))}
                        </button>
                      )}
                    </article>
                  );
                })}
                <p className="ma-muted">{copy('home.text.90165ef9e6')}</p>
                {!panels.length && <p className="ma-muted">{copy('home.text.4e513ba0a7')}</p>}
              </section>
            ) : page === 'reseller' && partner ? (
              <section className="ma-partner-page" data-metered={payg}>
                <AlpineTitle
                  context={copy('home.text.c54b8bee56', undefined, copy('home.text.sales'))}
                  title={copy('home.text.8c4ff8e20c', undefined, copy(payg ? 'home.text.metered' : 'home.text.partner'))}
                  back={() => go('home')}
                />
                <div className="ma-inventory">
                  <span className={'ma-badge ' + (partner.active ? '' : 'off')}>
                    {partner.active ? copy('home.text.349800a698') : copy('home.text.179823c5b4')}
                  </span>
                  <small>{payg ? copy('home.text.3a9c2c3c5e') : copy('home.text.volume')}</small>
                  <strong>{payg ? fa(partner.wallet_balance_irt || 0) + ' ' + copy('home.text.306eba5069') : gb(partner.available_bytes)}</strong>
                  {!payg && (
                    <CapacityBar remaining={partner.available_bytes / Math.max(partner.available_bytes + partner.reserved_bytes, 1) * 100} />
                  )}
                </div>
                <div className="ma-card ma-allocation">
                  <div>
                    <Database size={18} />
                    <span><small>{payg ? copy('home.text.f41e4ce483') : copy('home.text.allowance')}</small>
                    <b>{gb(payg ? partner.used_bytes : partner.reserved_bytes)}</b></span>
                  </div>
                  <div>
                    <CalendarDays size={18} /><span><small>{copy('home.text.validity')}</small>
                    <b>{days(partner.expires_at) === null ? copy('home.text.975a84eddd') :
                      copy('home.text.days_remaining', { days: fa(days(partner.expires_at)!) })}</b></span>
                  </div>
                </div>
                <div className="ma-grid">
                  <button
                    className="ma-primary"
                    disabled={busy || !partnerCanBuild}
                    onClick={() => setNativeAction({ action: 'create', reseller: true })}
                  >
                    <Plus size={19} />
                    {copy('home.button.46e627cc25')}
                  </button>
                  <button
                    className="ma-secondary"
                    disabled={busy || (!partner.active && !payg)}
                    onClick={() => setFunding({ kind: payg ? 'reseller_wallet' : 'reseller_package' })}
                  >
                    <Wallet size={19} />
                    {payg ? copy('home.button.ea3291e63c') : copy('home.button.016013349e')}
                  </button>
                </div>
                {payg && (
                  <div className="ma-card">
                    <h2>{copy('home.text.320ed15f5a')}</h2>
                    {(partner.tariffs || []).map((t) => (
                      <div className="ma-row ma-muted" key={t.server_id}>
                        <span>{t.server_name}</span>
                        <b>
                          {fa(t.rate_irt_per_gb)} {copy('home.text.ee5af5d1f3')}
                        </b>
                      </div>
                    ))}
                    <p className="ma-muted">
                      {copy('home.text.bd21617800')}{' '}
                      {partner.last_settlement
                        ? new Date(partner.last_settlement).toLocaleString('fa-IR')
                        : copy('home.text.54e41c8e3b')}
                    </p>
                    <small>{copy('home.text.f104f3e8e7')}</small>
                  </div>
                )}
                <div className="ma-section">
                  <h2><Users size={20} /> {copy('home.text.f6b1931dab')}</h2>
                </div>
                {searchbox}
                {partner.services.length ? (
                  search(partner.services).map(card)
                ) : (
                  <div className="ma-empty">
                    <Users size={42} />
                    <p>{copy('home.text.109c2d8b3c')}</p>
                  </div>
                )}
                {partner.services.length > 0 && !search(partner.services).length && (
                  <div className="ma-empty">{copy('home.text.a2186438a0')}</div>
                )}
                <div className="ma-grid">
                  <div className="ma-card ma-stat">
                    <Users />
                    <small>{copy('home.text.6bd75dc4bd')}</small>
                    <b>{fa(partner.services.length)}</b>
                  </div>
                  <div className="ma-card ma-stat">
                    <ShieldCheck />
                    <small>{copy('home.text.f6cea64de6')}</small>
                    <b>{fa(partner.services.filter((s) => s.active).length)}</b>
                  </div>
                </div>
                <p className="ma-muted">
                  {payg ? copy('home.text.dd48ba3ebd') : copy('home.text.04f337aec5')} · {date(partner.expires_at)}
                  {!payg && <> · {gb(partner.used_bytes)} {copy('home.text.f41e4ce483')}</>}
                </p>
              </section>
            ) : (
              <section className="ma-account">
                <AlpineTitle
                  context={copy('home.text.a6ad050aa4', undefined, copy('home.text.personal'))}
                  title={copy('home.text.9b93495188')}
                  back={() => go('home')}
                />
                <div className="ma-balance">
                  <div>
                    <small>{copy('home.text.293640f9d7')}</small>
                    <strong>
                      {fa(data.user.balance || 0)} <small>{copy('home.text.306eba5069')}</small>
                    </strong>
                  </div>
                  {data.buttons.wallet_topup && (
                    <button className="ma-small-primary" disabled={busy}
                      onClick={() => setFunding({ kind: 'wallet_topup' })}>
                      <Plus />
                      {copy('home.button.top_up')}
                    </button>
                  )}
                </div>
                <h2 className="ma-section"><ReceiptText size={20} /> {copy('home.text.d91f6a6d19')}</h2>
                {data.orders.length > 0 && data.orders.length % 20 === 0 && (
                  <button
                    className="ma-text"
                    onClick={async () => {
                      const cursor = data.orders[data.orders.length - 1].id;
                      try {
                        const r = await api<Snapshot>('/session?before=' + cursor);
                        if (!r.orders.length) setNotice('به انتهای فهرست رسیدید.');
                        setData((old) =>
                          old && old.orders.at(-1)?.id === cursor
                            ? { ...old, orders: [...old.orders, ...r.orders] }
                            : old,
                        );
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  >
                    سفارش‌های قدیمی‌تر
                  </button>
                )}
                {data.orders.length ? (
                  <ul className="ma-card ma-history">
                    {data.orders.map((o) => (
                      <li key={o.id} className="ma-row">
                        <span className="ma-tile">
                          <ReceiptText size={20} />
                        </span>
                        <div>
                          <b>
                            {copy('home.text.bea6a97262')} {fa(o.id)}
                          </b>
                          <small>
                            {date(o.created_at)} · {fa(o.amount)} {copy('home.text.306eba5069')}
                          </small>
                        </div>
                        <span className="ma-badge" data-status={o.status}>
                          {(
                            {
                              paid: copy('home.text.8a4c21182f'),
                              pending: copy('home.text.9e439812c2'),
                              rejected: copy('home.text.8be271e089'),
                              failed: copy('home.text.fb873d2e37'),
                              approved: copy('home.text.e962ebdc45'),
                              cancelled: copy('home.text.57ab5550d8'),
                            } as Record<string, string>
                          )[o.status] || copy('home.text.d0fc541fe9')}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="ma-empty">{copy('home.text.e0cbf712cf')}</div>
                )}
              </section>
            )}
            <footer className="ma-footnote">
              {copy('home.text.sync_time', {
                time: new Date(data.synced_at).toLocaleTimeString('fa-IR', {
                  hour: '2-digit',
                  minute: '2-digit',
                }),
              })}
              <br />
              {copy('home.text.33d4065095')}
            </footer>
            <nav className="ma-nav" aria-label={copy('home.text.6b5b757f24')}>
              {tabs.map((t) => (
                <button
                  key={t.id}
                  data-tab={t.id}
                  aria-current={page === t.id ? 'page' : undefined}
                  className={page === t.id ? 'active' : ''}
                  onClick={() => go(t.id)}
                >
                  <t.icon size={21} />
                  <span>{t.label}</span>
                </button>
              ))}
            </nav>
          </>
        )}
        {busy && (
          <div role="status" className="ma-working">
            <RefreshCw className="ma-spin" size={16} />
            {copy('home.text.441def3dc4')}
          </div>
        )}
        {qr && (
          <div
            className="ma-modal"
            role="dialog"
            aria-modal="true"
            aria-label={copy('home.text.0e69b93731')}
            onClick={() => setQr('')}
          >
            <div onClick={(e) => e.stopPropagation()}>
              <button className="ma-icon" aria-label={copy('home.text.d4a14fa869')} onClick={() => setQr('')}>
                <X />
              </button>
              <h2>{copy('home.text.b7dd387d8f')}</h2>
              <img src={qr} alt={copy('home.text.7525e88fbd')} />
              <p>{copy('home.text.cd0d36fecf')}</p>
            </div>
          </div>
        )}
      </main>
    </MiniAppCopyContext.Provider>
  );
}
