"""Native Mini App reseller operations and configuration controls."""
import asyncio,logging,uuid
from datetime import datetime,timedelta
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select, update
from app.api.miniapp import customer,reseller_context,reseller_service,owned_service,service_data,telegram_bot,require_button
from app.database.session import SessionLocal
from app.database.models import User,Server,Plan,ClientService,ResellerAccount,ResellerPackage,MiniAppOperation,ResellerServiceActivity
from app.services.reseller_billing import server_allows,is_payg
from app.services.miniapp_runtime import native_event,NativeState
from app.services.live_pricing import plan_price_label
from app.services.trial_policy import trial_enabled
from app.services import trial_catalog
from sqlalchemy.exc import IntegrityError
from app.xui.client import SanaeiNodeApplyUnconfirmed

router=APIRouter(prefix='/api/miniapp',tags=['Mini App native actions'])
log=logging.getLogger(__name__)

class Action(BaseModel):
    key:uuid.UUID
    action:str
    service_id:int|None=Field(default=None,gt=0)
    server_id:int|None=Field(default=None,gt=0)
    username:str=Field(default='',max_length=32)
    volume:float=Field(default=1,gt=0,le=1000000,allow_inf_nan=False)
    days:int=Field(default=30,gt=0,le=3650)
    hwid_limit:int=Field(default=0,ge=0,le=10)
    confirmed:bool=False

async def operation_view(s,op):
    result=dict(op.result or {})
    if result.get('service_id') and op.status=='done':
        svc=await s.get(ClientService,result['service_id'])
        if svc and svc.user_id==op.user_id:
            plan=await s.get(Plan,svc.plan_id) if svc.plan_id else None
            server=await s.get(Server,svc.server_id)
            result['service']={**service_data(svc,plan,server),'reseller':bool(svc.reseller_id)}
    if op.kind=='trial' and op.status=='done':
        services=[]
        for sid in result.get('service_ids',[]):
            svc=await s.get(ClientService,sid)
            from app.services.service_grace import visible_in_my_services
            if svc and svc.user_id==op.user_id and not svc.reseller_id and not svc.plan_id and visible_in_my_services(svc):
                server=await s.get(Server,svc.server_id)
                services.append({**service_data(svc,None,server),'title':'اکانت تست','source_label':'اکانت تست'})
        result['services']=services
    return dict(id=op.id,kind=op.kind,status=op.status,result=result,created_at=op.created_at.isoformat()+'Z')

@router.get('/operations/{oid}')
async def operation(oid:int,user=Depends(customer)):
    async with SessionLocal() as s:
        op=await s.get(MiniAppOperation,oid)
        if not op or op.user_id!=user.id:raise HTTPException(404,'عملیات پیدا نشد.')
        return await operation_view(s,op)

async def trial_access():
    from app.api.miniapp import get_setting_value
    await require_button('test_account')
    async with SessionLocal() as s:
        if not await trial_catalog.miniapp_visible(s):
            raise HTTPException(403,'دریافت اکانت تست در مینی‌اپ غیرفعال است.')
    if not trial_enabled(True, await get_setting_value('test_account_button_visible','1'), await get_setting_value('test_account_enabled','1')):
        raise HTTPException(403,'دریافت اکانت تست غیرفعال است.')


@router.get('/trial')
async def trial_info(user=Depends(customer)):
    from app.api.miniapp import settings
    from app.database.models import TestAccountUsage
    from app.bot.handlers.public.test_account import latest
    await trial_access()
    async with SessionLocal() as s:
        used=bool(await s.scalar(select(TestAccountUsage.id).where(TestAccountUsage.telegram_id==user.telegram_id)))
        values=await trial_catalog.snapshot(s)
        try:
            volume,days=trial_catalog.parameters(values)
        except trial_catalog.TrialUnavailable:
            raise HTTPException(403,'دریافت اکانت تست غیرفعال است.')
        options=await trial_catalog.catalogue(s,values=values)
        op=await latest(s,user.id)
        operation=await operation_view(s,op) if op else None
        rows=(await s.execute(select(ClientService,Server).outerjoin(Server,ClientService.server_id==Server.id).where(
            ClientService.user_id==user.id,ClientService.reseller_id.is_(None),ClientService.plan_id.is_(None),ClientService.client_username.ilike('test_%')
        ).order_by(ClientService.id.desc()))).all()
        from app.services.service_grace import visible_in_my_services
        services=[service_data(svc,None,server) for svc,server in rows if (svc.client_username or '').lower().startswith('test_') and visible_in_my_services(svc)]
    running=bool(op and op.status in ('queued','processing'))
    return dict(used=used,can_request=bool(options) and not used and not running,
                can_repeat=user.telegram_id in settings.admin_ids,services=services,
                volume_gb=volume,duration_days=days,types=trial_catalog.customer_menu(options),
                generation=op.id if op else 0,operation=operation)


class TrialRequest(BaseModel):
    # Also used by the existing conversion confirmation endpoint.
    key:uuid.UUID
    server_id:int|None=Field(default=None,gt=0)


class TrialSelection(BaseModel):
    model_config={'extra':'forbid'}
    key:uuid.UUID
    service_type:str=Field(pattern='^[0-9a-f]{16}$')
    category_id:int=Field(strict=True,gt=0,le=2147483647)
    generation:int=Field(strict=True,ge=0)


@router.post('/trial')
async def request_trial(body:TrialSelection,user=Depends(customer)):
    from app.bot.handlers.public.test_account import enqueue
    await trial_access()
    async with SessionLocal() as s:
        try:
            op=await enqueue(s,user,str(body.key),body.service_type,body.category_id,body.generation,origin='miniapp')
            return await operation_view(s,op)
        except (trial_catalog.TrialUnavailable,IntegrityError):
            await s.rollback()
            raise HTTPException(409,'این انتخاب دیگر معتبر نیست. وضعیت تست را به‌روز کن.')


@router.post('/trial/{oid}/check')
async def check_trial(oid:int,user=Depends(customer)):
    from app.bot.handlers.public.test_account import queue_check
    await trial_access()
    async with SessionLocal() as s:
        try:
            return await operation_view(s,await queue_check(s,user,oid))
        except trial_catalog.TrialUnavailable:
            raise HTTPException(409,'درخواست قابل بررسی نیست.')


@router.get('/reseller/catalog')
async def catalog(user=Depends(customer)):
    async with SessionLocal() as s:
        account=await reseller_context(s,user)
        ids=account.allowed_server_ids or ([account.server_id] if account.server_id else [])
        rows=(await s.execute(select(Server).where(Server.id.in_(ids),Server.is_active.is_(True)))).scalars().all()
        packages=(await s.execute(select(ResellerPackage).where(ResellerPackage.is_active.is_(True)))).scalars().all()
        from app.services.reseller_management import profile
        personal_rate=int((await profile(s,f'account:{account.id}')).get('volume_rate',0))
        return dict(servers=[dict(id=x.id,name=x.name,provider=x.server_type) for x in rows if server_allows(account,x) and (x.meta or {}).get('scope') in {'reseller','all'}],
            packages=[dict(custom_tariff=(p.meta or {}).get('custom_tariff'),id=p.id,title=p.title,server_id=p.server_id,volume_gb=p.volume_gb,days=p.reseller_validity_days,price=f'{personal_rate*int(p.volume_gb):,} تومان' if personal_rate else plan_price_label(p)) for p in packages if p.server_id in {x.id for x in rows if server_allows(account,x) and (x.meta or {}).get('scope') in {'reseller','all'}}],default_server_id=next((x.id for x in rows if x.id==account.server_id and server_allows(account,x)),next((x.id for x in rows if server_allows(account,x)),None)))

@router.post('/reseller/actions')
async def reseller_action(body:Action,user=Depends(customer)):
    if body.action not in {'create','add_volume','add_days','renew','delete','revoke','hwid'}:raise HTTPException(422,'عملیات معتبر نیست.')
    if not body.confirmed:raise HTTPException(409,'عملیات را تأیید کنید.')
    async with SessionLocal() as s:
        await s.get(User,user.id,with_for_update=True)
        payload=body.model_dump(mode='json');payload.pop('key')
        from app.bot.handlers.public.reseller import normalize_reseller_username
        payload['username']=normalize_reseller_username(body.username)
        prior=await s.scalar(select(MiniAppOperation).where(MiniAppOperation.key==str(body.key)))
        if prior:
            if prior.user_id!=user.id or prior.payload!=payload:raise HTTPException(409,'این شناسه قبلاً برای درخواست دیگری ثبت شده است.')
            return await operation_view(s,prior)
        account=await reseller_context(s,user,active=body.action!='delete')
        if body.action=='create':
            from app.bot.handlers.public.reseller import resolve_reseller_build_target,normalize_reseller_username,get_reseller_username_error
            name=normalize_reseller_username(body.username)
            server,_=await resolve_reseller_build_target(s,account,body.server_id)
            if not server or not server.is_active or not server_allows(account,server):raise HTTPException(403,'سرور در دسترس نمایندگی نیست.')
            try:error = await get_reseller_username_error(s, server, name)
            except RuntimeError:raise HTTPException(503,'بررسی نام در پنل انجام نشد؛ کمی بعد دوباره تلاش کنید.')
            if error:raise HTTPException(422, error)
            if server.server_type == 'rebecca':
                payload['hwid_limit'] = 0
            payload['username']=name
        else:
            svc=await reseller_service(s,user,body.service_id)
            if svc.disabled_reason=='mode_switch_manual':raise HTTPException(409,'این کانفیگ باید توسط مدیر تمدید شود.')
            server=await s.get(Server,svc.server_id)
            if not server or not server_allows(account,server):raise HTTPException(403,'این سرور برای نماینده مجاز نیست.')
        # One unresolved mutation per account avoids racing panel writes. A failed
        # remote operation requires review; a new key never retries it silently.
        pending=await s.scalar(select(MiniAppOperation.id).where(MiniAppOperation.user_id==user.id,MiniAppOperation.status.in_(['queued','processing']),MiniAppOperation.kind.like('reseller_%')).limit(1))
        if pending:raise HTTPException(409,'عملیات قبلی هنوز در حال انجام است؛ وضعیت آن را بررسی کنید.')
        op=MiniAppOperation(user_id=user.id,key=str(body.key),kind='reseller_'+body.action,payload=payload)
        s.add(op);await s.commit();return await operation_view(s,op)

@router.post('/services/{sid}/actions')
async def public_action(sid:int,body:Action,user=Depends(customer)):
    await require_button('my_services')
    if body.action not in {'revoke','hwid','delete'} or not body.confirmed:raise HTTPException(422,'عملیات تأییدشده معتبر نیست.')
    async with SessionLocal() as s:
        await s.get(User,user.id,with_for_update=True)
        payload={'action':body.action,'service_id':sid}
        prior=await s.scalar(select(MiniAppOperation).where(MiniAppOperation.key==str(body.key)))
        if prior:
            if prior.user_id!=user.id or prior.payload!=payload:raise HTTPException(409,'شناسهٔ عملیات معتبر نیست.')
            return await operation_view(s,prior)
        await owned_service(s,user,sid)
        pending=await s.scalar(select(MiniAppOperation.id).where(MiniAppOperation.user_id==user.id,MiniAppOperation.status.in_(['queued','processing'])).limit(1))
        if pending:raise HTTPException(409,'عملیات قبلی هنوز تمام نشده است.')
        op=MiniAppOperation(user_id=user.id,key=str(body.key),kind='public_'+body.action,payload=payload)
        s.add(op);await s.commit();return await operation_view(s,op)

class ConversionPreview(BaseModel):
    key: uuid.UUID
    target_plan_id: int | None = Field(default=None, gt=0)
    target_category_id: int | None = Field(default=None, gt=0)


@router.get('/services/{sid}/conversion')
async def conversion_catalog(sid: int, user=Depends(customer)):
    await require_button('convert')
    from app.bot.handlers.public.convert import _source, _destination, load_rules
    from app.services.conversion_recovery import ensure_available
    from app.database.models import ServerCategory
    try:
        async with SessionLocal() as check:
            await _source(check, sid, user.telegram_id)
        await ensure_available(sid, SessionLocal)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    async with SessionLocal() as s:
        try:
            _, svc, _, cid = await _source(s, sid, user.telegram_id)
            rules = await load_rules(s)
            plans = (await s.scalars(select(Plan).where(Plan.is_active.is_(True)))).all()
            result = []
            for plan in plans:
                try:
                    _, server, _, _ = await _destination(s, svc, cid, plan.id, rules)
                except ValueError:
                    continue
                category = await s.get(ServerCategory, plan.category_id)
                if not category or not category.is_active:
                    continue
                result.append(dict(id=plan.id, title=plan.title, server=server.name,
                                   category=category.name, category_id=category.id))
            categories = list({p['category_id']: {'id': p['category_id'], 'name': p['category']} for p in result}.values())
            return {'categories': categories, 'plans': result}
        except ValueError as exc:
            raise HTTPException(409, str(exc))


@router.post('/services/{sid}/conversion/preview')
async def conversion_preview(sid: int, body: ConversionPreview, user=Depends(customer)):
    await require_button('convert')
    from app.bot.handlers.public.convert import _source, _destination, _category_destination, _live_quote, load_rules
    from app.services.conversion_recovery import ensure_available
    from app.database.models import ServerCategory
    try:
        async with SessionLocal() as check:
            await _source(check, sid, user.telegram_id)
        await ensure_available(sid, SessionLocal)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    if body.target_category_id is None and body.target_plan_id is None:
        raise HTTPException(422, 'دسته مقصد را انتخاب کنید.')
    async with SessionLocal() as s:
        await s.get(User, user.id, with_for_update=True)
        if await s.scalar(select(MiniAppOperation.id).where(MiniAppOperation.key == str(body.key))):
            raise HTTPException(409, 'پیش‌نمایش را دوباره دریافت کنید.')
        try:
            _, svc, source, cid = await _source(s, sid, user.telegram_id)
            if body.target_category_id is not None:
                plan, dest, src_rule, dst_rule = await _category_destination(s, svc, cid, body.target_category_id, await load_rules(s))
            else:
                plan, dest, src_rule, dst_rule = await _destination(s, svc, cid, body.target_plan_id, await load_rules(s))
            category = await s.get(ServerCategory, plan.category_id)
            quote = await _live_quote(source, svc, src_rule, dst_rule)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        saved = dict(source_id=sid, target_plan_id=plan.id,
                     source_remaining_bytes=quote['source_remaining_bytes'],
                     expires_at=quote['expires_at'].isoformat(),
                     source_rate=quote['source_rate_irt'], dest_rate=quote['destination_rate_irt'])
        op = MiniAppOperation(user_id=user.id, key=str(body.key), kind='public_convert', status='draft',
                              payload={'action':'convert', 'service_id':sid, 'quote':saved})
        s.add(op)
        await s.commit()
        return {'id':op.id, 'quote':{**saved, 'destination_bytes':quote['destination_bytes'],
                                    'target_title':category.name, 'target_category_id':category.id, 'target_server':dest.name,
                                    'value_irt':quote['value_irt'], 'remaining_seconds':quote['remaining_seconds']}}


@router.post('/services/{sid}/conversion/confirm')
async def conversion_confirm(sid: int, body: TrialRequest, user=Depends(customer)):
    await require_button('convert')
    async with SessionLocal() as s:
        await s.get(User, user.id, with_for_update=True)
        op = await s.scalar(select(MiniAppOperation).where(MiniAppOperation.key == str(body.key)).with_for_update())
        if not op or op.user_id != user.id or op.kind != 'public_convert' or op.payload.get('service_id') != sid:
            raise HTTPException(404, 'پیش‌نمایش تبدیل پیدا نشد.')
        if op.status != 'draft':
            return await operation_view(s, op)
        if op.created_at < datetime.utcnow() - timedelta(minutes=5):
            raise HTTPException(409, 'پیش‌نمایش منقضی شده است؛ دوباره محاسبه کنید.')
        await owned_service(s, user, sid)
        if await s.scalar(select(MiniAppOperation.id).where(MiniAppOperation.user_id == user.id, MiniAppOperation.status.in_(['queued','processing']))):
            raise HTTPException(409, 'عملیات قبلی هنوز تمام نشده است.')
        op.status='queued';op.updated_at=datetime.utcnow()
        await s.commit()
        return await operation_view(s, op)


async def configuration_control(s,user,sid,action,*,reseller=False):
    svc=await reseller_service(s,user,sid) if reseller else await owned_service(s,user,sid)
    server=await s.get(Server,svc.server_id)
    if not server:raise ValueError('سرور پیدا نشد.')
    from app.services.xui_service import XuiService
    from app.services.pasarguard_service import PasarGuardService
    from app.services.mikrotik_service import MikroTikService
    email=svc.xui_email or svc.client_username
    if action=='hwid':
        if server.server_type in {'pasarguard','nx'}:result=await PasarGuardService().reset_hwid_and_rotate(server,email)
        elif server.server_type=='xui':result=await XuiService().reset_hwid_and_rotate(server,email)
        else:raise ValueError('این پنل قابلیت ریست HWID ندارد.')
        svc.sub_link=result.get('sub_link') or result.get('subscription_url')
        if result.get('uuid'):svc.xui_uuid=str(result['uuid'])
        plan=await s.get(Plan,svc.plan_id) if svc.plan_id else None
        if server.server_type not in {'pasarguard','nx'}:
            svc.sub_link=await XuiService().resolve_service_subscription(s,server,svc,plan,refresh_happ=True)
    elif server.server_type=='mikrotik':
        result=await MikroTikService().rotate_password(server,email);svc.xui_uuid=str(result.get('password') or svc.xui_uuid or '')
    elif server.server_type in {'xui','pasarguard','nx', 'rebecca'}:
        if server.server_type in {'pasarguard','nx', 'rebecca'}:
            # Sanaei subscription rotation must never be used for other providers.
            result=await PasarGuardService().revoke_subscription(server,email)
        else:result=await XuiService().revoke_and_new_link(server,email)
        svc.sub_link=result.get('sub_link') or result.get('subscription_url')
        if result.get('uuid'):svc.xui_uuid=str(result['uuid'])
        plan=await s.get(Plan,svc.plan_id) if svc.plan_id else None
        if server.server_type not in {'pasarguard','nx', 'rebecca'}:
            svc.sub_link=await XuiService().resolve_service_subscription(s,server,svc,plan,refresh_happ=True)
    else:raise ValueError('این پنل پشتیبانی نمی‌شود.')
    await s.commit()
    return svc.id

async def deliver_subscription(real,user,sid):
    from app.bot.service_presenter import send_service_info, is_trial_service
    from app.services.xui_service import XuiService
    async with SessionLocal() as s:
        svc=await s.get(ClientService,sid);plan=await s.get(Plan,svc.plan_id) if svc.plan_id else None;server=await s.get(Server,svc.server_id)
        link=await XuiService().resolve_service_subscription(s,server,svc,plan,refresh_happ=True) if server.server_type!='mikrotik' else None
        await s.commit()
        await send_service_info(real,user.telegram_id,svc.client_username,plan.title if plan else ('اکانت تست' if is_trial_service(svc) else f'نمایندگی | {svc.total_bytes/1024**3:g} گیگ'),svc.total_bytes/1024**3,max(0,((svc.expires_at or datetime.utcnow())-datetime.utcnow()).days),link,
            is_test=is_trial_service(svc),allow_happ=not bool(svc.reseller_id) and not is_trial_service(svc),service_id=svc.id,server_type=server.server_type,password=svc.xui_uuid if server.server_type=='mikrotik' else None,
            l2tp_server=(server.meta or {}).get('l2tp_server'),l2tp_ipsec_secret=(server.meta or {}).get('l2tp_ipsec_secret'))

async def process_operations():
    async with SessionLocal() as s:
        entries=(await s.execute(select(MiniAppOperation.id,MiniAppOperation.kind).where(MiniAppOperation.status=='queued',MiniAppOperation.kind.in_(['reseller_'+x for x in ['create','add_volume','add_days','renew','delete','revoke','hwid']]+['public_revoke','public_hwid','public_delete','public_convert','trial'])).order_by(MiniAppOperation.id).limit(10))).all()
    for oid,kind in entries:
        if kind=='trial':
            from app.bot.handlers.public.test_account import process_trial
            async with telegram_bot() as real:
                await process_trial(real,oid)
            continue
        async with SessionLocal() as s:
            op=await s.scalar(select(MiniAppOperation).where(MiniAppOperation.id==oid).with_for_update(skip_locked=True))
            if not op or op.status!='queued':continue
            op.status='processing';op.updated_at=datetime.utcnow();await s.commit()
            user=await s.get(User,op.user_id);data=dict(op.payload);kind=op.kind
        sid=data.get('service_id');action=data['action'];result={};status='failed'
        try:
            async with telegram_bot() as real:
                if kind=='public_convert':
                    await require_button('convert')
                    if not user or user.is_blocked:raise ValueError('User is blocked')
                    from app.bot.handlers.public.convert import convert_confirm
                    _, callback, quiet = native_event(real,user,'',f"svcconvert:confirm:{sid}:{data['quote']['target_plan_id']}")
                    state=NativeState({'convert_quote':data['quote']})
                    new_id=await convert_confirm(callback,state,native=True)
                    if new_id:
                        sid=new_id;status='done'
                        result={'service_id':sid,'message':'تبدیل تعرفه انجام شد؛ کانفیگ جدید آماده است.'}
                    else:
                        from app.database.models import ServiceConversion
                        async with SessionLocal() as check:
                            claimed=await check.scalar(select(ServiceConversion.id).where(ServiceConversion.source_service_id==sid, ServiceConversion.status!='retry_ready'))
                        result={'retryable':not bool(claimed),'message':next((t for t in reversed(quiet.texts) if '⏳' not in t),'تبدیل تکمیل نشد؛ با پشتیبانی بررسی کنید.')}
                elif action in {'revoke','hwid'}:
                    async with SessionLocal() as s:
                        if kind.startswith('reseller_'):await reseller_context(s,user,active=True)
                        sid=await configuration_control(s,user,sid,action,reseller=kind.startswith('reseller_'))
                    result={'service_id':sid,'message':'عملیات با موفقیت انجام شد.'};status='done'
                elif kind=='public_delete':
                    from app.bot.handlers.public import my_services as public_flow
                    _,callback,quiet=native_event(real,user,'',f'svc:delete_confirm:{sid}')
                    try:await public_flow.delete_service(callback,notification_bot=real)
                    except Exception:log.exception('Native public delete ended with error operation=%s',oid)
                    async with SessionLocal() as s:
                        from app.services.service_grace import visible_in_my_services
                        svc=await s.get(ClientService,sid)
                        success=not svc or not visible_in_my_services(svc)
                        from app.database.models import ServiceDeletionTask
                        cleanup=await s.scalar(select(ServiceDeletionTask).where(ServiceDeletionTask.source_service_id==sid))
                        queued=bool(cleanup and cleanup.status!='completed')
                    if success:
                        status='done';result={'message':'کانفیگ از فهرست شما حذف شد؛ حذف از پنل پس از اتصال دوباره ادامه می‌یابد.' if queued else 'کانفیگ حذف شد.'}
                    else:result={'message':'حذف کانفیگ تکمیل نشد؛ با پشتیبانی بررسی کنید.'}
                else:
                    from app.bot.handlers.public import reseller as flow
                    async with SessionLocal() as s:await reseller_context(s,user,active=action!='delete')
                    text=str(data['hwid_limit'] if action=='create' else data['volume'] if action=='add_volume' else data['days'])
                    message,callback,quiet=native_event(real,user,text,f'reseller:delete_confirm:{sid}')
                    state=NativeState(dict(username=data['username'],volume=data['volume'],duration=data['days'],reseller_target_server_id=data.get('server_id'),service_id=sid,operation_id=str(oid)))
                    handlers={'create':flow.reseller_create_hwid_limit,'add_volume':flow.reseller_add_volume_apply,'add_days':flow.reseller_add_days_apply,'renew':flow.reseller_renew_duration}
                    try:
                        if action=='delete':await flow.reseller_delete_user(callback)
                        else:await handlers[action](message,state)
                    except Exception:
                        log.exception('Native reseller flow ended with error operation=%s',oid)
                    async with SessionLocal() as s:
                        if action=='delete':
                            from app.services.service_grace import visible_in_my_services
                            svc=await s.get(ClientService,sid);success=not svc or not visible_in_my_services(svc)
                        else:
                            rows=(await s.execute(select(ResellerServiceActivity).where(ResellerServiceActivity.reseller_id.in_(select(ResellerAccount.id).where(ResellerAccount.user_id==user.id)),ResellerServiceActivity.action==action).order_by(ResellerServiceActivity.id.desc()).limit(50))).scalars().all()
                            activity=next((x for x in rows if str((x.meta or {}).get('operation_id'))==str(oid)),None)
                            success=bool(activity)
                            if activity:sid=activity.service_id
                    if success:
                        status='done';result={'service_id':sid if action!='delete' else None,'message':'عملیات با موفقیت انجام شد.'}
                    else:result={'message':next((t for t in reversed(quiet.texts) if '❌' in t or 'کافی نیست' in t or 'فعال نیست' in t or 'وضعیت اعمال تغییرات' in t),'عملیات تکمیل نشد؛ برای بررسی با پشتیبانی تماس بگیرید.')}
                # Commit success BEFORE delivery: network delivery cannot trigger
                # another allocation, renewal or financial debit.
                async with SessionLocal() as s:
                    op=await s.get(MiniAppOperation,oid);op.status=status;op.result=result;op.updated_at=datetime.utcnow();await s.commit()
                if status=='done' and action in {'create','renew','hwid'}:
                    try:await deliver_subscription(real,user,sid)
                    except Exception as exc:
                        from app.bot.error_reporting import report_bot_error
                        await report_bot_error(real,exc,context=f'Mini App subscription delivery operation={oid}')
        except Exception as exc:
            log.exception('Mini App action failed operation=%s',oid)
            async with SessionLocal() as s:
                op=await s.get(MiniAppOperation,oid)
                if op.status!='done':
                    op.status='failed'
                    op.result=({'message':exc.user_message,'retryable':False} if isinstance(exc,SanaeiNodeApplyUnconfirmed) else {'message':'انجام عملیات ناموفق بود؛ قبل از تلاش مجدد با پشتیبانی بررسی کنید.'})
                    await s.commit()

async def recover_operations():
    from app.services.conversion_recovery import sweep_abandoned_conversions, conversion_operation_result
    await sweep_abandoned_conversions(SessionLocal)
    async with SessionLocal() as s:
        rows=(await s.execute(select(MiniAppOperation).where(MiniAppOperation.status=='processing',MiniAppOperation.kind.notin_(['reseller_switch','admin_reseller_renew','panel_create','panel_action','reseller_join']),MiniAppOperation.updated_at<datetime.utcnow()-timedelta(minutes=15)))).scalars().all()
        for op in rows:
            if op.kind=='public_convert':
                outcome=await conversion_operation_result(s,op)
                if outcome is not None:
                    recovered_status,recovered_result=outcome
                    await s.execute(update(MiniAppOperation).where(
                        MiniAppOperation.id==op.id, MiniAppOperation.status=='processing',
                        MiniAppOperation.updated_at==op.updated_at,
                    ).values(status=recovered_status,result=recovered_result,updated_at=datetime.utcnow()))
                continue
            if op.kind=='trial' and op.payload.get('phase') in ('reserved','writing','review'):
                # Reserved has no side effect. Writing and review can ONLY read back.
                await s.execute(update(MiniAppOperation).where(
                    MiniAppOperation.id==op.id,MiniAppOperation.status=='processing',
                    MiniAppOperation.updated_at==op.updated_at,
                ).values(status='queued',updated_at=datetime.utcnow()))
                continue
            op.status='failed';op.result={'message':'عملیات قطع شده و نیازمند بررسی پشتیبانی است؛ دوباره پرداخت نکنید.'}
        from app.services.reseller_onboarding import recover
        await recover(s)
        await s.commit()
