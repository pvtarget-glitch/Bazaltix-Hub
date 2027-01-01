"""Run against temporary copies of Hub and eight sibling Bazaltix projects."""
from contextlib import ExitStack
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
    page.get_by_text('Пользователи',exact=True).click()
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
    member = {'Authorization':'Bearer '+page.evaluate('sessionStorage.hub'),'Origin':url}
    assert client.get(url+'/api/users',headers=member).status_code==403
    assert client.post(url+'/api/sso/crm',headers=member).status_code==403
    for app,storage in apps.items():
        grant = client.post(url+'/api/sso/'+app,headers=member).raise_for_status().json()
        def send(origin, ticket):
            return client.post(grant['url'],data={'ticket':ticket},headers={'Origin':origin}).status_code
        ticket = grant['ticket']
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
