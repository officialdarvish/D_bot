'use client';

import {createContext, useContext, useLayoutEffect, useRef, useState} from 'react';

import {useUiLanguage} from '@/lib/ui-language';
import {Wallet,ShoppingCart,Users,Server,Package,Gift,Layers,CreditCard,Percent,
  Timer,Shield,Monitor,Crown,Globe,Router,Cloud,Bot,KeyRound,Settings,Smartphone,
  Cpu,MemoryStick,HardDrive,ChartLine,Send} from 'lucide-react';
import brand from '@/public/d-bot-logo.png';
import './modern-panel.css';

import {fetchJson,submitForm} from '@/lib/api';
import {Check} from 'lucide-react';
import './palette.css';
import './controls.css';

import catalog from '@/lib/panel-themes.json';
import artwork from './modern-art.webp';

export const ModernPanel = createContext(false);
export const Appearance = createContext('dark');
const themes: Record<string,{name:string;layout:string}> = catalog;

// Keep a local draft separate from the server preference. A late refresh
// must never undo a successful save or replace a preview in another tab.
let revision=0;
let draft:string|undefined;
function commitAppearance(id:string){
  if(!Object.hasOwn(themes,id))return;
  revision++;
  document.documentElement.dataset.savedAppearance=id;
  if(!draft)applyAppearance(id);
  window.dispatchEvent(new Event('dbot-saved-appearance'));
}
function applyAppearance(id:string) {
  if(!Object.hasOwn(themes,id))id='dark';
  const root=document.documentElement;
  root.dataset.appearance=id;
  root.dataset.dbotTheme=themes[id].layout==='classic'?'classic':'modern';
  if(themes[id].layout==='palette')root.dataset.palette=id;
  else delete root.dataset.palette;
  const background=getComputedStyle(root).getPropertyValue('--bg').trim();
  if(background)document.querySelector('meta[name="theme-color"]')?.setAttribute('content',background);
  document.querySelector('meta[name="color-scheme"]')?.setAttribute('content',id==='light'?'light':'dark');
  window.dispatchEvent(new Event('dbot-appearance'));
}

export function usePanelTheme() {
  // The static export does not know the server preference. Keep its markup
  // distinguishable until the document theme has been read before paint.
  const [resolved,setId]=useState<string>();
  const id=resolved ?? 'dark';
  useLayoutEffect(()=>{
    if(location.pathname.includes('/setup/options/')) {setId('classic');return}
    const root=document.documentElement;
    const sync=()=>setId(root.dataset.appearance||'dark');
    window.addEventListener('dbot-appearance',sync);
    const initial=root.dataset.appearance||root.dataset.palette||'dark';
    root.dataset.savedAppearance ||= initial;
    applyAppearance(initial);
    let request:AbortController|undefined;
    async function refresh(){
      if(document.hidden)return;
      request?.abort();
      const controller=request=new AbortController();
      const before=revision;
      try{
        const result=await fetchJson<{theme:string}>('/login/appearance',controller.signal);
        if(!controller.signal.aborted&&before===revision&&result.theme!==root.dataset.savedAppearance)
          commitAppearance(result.theme);
      }catch{/* Keep the last known theme if the server is unreachable. */}
    }
    const restored=(event:PageTransitionEvent)=>{if(event.persisted)void refresh()};
    const channel=typeof BroadcastChannel==='function'?new BroadcastChannel('dbot-theme'):null;
    if(channel)channel.onmessage=refresh;
    document.addEventListener('visibilitychange',refresh);
    window.addEventListener('pageshow',restored);
    window.addEventListener('focus',refresh);
    return ()=>{
      request?.abort();channel?.close();
      window.removeEventListener('dbot-appearance',sync);
      document.removeEventListener('visibilitychange',refresh);
      window.removeEventListener('pageshow',restored);
      window.removeEventListener('focus',refresh);
    };
  },[]);
  return {id,pending:resolved===undefined,modern:themes[id].layout!=='classic'};
}

export function ThemePage({onAuth}:{onAuth:(value:boolean)=>void}) {
  const fa=useUiLanguage().language==='fa';
  const [saved,setSaved]=useState<string>();
  const [choice,choose]=useState('dark');
  const [message,notify]=useState('');
  const [pending,setPending]=useState(false);
  const dirty=saved!==choice;
  const committed=useRef('dark');
  useLayoutEffect(()=>{
    const root=document.documentElement;
    const update=()=>{
      const id=root.dataset.savedAppearance||root.dataset.appearance||'dark';
      committed.current=id;
      setSaved(id);
      if(!draft)choose(id);
    };
    update();
    window.addEventListener('dbot-saved-appearance',update);
    return ()=>{
      window.removeEventListener('dbot-saved-appearance',update);
      draft=undefined;
      applyAppearance(committed.current);
    };
  },[]);
  function preview(id:string){
    draft=id===committed.current?undefined:id;
    applyAppearance(id);
    choose(id);notify('');
  }
  async function save(){
    setPending(true);
    try{
      await submitForm('/admin/api/v2/theme',{theme:choice});
      if(draft===choice)draft=undefined;
      commitAppearance(choice);
      if(typeof BroadcastChannel==='function'){
        const channel=new BroadcastChannel('dbot-theme');
        channel.postMessage('refresh');
        channel.close();
      }
      notify(fa?'تم ذخیره شد':'Theme saved');
    }catch(err){
      if((err as Error).message==='AUTH_REQUIRED')onAuth(true);
      else notify(fa?'ذخیره انجام نشد':'Could not save theme');
    }finally{setPending(false)}
  }
  if(!saved)return null;
  return <section className="appearance" data-no-i18n="true">
    <h2>{fa?'تم':'Theme'}</h2>
    <p>{fa?'ظاهر پنل و صفحه ورود را انتخاب کنید.':'Choose the appearance of the panel and sign-in page.'}</p>
    {[true,false].map(previous=>{
      const heading=previous?(fa?'تم‌های قبلی':'Previous themes'):(fa?'تم‌های دیگر':'Other themes');
      const options=Object.entries(themes).filter(([,theme])=>(theme.layout!=='palette')===previous);
      if(!options.length)return null;
      return <section key={heading} aria-label={heading}>
        <h3>{heading}</h3>
        <div className="swatches">{options.map(([id,{name,layout}])=>
          <button key={id} type="button" data-palette={id} disabled={pending} aria-pressed={id===choice}
            onClick={()=>preview(id)}>
            <span className="mini" aria-hidden="true"><i/><i/><i/><i/></span>
            <bdi>{name}</bdi>
            {layout==='classic'&&<span> · {fa?'کلاسیک':'Classic'}</span>}
            {layout==='modern'&&<span> · {fa?'مدرن':'Modern'}</span>}
            {id===choice&&<Check size={18}/>}
          </button>)}</div>
      </section>
    })}
    <div className="theme-save-bar"><p role="status">{fa?'تم فعال':'Active theme'} · {themes[saved].name} · {dirty?(fa?'تغییرات ذخیره نشده':'Unsaved changes'):''} {message}</p>
    <div className="palette-actions">
      <button className="btn primary" disabled={!dirty||pending} onClick={save}>{fa?'ذخیره تم':'Save Theme'}</button>
      <button className="btn" disabled={!dirty||pending} onClick={()=>preview(saved)}>{fa?'انصراف':'Cancel'}</button>
    </div></div>
  </section>;
}

export function BrandImage() {
  return <img className="db-brand-image" src={brand.src} alt="D BOT" width={64} height={64} decoding="async"/>;
}

// Clip illustrations at the transparent gutters of the original 1254 × 1254 sprite.
const rows = [16,270,515,749,997,1236];
const columns = [
  [17,267,508,755,1003,1250], [12,257,504,749,1007,1246],
  [15,259,498,750,1005,1244], [6,269,506,753,1000,1247],
  [13,264,506,749,993,1247],
];
const symbols = {
  wallet:Wallet,orders:ShoppingCart,users:Users,servers:Server,package:Package,
  gift:Gift,layers:Layers,payment:CreditCard,discount:Percent,trial:Timer,
  shield:Shield,display:Monitor,crown:Crown,globe:Globe,router:Router,
  cloud:Cloud,bot:Bot,key:KeyRound,settings:Settings,phone:Smartphone,
  cpu:Cpu,ram:MemoryStick,disk:HardDrive,graph:ChartLine,telegram:Send,
};
export type Artwork = keyof typeof symbols;
export function Crystal({name}: {name:Artwork}) {
  if(useContext(Appearance)==='modern')return <OriginalArtwork name={name}/>;
  const Icon=symbols[name];
  return <span className="db-crystal" aria-hidden="true"><Icon/></span>;
}

function OriginalArtwork({name}: {name:Artwork}) {
  const index = Object.keys(symbols).indexOf(name);
  const x = index % 5, y = Math.floor(index / 5);
  const left = columns[y][x], top = rows[y];
  const w = columns[y][x+1]-left, h = rows[y+1]-top;
  return <span className="db-crystal" aria-hidden="true" style={{aspectRatio:`${w} / ${h}`}}>
    <img alt="" draggable={false} src={artwork.src} decoding="async" style={{
      width:`${125400/w}%`, height:`${125400/h}%`,
      left:`${-100*left/w}%`, top:`${-100*top/h}%`,
    }}/>
  </span>;
}

export function SectionTabs({label,items,selected,onSelect}: {
  label:string; items:readonly string[]; selected:number; onSelect:(index:number)=>void;
}) {
  return <div className="db-section-tabs" role="group" data-no-i18n="true" aria-label={label}>
    {items.map((item,index)=><button key={index} type="button" aria-pressed={selected===index}
      onClick={()=>onSelect(index)}>{item}</button>)}
  </div>;
}
