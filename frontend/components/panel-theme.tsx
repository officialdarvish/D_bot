'use client';

import {createContext, useEffect, useLayoutEffect, useRef, useState} from 'react';

import {useUiLanguage} from '@/lib/ui-language';
import {Wallet,ShoppingCart,Users,Server,Package,Gift,Layers,CreditCard,Percent,
  Timer,Shield,Monitor,Crown,Globe,Router,Cloud,Bot,KeyRound,Settings,Smartphone,
  Cpu,MemoryStick,HardDrive,ChartLine,Send} from 'lucide-react';
import brand from '@/public/d-bot-logo.png';
import './modern-panel.css';

import {submitForm} from '@/lib/api';
import {Check} from 'lucide-react';
import './palette.css';

export const ModernPanel = createContext(false);
export function usePanelTheme() {
  const [modern,setModern]=useState(true);
  useEffect(()=>{
    if(location.pathname.includes('/setup/options/')) {setModern(false);return}
    const root=document.documentElement;
    root.dataset.dbotTheme='modern';
    root.dataset.palette ||= 'dark';
  },[]);
  return {modern};
}

const palettes = {
  dark:'D Dark Pro', light:'Light', amoled:'AMOLED Black',
  midnight:'Midnight Blue', emerald:'Emerald', royal:'Royal Purple'
};
export function ThemePage({onAuth}:{onAuth:(value:boolean)=>void}) {
  const fa=useUiLanguage().language==='fa';
  const [saved,setSaved]=useState('dark');
  const [choice,choose]=useState('dark');
  const [message,notify]=useState('');
  const [pending,setPending]=useState(false);
  const dirty=saved!==choice;
  const committed=useRef('dark');
  useLayoutEffect(()=>{
    const root=document.documentElement;
    const initial=root.dataset.palette||'dark';
    committed.current=initial;
    setSaved(initial);choose(initial);
    return ()=>{root.dataset.palette=committed.current};
  },[]);
  function preview(id:string){
    document.documentElement.dataset.palette=id;
    choose(id);notify('');
  }
  async function save(){
    setPending(true);
    try{
      await submitForm('/admin/api/v2/theme',{theme:choice});
      committed.current=choice;
      document.documentElement.dataset.palette=choice;
      setSaved(choice);
      notify(fa?'تم ذخیره شد':'Theme saved');
    }catch(err){
      if((err as Error).message==='AUTH_REQUIRED')onAuth(true);
      else notify(fa?'ذخیره انجام نشد':'Could not save theme');
    }finally{setPending(false)}
  }
  return <section className="appearance" data-no-i18n="true">
    <h2>{fa?'تم':'Theme'}</h2>
    <p>{fa?'ظاهر پنل و صفحه ورود را انتخاب کنید.':'Choose the appearance of the panel and sign-in page.'}</p>
    <div className="swatches">{Object.entries(palettes).map(([id,name])=>
      <button key={id} data-palette={id} disabled={pending} aria-pressed={id===choice}
        onClick={()=>preview(id)}>
        <span className="mini" aria-hidden="true"><i/><i/><i/><i/></span>
        {name} {id===choice&&<Check size={18}/>}
      </button>)}</div>
    <p role="status">{fa?'تم فعال':'Active theme'} · {palettes[saved as keyof typeof palettes]} · {dirty?(fa?'تغییرات ذخیره نشده':'Unsaved changes'):''} {message}</p>
    <div className="palette-actions">
      <button className="btn primary" disabled={!dirty||pending} onClick={save}>{fa?'ذخیره تم':'Save Theme'}</button>
      <button className="btn" disabled={!dirty||pending} onClick={()=>preview(saved)}>{fa?'انصراف':'Cancel'}</button>
    </div>
  </section>;
}

export function BrandImage() {
  return <img className="db-brand-image" src={brand.src} alt="D BOT" width={64} height={64} decoding="async"/>;
}

const symbols = {
  wallet:Wallet,orders:ShoppingCart,users:Users,servers:Server,package:Package,
  gift:Gift,layers:Layers,payment:CreditCard,discount:Percent,trial:Timer,
  shield:Shield,display:Monitor,crown:Crown,globe:Globe,router:Router,
  cloud:Cloud,bot:Bot,key:KeyRound,settings:Settings,phone:Smartphone,
  cpu:Cpu,ram:MemoryStick,disk:HardDrive,graph:ChartLine,telegram:Send,
};
export type Artwork = keyof typeof symbols;
export function Crystal({name}: {name:Artwork}) {
  const Icon=symbols[name];
  return <span className="db-crystal" aria-hidden="true"><Icon/></span>;
}

export function SectionTabs({label,items,selected,onSelect}: {
  label:string; items:readonly string[]; selected:number; onSelect:(index:number)=>void;
}) {
  return <div className="db-section-tabs" role="group" data-no-i18n="true" aria-label={label}>
    {items.map((item,index)=><button key={index} type="button" aria-pressed={selected===index}
      onClick={()=>onSelect(index)}>{item}</button>)}
  </div>;
}
