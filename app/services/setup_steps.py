"""Progressive setup presentation around the existing authoritative save handler."""
import html,json

def staged(html_page,values,prefix,csrf,servers):
    e=lambda x:html.escape(str(x),quote=True)
    def check(name,en,fa):return f'<label class="setup-module"><input type="checkbox" name="feature_{name}" value="1" {"checked" if values.get("feature_"+name)=="1" else ""}><span data-en="{en}" data-fa="{fa}">{en}</span></label>'
    modules='<section class="step"><h2 data-en="Modules" data-fa="قابلیت‌ها">Modules</h2><div class="grid">'+''.join(check(*row) for row in [('resellers','Reseller sales','فروش نمایندگی'),('openvpn','OpenVPN tools','ابزارهای OpenVPN'),('trials','Trial accounts','اکانت تست'),('wallet','Wallet','کیف پول'),('tutorials','Tutorials','آموزش‌ها'),('xray','Xray for Telegram connection (optional download)','Xray برای اتصال تلگرام (دانلود اختیاری)')])+'</div><p data-en="External VPN panels are connected; this step does not install them on this VPS." data-fa="پنل‌های VPN خارجی متصل می‌شوند؛ این مرحله آن‌ها را روی این VPS نصب نمی‌کند.">External VPN panels are connected; this step does not install them on this VPS.</p></section>'
    rows=''.join(f'<li data-provider="{e(s.server_type)}">{e(s.name)}</li>' for s in servers)
    server='<section class="step"><h2 data-en="Servers" data-fa="سرورها">Servers</h2><ul id="setupServers" hidden>'+rows+'</ul><div id="setupServerForm" class="grid">'
    server += (
        '<label><span data-en="Panel type" data-fa="نوع پنل">Panel type</span>'
        '<select data-server="server_type"><option value="xui">Sanaei / 3x-ui</option>'
        '<option value="pasarguard">PasarGuard</option><option value="nx">NX Panel</option>'
        '<option value="rebecca">Rebecca</option><option value="mikrotik">MikroTik</option></select></label>'
        '<label><span data-en="Sales channels" data-fa="کاربرد سرور">Sales channels</span>'
        '<select data-server="scope"><option value="public" data-en="Public" data-fa="عمومی">Public</option>'
        '<option value="reseller" data-en="Reseller" data-fa="نمایندگی">Reseller</option>'
        '<option value="all" data-en="Public + Reseller" data-fa="عمومی و نمایندگی">Public + Reseller</option></select></label>'
    )
    fields = [
        ('name', 'Server name', 'نام سرور', 'text', '', '', 'auto', ''),
        ('panel_url', 'Panel URL', 'آدرس پنل', 'url', '', 'https://panel.example.com', 'ltr', ''),
        ('panel_path', 'Panel path', 'مسیر پنل', 'text', 'xui nx rebecca', '/private-path/', 'ltr', '/'),
        ('subscription_url', 'Subscription URL', 'آدرس اشتراک', 'url', 'xui pasarguard nx rebecca', 'https://sub.example.com', 'ltr', ''),
        ('username', 'Panel username', 'نام کاربری پنل', 'text', 'xui pasarguard mikrotik', '', 'ltr', ''),
        ('password', 'Panel password', 'رمز عبور پنل', 'password', 'xui pasarguard mikrotik', '', 'ltr', ''),
        ('api_key', 'API token', 'توکن API', 'password', '', '', 'ltr', ''),
        ('rebecca_default_service_id', 'Default Rebecca Service ID', 'شناسه سرویس پیش‌فرض ربکا', 'number', 'rebecca', '0', 'ltr', ''),
    ]
    for key, en, fa, kind, providers, placeholder, direction, value in fields:
        choice = f' data-setup-providers="{providers}"' if providers else ''
        extra = ' min="0" step="1"' if kind == 'number' else ''
        server += (
            f'<label{choice}><span data-en="{en}" data-fa="{fa}">{en}</span>'
            f'<input data-server="{key}" type="{kind}" value="{value}" dir="{direction}"'
            f' placeholder="{placeholder}" autocomplete="off"{extra}></label>'
        )
    from app.services.nx_subscription import FORMATS as NX_FORMATS
    from app.services.rebecca_subscription import DEFAULT_FORMATS, FORMATS as REBECCA_FORMATS
    for key, label, fa, formats, defaults in (
        ('nx', 'NX subscription formats', 'فرمت‌های اشتراک NX', NX_FORMATS, ['v2ray']),
        ('rebecca', 'Rebecca subscription formats', 'فرمت‌های اشتراک ربکا', REBECCA_FORMATS, DEFAULT_FORMATS),
    ):
        options = ''.join(
            f'<label class="setup-module"><input type="checkbox" data-{key}-format="{e(value)}"'
            f' {"checked" if value in defaults else ""}><span>{e(title)}</span></label>'
            for value, title in formats.items()
        )
        server += (
            f'<fieldset class="full setup-choice-group setup-{key}-formats" data-setup-providers="{key}" hidden>'
            f'<legend data-en="{label}" data-fa="{fa}">{label}</legend><div class="grid">{options}</div></fieldset>'
        )
    server += (
        '<p id="setupServerFeedback" class="full setup-feedback" data-state="error" role="alert" tabindex="-1"></p>'
        '<p id="setupServerSuccess" class="full setup-feedback" data-state="success" role="status" hidden></p>'
        '<div class="full setup-form-actions"><button type="button" class="btn primary" id="setupAddServer"'
        ' data-en="Verify and save server" data-fa="بررسی اتصال و ذخیره سرور">Verify and save server</button></div></div></section>'
    )
    from app.services.setup_restore import markup,script as restore_script
    server=server.replace('</div></section>','</div>'+markup()+'</section>',1)
    extras=''
    for key,en,fa,feature in [('servers','Server and reseller roles','سرورها و نقش نمایندگی',''),('service-types','Service types','انواع سرویس',''),('categories','Categories','دسته‌بندی‌ها',''),('plans','Plans and pricing','پلن‌ها و قیمت‌گذاری',''),('payments','Payment methods','روش‌های پرداخت',''),('resellers','Reseller options','تنظیمات نمایندگی','resellers'),('pasarguard-panel-sales','Panel sales','فروش پنل نمایندگی','resellers'),('test-account','Trial accounts','اکانت تست','trials'),('openvpn-profiles','OpenVPN profiles','پروفایل‌های OpenVPN','openvpn'),('miniapp','Mini App','مینی‌اپ',''),('discounts','Discounts','تخفیف‌ها',''),('custom','Buttons and messages','دکمه‌ها و پیام‌ها',''),('connection','Telegram connection','اتصال تلگرام',''),('backup','Backup','پشتیبان‌گیری','')]:
        extras+=f'<section class="step" data-feature="{feature}"><h2 data-en="{en}" data-fa="{fa}">{en}</h2><p class="setup-step-hint" data-en="Optional: continue without changes, or save any edits using this form before moving on." data-fa="اختیاری: می‌توانید بدون تغییر ادامه دهید؛ اگر تغییری دادید، پیش از ادامه آن را در همین فرم ذخیره کنید.">Optional: continue without changes, or save any edits using this form before moving on.</p><div class="setup-frame-wrap" aria-busy="true"><p class="setup-frame-loading" role="status" data-en="Loading panel form…" data-fa="در حال بارگذاری فرم پنل…">Loading panel form…</p><iframe title="{en}" data-en-title="{en}" data-fa-title="{fa}" data-src="{e(prefix)}/setup/options/{key}" loading="lazy"></iframe></div></section>'
    html_page=html_page.replace('<div class="steps">','<div class="steps">'+server+modules,1)
    html_page=html_page.replace('</div><div class="actions">',extras+'</div><div class="actions">',1)
    for button_class in ('btn', 'btn primary'):
        html_page=html_page.replace('<div class="actions"><button class="'+button_class+'" type="submit">','<div id="setupError" class="setup-feedback" data-state="error" role="alert" tabindex="-1"></div><div class="actions"><button class="btn" type="button" id="setupBack">Back</button><button class="btn primary" type="button" id="setupNext">Next</button><button id="setupFinish" class="btn primary" type="submit">',1)
    html_page=html_page.replace('</header>','<button type="button" class="btn" id="setupLanguage" aria-label="Change setup language">فارسی / English</button></header>',1)
    html_page=html_page.replace('<div class="steps">','<div class="setup-progress-head"><span id="setupStepTitle"></span><span id="setupPosition" role="status" aria-live="polite"></span></div><progress id="setupProgress" aria-label="Setup progress"></progress><div class="steps">',1)
    html_page=html_page.replace('<form method="post"', '<div class="setup-workspace"><aside class="setup-stepbar"><nav aria-label="Setup steps" id="setupNav"><ol id="setupStepList"></ol></nav></aside><form method="post"',1)
    html_page=html_page.replace('</form></section></main>','</form></div></section></main>',1)
    script='''<script>
    (()=>{const prefix=PREFIX,csrf=CSRF;let index=START,lang='fa';try{lang=localStorage.getItem('dbot_ui_language')==='en'?'en':'fa'}catch{}let stages=[...document.querySelectorAll('.step')],form=document.querySelector('main form'),error=document.getElementById('setupError');
    function show(preserve){stages=[...document.querySelectorAll('.step')].filter(el=>!el.dataset.feature||(el.dataset.feature==='openvpn'&&document.querySelector('#setupServers [data-provider=mikrotik]'))||document.querySelector('[name=feature_'+el.dataset.feature+']')?.checked);if(preserve)index=stages.indexOf(preserve);index=Math.max(0,Math.min(index,stages.length-1));document.querySelectorAll('.step').forEach(el=>el.classList.remove('current'));const frame=stages[index].querySelector('iframe');if(frame&&!frame.src)frame.src=frame.dataset.src;document.documentElement.dir=lang==='fa'?'rtl':'ltr';document.documentElement.lang=lang;document.querySelectorAll('[data-en]').forEach(el=>el.textContent=el.dataset[lang]);stages.forEach((el,i)=>el.classList.toggle('current',i===index));document.getElementById('setupProgress').max=stages.length;document.getElementById('setupProgress').value=index+1;document.getElementById('setupPosition').textContent=(lang==='fa'?'مرحله ':'Step ')+(index+1)+' / '+stages.length;document.getElementById('setupStepTitle').textContent=stages[index].querySelector('h2')?.textContent||'';document.getElementById('setupLanguage').textContent=lang==='fa'?'English':'فارسی';document.getElementById('setupProgress').setAttribute('aria-label',lang==='fa'?'پیشرفت راه‌اندازی':'Setup progress');document.getElementById('setupBack').hidden=index===0;document.getElementById('setupBack').textContent=lang==='fa'?'قبلی':'Back';document.getElementById('setupNext').hidden=index===stages.length-1;document.getElementById('setupNext').textContent=stages[index].querySelector('iframe')?(lang==='fa'?'ادامه':'Continue'):(lang==='fa'?'تأیید و ادامه':'Confirm and continue');document.getElementById('setupFinish').hidden=index!==stages.length-1;document.getElementById('setupFinish').textContent=lang==='fa'?'پایان راه‌اندازی':'Complete setup';
      try{localStorage.setItem('dbot_ui_language',lang)}catch{}
      document.querySelectorAll('iframe[data-en-title]').forEach(frame=>frame.title=frame.dataset[lang+'Title']);
      document.getElementById('setupLanguage').setAttribute('aria-label',text('Change setup language to Persian','تغییر زبان راه‌اندازی به انگلیسی'));
      if(!adding&&!restoring())syncServerFields();
      drawNavigation();
    }
    function drawNavigation(){
      const list=document.getElementById('setupStepList');list.replaceChildren();
      document.getElementById('setupNav').setAttribute('aria-label',lang==='fa'?'مراحل راه‌اندازی':'Setup steps');
      stages.forEach((stage,i)=>{const item=document.createElement('li'),button=document.createElement('button'),number=document.createElement('span'),label=document.createElement('span');button.type='button';button.className='setup-step-link';button.disabled=i>index||saving||adding||restoring();button.dataset.state=i<index?'complete':i===index?'current':'upcoming';if(i===index)button.setAttribute('aria-current','step');number.className='setup-step-number';number.textContent=i<index?'✓':String(i+1);number.setAttribute('aria-hidden','true');label.className='setup-step-label';label.textContent=stage.querySelector('h2')?.textContent||'';button.append(number,label);button.onclick=()=>{if(restoring())return;if(dirty){error.textContent=text('Save the form first.','ابتدا فرم را ذخیره کنید.');return;}index=i;show();focusStage()};item.append(button);list.append(item)});
      list.querySelector('[aria-current="step"]')?.scrollIntoView?.({block:'nearest',inline:'nearest',container:'nearest'});
    }
    function focusStage(){
      const heading=stages[index].querySelector('h2');
      if(!heading)return;
      heading.tabIndex=-1;heading.focus({preventScroll:true});
      heading.scrollIntoView?.({block:'start'});
    }
    let saving=false,adding=false,dirty=false;
    const restoring=()=>document.querySelector('.setup-restore')?.getAttribute('aria-busy')==='true';
    const text=(en,fa)=>lang==='fa'?fa:en;
    async function setupRequest(path,data){
      let response;try{response=await fetch(prefix+path,{method:'POST',credentials:'same-origin',redirect:'manual',headers:{Accept:'application/json','X-CSRF-Token':csrf,'X-Requested-With':'fetch'},body:data})}catch{throw Error(text('Connection to the web panel failed. Try again.','ارتباط با وب‌پنل برقرار نشد؛ دوباره تلاش کنید.'))}
      if(response.status===401||response.type==='opaqueredirect'||(response.status>=300&&response.status<400))throw Error(text('Your session expired. Sign in again, then check the server list before retrying.','نشست ورود منقضی شده؛ دوباره وارد شوید و پیش از تلاش مجدد، فهرست سرورها را بررسی کنید.'));
      const contentType=response.headers.get('content-type')||'';
      const result=await response.json().catch(()=>null);
      if(contentType.includes('text/html')||!result||typeof result!=='object'||Array.isArray(result))throw Error(text('The web panel returned a non-JSON page. Check your login, private web path and reverse proxy; the previous action may already have been saved.','وب‌پنل به‌جای JSON صفحه دیگری برگرداند. ورود، مسیر خصوصی وب و پروکسی را بررسی کنید؛ عملیات قبلی ممکن است ذخیره شده باشد.'));
      if(!response.ok||result.ok!==true)throw Error(result.message||(typeof result.detail==='string'?result.detail:text('The request failed. Check the web panel logs.','درخواست انجام نشد؛ لاگ وب‌پنل را بررسی کنید.')));
      return result;
    }
    document.getElementById('setupLanguage').onclick=()=>{lang=lang==='fa'?'en':'fa';try{localStorage.setItem('dbot_ui_language',lang)}catch{}show()};
    document.getElementById('setupBack').onclick=()=>{if(restoring())return;if(dirty){error.textContent=lang==='fa'?'ابتدا فرم را ذخیره کنید.':'Save the form first.';return;}index--;show();focusStage()};document.getElementById('setupNext').onclick=async()=>{if(saving||adding||restoring())return;error.textContent='';if(index===0&&!document.querySelector('#setupServers li')){error.textContent=lang==='fa'?'ابتدا یک سرور را اضافه کنید.':'Add a server first.';return;}for(const field of stages[index].querySelectorAll('input,textarea,select')){if(field.required&&!field.checkValidity()){field.reportValidity();return;}}try{saving=true;document.getElementById('setupNext').disabled=true;document.getElementById('setupBack').disabled=true;drawNavigation();await saveProgress();index++;show();focusStage()}catch(e){error.textContent=e.message;error.focus()}finally{saving=false;document.getElementById('setupNext').disabled=false;document.getElementById('setupBack').disabled=false;drawNavigation()}};
    const serverForm=document.getElementById('setupServerForm');
    const provider=serverForm.querySelector('[data-server=server_type]');
    const field=name=>serverForm.querySelector('[data-server='+name+']');
    const feedback=document.getElementById('setupServerFeedback');
    const success=document.getElementById('setupServerSuccess');
    const addButton=document.getElementById('setupAddServer');
    const nextButton=document.getElementById('setupNext');
    function clearServerFeedback(){
      feedback.textContent='';
      success.hidden=true;success.textContent='';
      delete success.dataset.en;delete success.dataset.fa;
    }
    function syncServerFields(){
      const active=stages[index]===serverForm.closest('.step');
      serverForm.querySelectorAll('input,select').forEach(input=>input.disabled=!active);
      serverForm.querySelectorAll('[data-setup-providers]').forEach(el=>{
        el.hidden=!el.dataset.setupProviders.split(' ').includes(provider.value);
        el.querySelectorAll('input').forEach(input=>input.disabled=!active||el.hidden);
      });
      field('api_key').placeholder=provider.value==='rebecca'?'rk_…':'';
    }
    function validateServer(){
      const apiOnly=['nx','rebecca'].includes(provider.value);
      const required=['name','panel_url'];
      if(provider.value==='pasarguard')required.push('subscription_url');
      if(apiOnly)required.push('api_key');
      const hasToken=field('api_key').value.trim();
      if(provider.value==='mikrotik'||(!apiOnly&&!hasToken))required.push('username');
      if(!apiOnly&&!hasToken)required.push('password');
      for(const input of serverForm.querySelectorAll('input:not(:disabled)')){
        const missing=required.includes(input.dataset.server)&&!input.value.trim();
        if(!missing&&input.checkValidity())continue;
        feedback.textContent=missing
          ? text('Complete this field: ','این کادر را تکمیل کنید: ')+input.parentElement.querySelector('span').textContent
          : input.validationMessage;
        input.focus();return false;
      }
      return true;
    }
    provider.addEventListener('change',()=>{
      clearServerFeedback();
      serverForm.querySelectorAll('input[type=password]').forEach(el=>el.value='');
      syncServerFields();
    });
    addButton.onclick=async()=>{
      if(adding||saving||restoring())return;
      clearServerFeedback();
      if(!validateServer())return;
      const data=new FormData();
      serverForm.querySelectorAll('[data-server]:not(:disabled)').forEach(el=>{
        const key=el.dataset.server,value=key==='password'?el.value:el.value.trim();
        if(value||key!=='rebecca_default_service_id')data.set(key,value);
      });
      if(['nx','rebecca'].includes(provider.value)){
        const key=provider.value;
        const selected=[...serverForm.querySelectorAll('[data-'+key+'-format]:checked')];
        if(!selected.length){
          feedback.textContent=text('Select at least one subscription format.','حداقل یک فرمت اشتراک را انتخاب کنید.');
          serverForm.querySelector('[data-'+key+'-format]').focus();return;
        }
        data.set(key+'_subscription_formats',selected.map(el=>el.getAttribute('data-'+key+'-format')).join(','));
      }
      adding=true;
      const controls=[...serverForm.querySelectorAll('input,select,button'),document.getElementById('setupRestoreRun')].filter(el=>el&&!el.disabled);
      controls.forEach(el=>el.disabled=true);
      serverForm.setAttribute('aria-busy','true');
      addButton.dataset.en='Verifying connection…';addButton.dataset.fa='در حال بررسی اتصال…';
      addButton.textContent=addButton.dataset[lang];
      nextButton.disabled=true;
      drawNavigation();
      try{
        await setupRequest('/admin/servers/add',data);
        const li=document.createElement('li');
        li.dataset.provider=data.get('server_type');li.textContent=data.get('name');
        document.getElementById('setupServers').append(li);
        serverForm.querySelectorAll('input[type=password]').forEach(el=>el.value='');
        success.dataset.en='Your server has been added successfully.';
        success.dataset.fa='سرور شما با موفقیت اضافه شد.';
        success.textContent=success.dataset[lang];success.hidden=false;
      }catch(e){feedback.textContent=e.message;feedback.focus()}
      finally{
        adding=false;controls.forEach(el=>el.disabled=false);
        serverForm.setAttribute('aria-busy','false');
        addButton.dataset.en='Verify and save server';addButton.dataset.fa='بررسی اتصال و ذخیره سرور';
        addButton.textContent=addButton.dataset[lang];
        nextButton.disabled=false;drawNavigation();
      }
    };
    document.querySelectorAll('.setup-frame-wrap iframe').forEach(frame=>frame.addEventListener('load',()=>{
      if(!frame.getAttribute('src'))return;
      frame.parentElement.setAttribute('aria-busy','false');
      frame.parentElement.querySelector('.setup-frame-loading').hidden=true;
    }));
    window.addEventListener('message',e=>{if(e.origin!==location.origin||e.source!==stages[index]?.querySelector('iframe')?.contentWindow)return;if(e.data?.type==='dbot-setup-dirty')dirty=true;if(e.data?.type==='dbot-setup-saved'){dirty=false;const active=stages[index];fetch(prefix+'/admin/api/v2/capabilities',{headers:{'X-Requested-With':'fetch'}}).then(r=>r.json()).then(data=>{Object.entries(data.features||{}).forEach(([key,value])=>{const field=document.querySelector('[name=feature_'+key+']');if(field)field.checked=!!value});show(active)}).catch(()=>{})}});
    async function saveProgress(){if(dirty)throw Error(lang==='fa'?'ابتدا تغییرات فرم را ذخیره کنید.':'Save the form changes first.');const data=new FormData();stages[index].querySelectorAll('[name]').forEach(el=>{if((el.type==='radio'||el.type==='checkbox')&&!el.checked)return;data.set(el.name,el.value)});document.querySelectorAll('input[type=checkbox][name^=feature_]').forEach(el=>data.set(el.name,el.checked?'1':'0'));data.set('step',String(index+1));await setupRequest('/setup/progress',data)}
    form.addEventListener('submit' ,e=>{if(saving||adding||restoring()){e.preventDefault();return;}if(dirty){e.preventDefault();error.textContent=lang==='fa'?'ابتدا فرم را ذخیره کنید.':'Save the form first.';return;}if(index!==stages.length-1){e.preventDefault();return;}document.querySelectorAll('input[type=checkbox][name^=feature_]').forEach(el=>{if(!el.checked){const hidden=document.createElement('input');hidden.type='hidden';hidden.name=el.name;hidden.value='0';form.append(hidden)}})});show();})();</script>'''
    try:
        step = int(values.get('setup_step', 0))
    except (TypeError, ValueError):
        step = 0
    script=script.replace('START',str(step)).replace('PREFIX',json.dumps(prefix)).replace('csrf=CSRF','csrf='+json.dumps(csrf))
    for old, new in [('1) Required Channel Membership','Required Channel Membership'),('2) Usage Rules','Usage Rules'),('3) Bot and Home Page Information','Bot and Home Page Information'),('4) Web Path','Web Path')]:
        html_page=html_page.replace('<h2>'+old+'</h2>','<h2>'+new+'</h2>')
    # Add bilingual text for all labels/headings inherited from the original form.
    translations={'Required Channel Membership':'عضویت اجباری کانال','Usage Rules':'قوانین استفاده','Bot and Home Page Information':'اطلاعات ربات و صفحه اصلی','Web Path':'مسیر وب','Yes, enable it':'بله، فعال شود','Yes, show rules':'بله، قوانین نمایش داده شود','No':'خیر','Channel address':'آدرس کانال','Rules text':'متن قوانین','Bot name':'نام ربات','Admin / support Telegram username':'نام کاربری مدیر / پشتیبانی','Description':'توضیحات','Home page text':'متن صفحه اصلی','Secure login path':'مسیر خصوصی ورود','Secure and consistent setup':'راه‌اندازی امن و یکپارچه','The login URL will be /WEB-PATH/login.':'آدرس ورود به‌صورت /WEB-PATH/login خواهد بود.','When enabled, the bot must be an administrator of this channel so it can verify user membership.':'برای بررسی عضویت، ربات باید مدیر کانال باشد.','These settings are saved directly to the database and are the same values used by the Telegram bot. Until this wizard is completed, admins are redirected to this page.':'این تنظیمات مستقیماً ذخیره و در ربات تلگرام استفاده می‌شوند. تا پایان راه‌اندازی، مدیر به این صفحه هدایت می‌شود.'}
    translation_script='<script>(()=>{const translations='+json.dumps(translations,ensure_ascii=False)+''';const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);nodes.forEach(node=>{const key=node.textContent.trim();if(translations[key]&&!['SCRIPT','STYLE'].includes(node.parentElement.tagName)){const span=document.createElement('span');span.dataset.en=key;span.dataset.fa=translations[key];span.textContent=key;node.replaceWith(span)}})})();</script>'''
    return html_page.replace('</body>',translation_script+script+restore_script(prefix,csrf)+'</body>',1)
