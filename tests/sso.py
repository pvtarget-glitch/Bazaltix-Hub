"""Run against temporary copies of Hub and eight sibling Bazaltix projects."""
from contextlib import ExitStack, closing
import sqlite3
paths_tmp={}
from pathlib import Path
import os, secrets, shutil, socket, subprocess, sys, tempfile, time

import httpx
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
apps = dict(forms='bz.forms', docs='docs.session', desk='desk', portal='portal', analytics='analytics', monitor='monitor',flow='flow',notify='notify')
password = secrets.token_hex(18)
keys = {app:secrets.token_hex(32) for app in apps}


def launch(stack, app, **env):
    source = root if app == 'hub' else root.parent / ('Bazaltix-' + app.capitalize())
    if not source.exists():
        source = root.parent/app
    tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    paths_tmp[app]=tmp
    for p in source.glob('*.py'):
        shutil.copy(p, tmp)
    for folder in ('static', 'assets'):
        if (source/folder).exists():
            (tmp/folder).symlink_to(source/folder)
    process = subprocess.Popen([sys.executable,'-m','uvicorn','main:app','--port',str(ports[app]),
                                '--log-level','warning'], cwd=tmp, env=dict(os.environ,ADMIN_PASSWORD=password,NOTIFY_MASTER=secrets.token_hex(32),**env))
    stack.callback(process.wait)
    stack.callback(process.terminate)
    return process


with ExitStack() as stack:
    ports = {}
    with ExitStack() as sockets:
        for app in [*apps,'hub']:
            sock = sockets.enter_context(socket.socket())
            sock.bind(('127.0.0.1',0))
            ports[app] = sock.getsockname()[1]
    urls = {app:'http://127.0.0.1:'+str(port) for app,port in ports.items()}
    url = urls['hub']
    for app in apps:
        launch(stack,app,BAZALTIX_HUB_ORIGIN=url,BAZALTIX_HUB_KEY=keys[app])
    hub = launch(stack,'hub',HUB_ORIGIN=url,HUB_PORT=str(ports['hub']),CRM_URL='',CMS_URL='',
                 **{app.upper()+'_URL':urls[app] for app in apps},
                 **{'SSO_'+app.upper()+'_KEY':keys[app] for app in apps})
    client = stack.enter_context(httpx.Client(trust_env=False))
    for base in urls.values():
        for _ in range(100):
            try:
                if client.get(base+'/api/health').is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(.1)
        else:
            raise RuntimeError(base)
    paths = dict(desk='/api/v1/agents',portal='/api/v1/clients')
    for app,path in paths.items():
        local = client.post(urls[app]+'/api/login',json=dict(login='admin',password=password)).raise_for_status().json()
        body = dict(login='operator',name='Operator')
        if app=='desk':
            body['password'] = password
        created = client.post(urls[app]+path,json=body,headers={'Authorization':'Bearer '+local['token']}).raise_for_status()
        if app=='portal':
            client.post(urls[app]+'/api/activate',json=dict(key=created.json()['key'],password=password)).raise_for_status()
    driver = stack.enter_context(sync_playwright())
    browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM'))
    stack.callback(browser.close)
    page = browser.new_page()
    page.set_default_timeout(6000)
    page.on('pageerror',lambda e: print(e,flush=True))
    page.goto(url)
    page.fill('input[name=password]',password)
    page.click('#login button')
    page.click('#mode')
    page.get_by_text('Пользователи',exact=True).click()
    response=client.post(urls['desk']+'/api/v1/tickets',json=dict(name='Example',subject='Private',text='Sensitive'))
    tid=response.raise_for_status().json()['id']
    owner={'Authorization':'Bearer '+client.post(url+'/api/login',json={'password':password}).raise_for_status().json()['token'],'Origin':url}
    assert not client.get(url+'/api/inbox',headers=owner).json()['sources']
    endpoint=url+'/api/automation/check/'
    assert client.post(endpoint+'order',headers={**owner,'Origin':'https://example.org'}).status_code==403
    assert client.post(endpoint+'order',headers=owner).json()['checks']=={'flow':'assign'}
    for enabled in (True,False):
        page.get_by_text('Мой доступ',exact=True).click()
        page.locator('dialog input[name=flow]').set_checked(enabled)
        page.locator('dialog button.primary').click()
        page.locator('dialog[open]').wait_for(state='hidden')
        if enabled:
            page.click('#scenario')
            page.click('[data-scenario=order]')
            page.get_by_text('Открыть черновик',exact=True).click()
            frame=page.frame_locator('.flow-dialog iframe')
            frame.locator('#editor').wait_for()
            assert frame.locator('#preset').input_value()=='order'
            page.click('#close')
    page.get_by_text('Добавить пользователя',exact=True).click()
    page.locator('dialog input').first.fill('tester')
    page.locator('dialog input[type=password]').fill(password)
    for app in apps:
        box = page.locator('dialog input[name='+app+']')
        box.check()
        if app in ('desk','portal'):
            box.locator('../..').locator('input:not([type=checkbox])').fill('operator')
    page.locator('dialog button.primary').click()
    page.get_by_text('tester',exact=True).first.wait_for()
    page.click('#logout')
    page.fill('input[name=username]','tester')
    page.fill('input[name=password]',password)
    page.click('#login button')
    page.wait_for_selector('#workspace .bz-card')
    assert page.locator('#workspace .bz-card').count()==len(apps)
    assert not page.locator('#mode').is_visible()
    page.locator('#workspace .lead button').first.click()
    page.uncheck('.layout-options input[value=today]')
    page.locator('.layout-options > div').nth(2).locator('button').first.click()
    page.click('#detail button.primary')
    page.wait_for_selector('#home-today',state='detached')
    page.reload()
    page.wait_for_selector('#home-apps')
    assert not page.locator('#home-today').count()
    assert page.locator('.home-grid section').nth(1).locator('h2').inner_text()=='Мои задачи'
    with closing(sqlite3.connect(paths_tmp['desk']/'data/desk.sqlite')) as db,db:
        db.execute("UPDATE tickets SET agent=2 WHERE id=?",(tid,))
    page.locator('#workspace .lead button').last.click()
    page.wait_for_selector('#home-tasks button')
    with page.expect_popup() as popup:
        page.click('#home-tasks button')
    tab=popup.value
    tab.wait_for_selector('#ticket')
    assert tab.inner_text('#ticket').startswith('#'+str(tid))
    tab.close()
    with page.expect_popup() as popup:
        page.click('#home-quick a')
    tab=popup.value
    tab.wait_for_selector('#submit')
    tab.close()
    member = {'Authorization':'Bearer '+page.evaluate('sessionStorage.hub'),'Origin':url}
    assert client.post(endpoint+'service',headers=member).status_code==403
    assert client.get(url+'/api/users',headers=member).status_code==403
    assert client.post(url+'/api/sso/crm',headers=member).status_code==403
    feed=client.get(url+'/api/inbox',headers=member).raise_for_status().json()
    assert not feed['unavailable'] and len(feed['sources'])==8,feed
    assert len(feed['events'])==1 and 'Sensitive' not in str(feed) and not feed['events'][0]['seen']
    assert client.post(url+'/api/inbox/read',headers=member,json={'ids':['h:1']}).status_code==400
    page.wait_for_selector('#badge')
    page.click('#bell')
    page.wait_for_selector('.personal article')
    with page.expect_popup() as popup:
        page.locator('.personal article button').last.click()
    tab=popup.value
    tab.wait_for_selector('#ticket')
    assert tab.inner_text('#ticket').startswith('#'+str(tid)),tab.url
    tab.close()
    page.wait_for_selector('#badge',state='hidden')
    assert client.get(url+'/api/inbox',headers=member).json()['events'][0]['seen']
    # All fixtures use disposable databases. No external delivery or probes.
    with closing(sqlite3.connect(paths_tmp['monitor']/'data/monitor.sqlite')) as db,db:
        db.execute("""INSERT INTO monitors(name,kind,target,interval,threshold,public,due,pause)
                   VALUES('Example','http','http://127.0.0.1',60,2,0,unixepoch()+3600,unixepoch()+3600)""")
        db.execute("INSERT INTO events(service,at,kind,detail) VALUES(1,unixepoch()-120,'tls','Sensitive')")
    with closing(sqlite3.connect(paths_tmp['flow']/'data/flow.sqlite')) as db,db:
        db.execute("INSERT INTO runs(rule,created,action,state) VALUES(1,unixepoch()-180,'notify','done')")
    with closing(sqlite3.connect(paths_tmp['notify']/'data/notify.sqlite')) as db,db:
        db.execute("INSERT INTO jobs(event,state,created) VALUES('example','failed',unixepoch()-300)")
    forms=urls['forms']
    auth=client.post(forms+'/api/login',json={'password':password}).raise_for_status().json()
    form=client.post(forms+'/api/forms?action=publish',headers={'Authorization':'Bearer '+auth['token']},
        json=dict(title='Example',description='',fields=[dict(id='n',kind='name',label='Name',required=True)])).raise_for_status()
    public=forms+'/api/public/'+form.json()['id']
    client.post(public,json=dict(version=client.get(public).json()['version'],answers={'n':'Sensitive'})).raise_for_status()
    with closing(sqlite3.connect(paths_tmp['analytics']/'data/analytics.sqlite')) as db,db:
        site='a'*24
        db.execute("INSERT INTO sites VALUES(?,?,90,'sent')",(site,'https://example.invalid'))
        db.execute("INSERT INTO visits(site,day,sid) VALUES(?,date('now','-1 day'),'test')",(site,))
        db.execute("INSERT INTO hits(visit,path,event) VALUES(last_insert_rowid(),'/','sent')")
    with closing(sqlite3.connect(paths_tmp['portal']/'data/portal.sqlite')) as db,db:
        db.execute("INSERT INTO items(client,author,kind,title,body,created) VALUES(1,0,'message','Example','Sensitive',unixepoch())")
    with closing(sqlite3.connect(paths_tmp['docs']/'data/docs.sqlite')) as db,db:
        db.execute("INSERT INTO template_activity(template,at) VALUES(1,unixepoch())")
    expanded=client.get(url+'/api/inbox',headers=member).json()
    assert len(expanded['events'])==8 and 'Sensitive' not in str(expanded),expanded
    page.keyboard.press("Escape")
    page.keyboard.press('Control+k')
    page.fill('.finder input','Example')
    page.press('.finder input','Enter')
    page.locator('.matches button').nth(1).wait_for(timeout=6000)
    assert 'Недоступны' not in page.inner_text('#detail'),page.inner_text('#detail')
    assert 'Private' in page.inner_text('#detail')
    page.select_option('.finder select','forms')
    page.fill('.finder input','Sensitive')
    page.press('.finder input','Enter')
    page.locator('.matches button').first.wait_for(timeout=6000)
    assert page.locator('.matches button').count()==1 and 'Sensitive' not in page.inner_text('#detail')
    with page.expect_popup() as popup:
        page.keyboard.press('Enter')
    popup.value.wait_for_selector('.reply:focus',timeout=8000)
    popup.value.close()
    page.keyboard.press('Escape')
    page.click('#bell')
    page.locator('.personal article').nth(7).wait_for()
    if os.getenv('WORKSPACE_SCREENSHOT'):
        page.keyboard.press('Escape')
        page.screenshot(path=os.environ['WORKSPACE_SCREENSHOT'],full_page=True)
        page.click('#bell')
        page.locator('.personal article').nth(7).wait_for()
    if os.getenv('INBOX_SCREENSHOT'):
        page.set_viewport_size({"width":1280,"height":1150})
        page.locator("#close").blur()
        page.locator('#detail').screenshot(path=os.environ['INBOX_SCREENSHOT'])
    for source,selector in [('monitor','dialog[open]'),('flow','.run:focus'),('notify','#job-1:focus'),('forms','.reply:focus'),('docs','#editor:not([hidden])'),('analytics','#report:not([hidden])'),('portal','#activity-1')]:
        page.locator('.personal select').first.select_option(source)
        with page.expect_popup() as popup:
            page.locator('.personal article button').last.click()
        tab=popup.value
        tab.wait_for_selector(selector)
        tab.close()
    page.locator('.personal select').first.select_option('desk')
    page.click('.personal summary')
    page.uncheck('.personal details input[value=desk]')
    page.click('.personal details button.primary')
    page.wait_for_selector('.personal article',state='detached')
    page.reload()
    page.wait_for_selector('#workspace .bz-card')
    page.click('#bell')
    page.wait_for_selector('.personal details input[value=desk]',state='attached')
    assert not page.is_checked('.personal details input[value=desk]')
    assert not client.get(url+'/api/inbox',headers=owner).json()['muted']
    page.keyboard.press('Escape')
    with closing(sqlite3.connect(paths_tmp['docs']/'data/docs.sqlite')) as db,db:
        db.executemany('''INSERT INTO archive(id,payload,number,title,customer,created,pdf,docx)
            VALUES(?, '{}', ?, 'Invoice', ?, '2026-01-01', X'', X'')''',
            [(i,str(i),'Соколов' if i==1 else 'Example') for i in range(1,33)])
    page.click('#search')
    page.select_option('.finder select','docs')
    page.fill('.finder input','соколов')
    page.click('.finder button')
    with page.expect_popup() as popup:
        page.locator('.matches button').first.click(timeout=6000)
    popup.value.wait_for_selector('#records :focus',timeout=8000)
    assert 'Соколов' in popup.value.inner_text('#records')
    popup.value.close()
    page.keyboard.press('Escape')
    page.get_by_text('Автоматизации',exact=True).first.click()
    frame=page.frame_locator('.flow-dialog iframe')
    frame.locator('#add').click(timeout=9000)
    frame.locator('#preview').click()
    frame.locator('#result').get_by_text('Условие выполнено',exact=False).first.wait_for()
    if os.getenv('FLOW_SCREENSHOT'):
        page.locator('#detail').screenshot(path=os.environ['FLOW_SCREENSHOT'])
    frame.locator('#editor button.primary').click()
    frame.locator('#secret[open]').wait_for()
    frame.locator('#close').click()
    frame.get_by_text('Пауза',exact=True).click()
    frame.get_by_text('Продолжить',exact=True).wait_for()
    page.click('#close')
    for app,storage in apps.items():
        grant = client.post(url+'/api/sso/'+app,headers=member).raise_for_status().json()
        def send(origin, ticket):
            return client.post(grant['url'],data={'ticket':ticket},headers={'Origin':origin}).status_code
        ticket = grant['ticket']
        if app in feed['sources']:
            assert client.get(urls[app]+'/api/hub/inbox',headers={'Authorization':'Bearer '+ticket}).status_code==403
        assert send('https://invalid.example',ticket)==403
        assert send(url,ticket+'z')==403
        assert send(url,ticket)==200,app
        assert send(url,ticket)==403
        with page.expect_popup() as popup:
            page.locator('#workspace .bz-card').filter(has_text=app.capitalize()).locator('button').click()
        tab = popup.value
        tab.wait_for_url(urls[app]+'/',timeout=5000)
        tab.wait_for_timeout(350)
        assert tab.evaluate('key=>!!sessionStorage.getItem(key)',storage),app
        assert tab.evaluate('!window.opener')
        if app in paths:
            token = tab.evaluate('key=>sessionStorage.getItem(key)',storage)
            result = client.post(urls[app]+paths[app],json=dict(login='new',name='New',password=password)
                if app=='desk' else dict(login='new',name='New'),headers={'Authorization':'Bearer '+token})
            assert result.status_code==403,(app,result.status_code)
        tab.close()
        print(app,'OK',flush=True)
    page.set_viewport_size(dict(width=375,height=800))
    assert page.evaluate('document.documentElement.scrollWidth')<=375
    hub.terminate()
    hub.wait()
    assert client.post(urls['desk']+'/api/login',json=dict(login='admin',password=password)).is_success
    assert client.post(urls["monitor"]+"/api/login",json=dict(password=password)).is_success
    assert client.post(urls["flow"]+"/api/login",json=dict(password=password)).is_success
    print('Local login without Hub OK')
