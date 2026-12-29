'use client';
import {useState} from 'react';
import {ChevronDown,Layers3,Server,ShieldCheck} from 'lucide-react';
import {useUiLanguage} from '@/lib/ui-language';
import './trial-routes.css';

type Target={server_id:number;inbound_ids:number[]};
type Destination={id:number;name:string;provider:string;active:boolean;inbounds:{id:number;name:string}[]};
type Category={id:number;name:string;active:boolean;enabled:boolean;stale?:boolean;servers:Destination[];targets:Target[]};
export type TrialType={id:string;name:string;enabled:boolean;categories:Category[]};

export function serializeRoutes(types:TrialType[]) {
  return JSON.stringify(types.map(({id,enabled,categories})=>({id,enabled,categories:categories.map(
    c=>({id:c.id,enabled:c.enabled,targets:c.targets.map(({server_id,inbound_ids})=>({server_id,inbound_ids}))})
  )})));
}

export function TrialRoutes({types,onChange,configured}:{types:TrialType[];onChange:(value:TrialType[])=>void;configured:boolean}) {
  const fa=useUiLanguage().language==='fa';
  const t=(en:string,faText:string)=>fa?faText:en;
  const [selected,setSelected]=useState('');
  const current=types.find(x=>x.id===selected)||types[0];
  const [open,setOpen]=useState<Record<string,boolean>>({});
  function change(patch:Partial<TrialType>) {
    onChange(types.map(x=>x.id===current.id?{...x,...patch}:x));
  }
  function edit(cat:Category,patch:Partial<Category>) {
    change({categories:current.categories.map(c=>c.id===cat.id?{...c,...patch}:c)});
  }
  function toggle(cat:Category,server:Destination,target?:Target) {
    const rest=cat.targets.filter(x=>x.server_id!==server.id);
    const ids=server.inbounds.length===1?[server.inbounds[0].id]:[];
    edit(cat,{targets:target?rest:[...rest,{server_id:server.id,inbound_ids:ids}]});
  }
  function toggleInbound(cat:Category,server:Destination,target:Target,id:number) {
    const ids=target.inbound_ids.includes(id)?target.inbound_ids.filter(i=>i!==id):
      server.provider==='rebecca'?[id]:[...target.inbound_ids,id];
    edit(cat,{targets:cat.targets.map(x=>x.server_id===server.id?{...x,inbound_ids:ids}:x)});
  }
  return <section className="card tr-editor" data-no-i18n="true" dir={fa?'rtl':'ltr'}>
    <div className="tr-heading"><Layers3 size={21}/><h2>{t('Trial catalogue','کاتالوگ اکانت تست')}</h2>
      <span className="badge">{t('Independent of sales','مستقل از فروش')}</span></div>
    <p className="muted">{t('Enable a type and its categories. One account is created on the first eligible server in selection order.',
      'نوع سرویس و دسته‌های مجاز را فعال کنید. فقط یک حساب، روی اولین سرور مجاز به ترتیب انتخاب شما ساخته می‌شود.')}</p>
    {!configured&&<p className="tr-note">{t('Matching previous targets are preselected. Categories remain off until you enable and save them.',
      'مقصدهای سازگار از تنظیمات قبلی انتخاب شده‌اند. دسته‌ها تا فعال‌سازی و ذخیرهٔ شما خاموش می‌مانند.')}</p>}
    {!current?<div className="empty">{t('No active service types. Check the catalogue first.','نوع سرویس فعالی پیدا نشد. ابتدا کاتالوگ را بررسی کنید.')}</div>:<>
      <div className="tr-types" role="group" aria-label={t('Service type','نوع سرویس')}>
        {types.map(x=><button type="button" className={'btn '+(x.id===current.id?'primary':'')} key={x.id}
          aria-pressed={x.id===current.id} onClick={()=>setSelected(x.id)}>
          <span className={'tr-dot '+(x.enabled?'on':'')} aria-label={x.enabled?t('Enabled','فعال'):t('Disabled','غیرفعال')}/>
          <bdi>{x.name}</bdi><small>{x.categories.filter(c=>c.enabled).length} / {x.categories.length}</small></button>)}
      </div>
      <label className="tr-enable"><input type="checkbox" checked={current.enabled} onChange={e=>change({enabled:e.target.checked})}/>
        {t('Show this service type in trials','نمایش این نوع سرویس در منوی تست')}<bdi>{current.name}</bdi></label>
      {!current.categories.length&&<p className="muted">{t('No linked public categories.','هیچ دسته‌ای با سرور عمومی مرتبط پیدا نشد.')}</p>}
      {current.categories.map((cat,index)=>{
        const key=current.id+'-'+cat.id;
        const expanded=open[key]??index===0;
        const allowed=cat.active&&cat.servers.some(s=>s.active&&(s.provider==='mikrotik'||s.inbounds.length>0));
        const active=allowed&&current.enabled&&cat.enabled&&cat.targets.some(x=>x.inbound_ids.length>0||cat.servers.find(s=>s.id===x.server_id)?.provider==='mikrotik');
        return <div className={'tr-cat '+(active?'on':'')} key={key}>
          <div className="tr-row">
            <label><input type="checkbox" disabled={!allowed} checked={cat.enabled} onChange={e=>{
              edit(cat,{enabled:e.target.checked,stale:false});
              if(e.target.checked)setOpen({...open,[key]:true});
            }}/><bdi>{cat.name}</bdi></label>
            <span className={'badge '+(active?'green':!allowed?'red':'yellow')}>{!cat.active?t('Inactive in catalogue','غیرفعال در کاتالوگ'):!allowed?t('No eligible server','بدون مقصد مجاز'):active?t('Active','فعال'):t('Off for trials','تست غیرفعال')}</span>
            <button type="button" aria-expanded={expanded} className="btn" onClick={()=>setOpen({...open,[key]:!expanded})}>
              <Server size={15}/>{t('Servers','سرورها')} ({cat.targets.length}) <ChevronDown size={16}/></button>
          </div>
          {cat.stale&&<p className="tr-note">{t('A saved destination changed. Review before enabling again.','مقصد قبلی تغییر کرده است. قبل از فعال‌سازی دوباره بررسی کنید.')}</p>}
          {expanded&&cat.servers.map(server=>{
            const target=cat.targets.find(x=>x.server_id===server.id);
            const available=server.active&&(server.provider==='mikrotik'||server.inbounds.length>0);
            return <div className="tr-server" key={server.id}>
              <label><input type="checkbox" checked={!!target} disabled={!available||!cat.active} onChange={()=>toggle(cat,server,target)}/>
                <bdi>{server.name}</bdi><small dir="ltr">{server.provider.toUpperCase()}</small>
                {target&&<span className="badge">{t('Priority','اولویت')} {cat.targets.indexOf(target)+1}</span>}
                {!available&&<span className="muted">{server.active?t('Refresh server inbounds','ورودی‌ها را از سرور تازه‌سازی کنید'):t('Inactive','غیرفعال')}</span>}
              </label>
              {target&&server.provider!=='mikrotik'&&<div className="tr-inbounds">
                <small><ShieldCheck size={15}/>{server.provider==='rebecca'?t('One service','یک سرویس'):t('Allowed inbounds / groups','ورودی‌ها و گروه‌های مجاز')}</small>
                {server.inbounds.map(x=><label key={x.id} className={target.inbound_ids.includes(x.id)?'on':''}>
                  <input type="checkbox" checked={target.inbound_ids.includes(x.id)} onChange={()=>toggleInbound(cat,server,target,x.id)}/>
                  <bdi>{x.name}</bdi>
                </label>)}
              </div>}
            </div>;
          })}
        </div>;
      })}
    </>}
  </section>;
}
