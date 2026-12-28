'use client';

import {createContext, useEffect, useState} from 'react';
import {ChevronDown, Palette} from 'lucide-react';
import {useUiLanguage} from '@/lib/ui-language';
import artwork from './modern-art.webp';
import brand from '@/public/d-bot-logo.png';
import './modern-panel.css';

const storageKey = 'dbot.panel.theme';
type Theme = 'classic' | 'modern';
export const ModernPanel = createContext(false);

export function usePanelTheme() {
  const [theme, setTheme] = useState<Theme>('classic');
  useEffect(() => {
    // The setup wizard embeds admin pages with its own layout.
    if (location.pathname.includes('/setup/options/')) return;
    const apply = (value:string|null) => setTheme(value === 'modern' ? 'modern' : 'classic');
    try { apply(localStorage.getItem(storageKey)); } catch { /* Storage may be disabled. */ }
    const sync = (event:StorageEvent) => {
      if (event.key === storageKey || event.key === null) apply(event.newValue);
    };
    window.addEventListener('storage',sync);
    return () => window.removeEventListener('storage',sync);
  }, []);
  // Native admin portals mount outside the shell.
  useEffect(() => {
    if (theme !== 'modern') return;
    document.documentElement.dataset.dbotTheme = theme;
    return () => { delete document.documentElement.dataset.dbotTheme; };
  },[theme]);
  function select(next:Theme) {
    setTheme(next);
    try { localStorage.setItem(storageKey,next); } catch { /* Keep this tab usable. */ }
  }
  return {theme,select,modern:theme==='modern'};
}

export function ThemePicker({theme,select}: ReturnType<typeof usePanelTheme>) {
  const fa = useUiLanguage().language==='fa';
  const label = fa?'تم پنل':'Panel theme';
  return <label className="db-theme-picker" data-no-i18n="true" title={label}>
    <Palette size={17} aria-hidden="true"/>
    <select value={theme} aria-label={label} onChange={e=>select(e.target.value==='modern'?'modern':'classic')}>
      <option value="classic">{fa?'کلاسیک':'Classic'}</option>
      <option value="modern">{fa?'مدرن':'Modern'}</option>
    </select>
    <ChevronDown size={14} aria-hidden="true"/>
  </label>;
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
const symbols = [
  'wallet','orders','users','servers','package',
  'gift','layers','payment','discount','trial',
  'shield','display','crown','globe','router',
  'cloud','bot','key','settings','phone',
  'cpu','ram','disk','graph','telegram',
] as const;
export type Artwork = typeof symbols[number];
export function Crystal({name}: {name:Artwork}) {
  const index = symbols.indexOf(name);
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
