"""Linux smoke test. Uses local Git fixtures and a fake Docker executable only."""
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess as sp
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from playwright.sync_api import sync_playwright

SOURCE=Path(__file__).resolve().parents[1]
GIT=shutil.which("git")


def executable(path,body):
    path.write_text("#!/bin/sh\nset -eu\n"+body)
    path.chmod(0o700)


with ExitStack() as stack:
    root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
    hub=root/"hub"
    hub.mkdir()
    for name in ("cutover.py","volume_switch.py","transfer.py","recovery.py","fleet.py","self_update.py","bindings.py","routes.py","settings.py","wizard.py","pairing.py","pair.py","diagnostics.py","bridge.py","agent.py","main.py","inbox.py","automation.py","accounts.py","vault.py","compatibility.py","rehearsal.py","probe_sqlite.py","probe.cjs"):
        shutil.copyfile(SOURCE/name,hub/name)
    for name in ("static","assets"):
        (hub/name).symlink_to(SOURCE/name)
    tools=root/"bin"
    tools.mkdir()
    executable(tools/"notify-send",'echo "$@" >> "$HOME/notifications"\n')
    executable(tools/"docker",r'''
case "$1" in
 exec) cat >/dev/null
       if [ -n "${11:-}" ]; then echo receipt; else echo authorized; fi ;;
 inspect) case "$*" in
   *working_dir*) printf '%064d|bazaltix-forms|%s/Bazaltix-Forms|forms|running|healthy\n' 1 "$HOME" ;;
   *) echo 'running|healthy' ;;
 esac ;;
 restart) echo restart >> "$HOME/control" ;;
 ps) if [ "$2" = "-aq" ]; then printf '%064d\n' 1; exit 0; fi
     if [ "$3" = "status=running" ] && [ "$4" = "--filter" ]; then echo '123456789abc'; exit 0; fi
     echo '123456789abc|bazaltix-forms|forms|running|32kB (virtual 101MB)' ;;
 stats) echo '123456789abc|2.3%|45MiB / 3GiB' ;;
 logs) echo 'Data ready'; echo 'Authorization: private-value' ;;
 network|stop|start|rm|image) : ;;
 build) cat >/dev/null ;;
 run) test "$2" = "--cidfile" || exit 98
      printf '%064d' 1 > "$3"
      cat >/dev/null
      echo '{"version":"0.4.0","changes":0}' ;;
 compose) echo 123456789abc ;;
 cp) python3 -c 'import sqlite3,sys;sqlite3.connect(sys.argv[1]+"/forms.db").execute("CREATE TABLE forms(id)")' "$3" ;;
 *) exit 99 ;;
esac
''')
    executable(tools/"git",r'''
case "$1" in
 fetch) exec "$REAL_GIT" fetch --no-tags "$FIXTURE" refs/heads/main ;;
 clone) "$REAL_GIT" clone "$FIXTURE" "$5"; "$REAL_GIT" -C "$5" remote set-url origin "$4" ;;
 *) exec "$REAL_GIT" "$@" ;;
esac
''')
    fixture=root/"upstream"
    env=dict(os.environ,PATH=str(tools)+":"+os.environ["PATH"],HOME=str(root),
             REAL_GIT=GIT,FIXTURE=str(fixture),ADMIN_PASSWORD=secrets.token_hex(18))
    def git(folder,*args):
        sp.run([GIT,*args],cwd=folder,env=env,check=True)
    def commit():
        git(fixture,"add",".")
        git(fixture,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","fixture")
    fixture.mkdir()
    git(fixture,"init","-b","main","-q")
    (fixture/"main.py").write_text('''def manifest():
    return dict(id="forms", spec="1.0", version="0.4.0", api=[], accepts=[], publishes=[])
def initialize():
    db.executescript("CREATE TABLE IF NOT EXISTS forms(id);")''')
    (fixture/".gitignore").write_text(".env\n")
    (fixture/"compose.analytics.yaml").touch()
    executable(fixture/"setup.sh",'test -f .env || echo OTHER=1 > .env\n')
    commit()
    analytics=root/"Bazaltix-Analytics"
    git(root,"clone","-q",str(fixture),str(analytics))
    with socket.socket() as test:
        test.bind(("127.0.0.1",0))
        env["HUB_PORT"]=str(test.getsockname()[1])
    def start(program):
        proc=sp.Popen([sys.executable,program],cwd=hub,env=env)
        stack.callback(proc.wait)
        stack.callback(proc.terminate)
        return proc
    for p in ("CRM","PORTAL","DOCS","DESK","FORMS","ANALYTICS","MONITOR","FLOW","CMS"):
        env[p+"_URL"]=""
    env["MONITOR_URL"]="http://127.0.0.1:8150"
    bridge=start("bridge.py")
    api=start("main.py")
    env.pop("MONITOR_URL")  # only the test web process needs a catalogue URL
    driver=stack.enter_context(sync_playwright())
    browser=driver.chromium.launch(executable_path=os.getenv("CHROMIUM") or None)
    a=browser.new_page(viewport=dict(width=375,height=800))
    a.set_default_timeout(9000)
    errors=[]
    a.on("pageerror",lambda e: errors.append(str(e)))
    for i in range(60):
        try:
            a.goto("http://127.0.0.1:"+env["HUB_PORT"])
            break
        except Exception:
            time.sleep(.15)
    a.fill("input[name=password]",env["ADMIN_PASSWORD"])
    a.click("#login button")
    a.click("#mode")
    a.get_by_text("Агент подключён",exact=True).wait_for()
    def tab(text):
        a.locator("nav").get_by_text(text,exact=True).click()
    def finish():
        a.click("#body form button")
        a.locator("#cards .listrow").first.get_by_text("Готово",exact=True).wait_for()
    a.locator(".edge").first.wait_for(state="attached")
    assert a.locator(".map-node").count()==11
    assert a.locator(".edge").count()==20
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    a.locator(".edge[data-pair='crm:notify'] circle").click()
    a.locator('.map-panel').get_by_text('Подключение').click()
    a.locator('#body').get_by_text('WEBHOOK_TARGETS',exact=False).wait_for()
    a.click('#close')
    a.locator('.map-back').click()
    # Isolate the confirmation UI from external delivery.
    sent=[]
    def mock_notify(route):
        req=route.request
        if req.url.endswith('/notify/test'):
            sent.append(req.post_data_json)
            return route.fulfill(json={"job":11})
        if req.url.endswith('/test/11'):
            return route.fulfill(json={"state":"sent","tries":1})
        if req.method=='POST':
            assert req.post_data_json["events"]==["crm.order.created.v1"]
            assert req.post_data_json["targets"]==[2]
            assert req.post_data_json["source"]==7
            return route.fulfill(json={"job":{"state":"done","result":{"added":1}}})
        route.fulfill(json=dict(revision="a"*64,crm=[dict(id=7,name="CRM")],targets=[
            dict(id=1,name="Поддержка",channel="Telegram",kind="topic"),
            dict(id=2,name="Продажи",channel="Telegram",kind="topic"),
            dict(id=3,name="Дежурный",channel="SMTP",kind="email")]))
    a.route("**/api/notify**",mock_notify)
    a.locator(".edge[data-pair='crm:notify'] circle").click()
    a.locator('.map-panel').get_by_text('Подключение').click()
    a.locator('.routing select').select_option('7')
    a.locator(".routing label").filter(has_text="Новый заказ").click()
    a.get_by_text("К получателям").click()
    a.locator(".routing label").filter(has_text="Продажи").click()
    assert a.evaluate("document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth")
    if os.getenv("CAPTURE_ROUTES"):
        a.locator('dialog').screenshot(path=SOURCE/'assets/routes.png')
    a.get_by_text("Проверить настройки",exact=True).click()
    a.get_by_text("Применить маршрут").click()
    test=a.get_by_text("Проверить доставку · Продажи")
    a.once("dialog",lambda d:d.dismiss())
    test.click()
    assert not sent
    a.once("dialog",lambda d:d.accept())
    test.click()
    a.locator('.routing').get_by_text('Отправлено',exact=True).wait_for()
    assert sent==[dict(target=2,confirm=True,revision="a"*64)]
    a.unroute("**/api/notify**",mock_notify)
    a.click('#close')
    changes=[]
    def mock_routes(route):
        if route.request.method=="POST":
            changes.append(route.request.post_data_json)
            return route.fulfill(json={"code":"ok"})
        return route.fulfill(json=dict(revision="b"*64,more=False,
            targets=[dict(id=1,name="Продажи",channel="Telegram"),dict(id=2,name="Дежурный",channel="SMTP")],
            sources=[dict(id=7,name="CRM",enabled=1)],
            rules=[dict(id=4,source=7,enabled=1,event="crm.order.created.v1",target=1)],
            jobs=[dict(id=20,source=7,target=1,event="crm.order.created.v1",state="failed",
                       created=1798809000,tries=5,error="Telegram HTTP 429",copies=1),
                  dict(id=19,source=7,target=2,event="crm.order.stage.v1",state="sent",
                       created=1798808000,sent_at=1798808001,tries=1,error="",copies=1)]))
    a.route("**/api/notify/routes/**",mock_routes)
    a.locator('.map-panel').get_by_text('Правила и доставки').click()
    panel=a.locator('.delivery')
    panel.get_by_text('Изменить',exact=True).click()
    panel.locator('select').last.select_option('2')
    a.once("dialog",lambda d:d.accept())
    panel.get_by_text('Сохранить',exact=True).click()
    panel.get_by_text('Сохранено',exact=True).wait_for()
    assert changes[-1]['target']==2 and changes[-1]['enabled']
    panel.get_by_text('Доставки',exact=True).click()
    panel.get_by_text("Telegram HTTP 429",exact=True).wait_for()
    assert a.evaluate("document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth")
    if os.getenv("CAPTURE_DELIVERY"):
        a.locator('dialog').screenshot(path=SOURCE/'assets/delivery.png')
    a.once("dialog",lambda d:d.dismiss())
    panel.get_by_text('Повторить',exact=True).click()
    assert len(changes)==1
    a.once("dialog",lambda d:d.accept())
    panel.get_by_text('Повторить',exact=True).click()
    panel.get_by_text('Доставка возвращена в очередь.').wait_for()
    assert changes[-1]['action']=='retry' and changes[-1]['id']==20
    a.click('#close')
    a.unroute("**/api/notify/routes/**",mock_routes)
    a.locator('.map-back').click()
    a.locator(".edge[data-pair='forms:crm'] circle").click()
    a.locator(".map-panel").get_by_text("Диагностика").click()
    a.locator("#body").get_by_text("Проверка пройдена").wait_for()
    a.click("#close")
    a.locator(".edge.verified").first.wait_for(state="attached")
    a.locator(".map-tools").get_by_text("+ Соединить").click()
    a.locator(".map-node[data-id=docs]").click()
    assert a.locator(".map-node[data-id=monitor]").is_disabled()
    a.locator(".map-node[data-id=forms]").click()
    a.locator(".map-panel h2").get_by_text("Docs → Forms").wait_for()
    a.locator(".map-panel").get_by_text("Подключение").click()
    a.locator("#heading").get_by_text("Подключить · Docs → Forms").wait_for()
    a.click("#close")
    a.locator(".map-back").click()
    a.locator(".edge[data-pair='flow:desk'] circle").click()
    a.locator(".map-panel h2").get_by_text("Flow → Desk").wait_for()
    a.locator(".map-panel").get_by_text("Подключение").click()
    a.locator("#body").get_by_text("2. Подключите Flow к Desk").wait_for()
    a.click("#close")
    a.locator(".map-back").click()
    a.locator(".map-route[data-pair='cms:forms']").click()
    assert not a.locator(".map-panel").get_by_text("Подключение",exact=True).count()
    a.locator(".map-panel").get_by_text("Наблюдать",exact=True).click()
    a.locator(".map-panel").get_by_text("Снять с контроля").click()
    a.locator(".map-panel").get_by_text("Наблюдать",exact=True).wait_for()
    tab("Приложения")
    a.locator("article").filter(has_text="Bazaltix Forms").get_by_text("Установить").click()
    finish()
    forms=root/"Bazaltix-Forms"
    assert (forms/".env").is_file()
    (fixture/"updated").touch()
    commit()
    tab("Приложения")
    a.locator("article").filter(has_text="Bazaltix Forms").get_by_text("Подробнее").click()
    a.locator("#body").get_by_text("Проверить обновления",exact=True).click()
    finish()
    tab("Приложения")
    a.locator("article").filter(has_text="Bazaltix Forms").get_by_text("Подробнее").click()
    a.locator("#body").get_by_text("Обновить",exact=True).click()
    finish()
    a.locator("#cards .listrow").first.get_by_text("Проверено на копии",exact=False).wait_for()
    assert (forms/"updated").exists() and list((root/"bazaltix-backups").glob("forms-*/manifest.json"))
    tab("Интеграции")
    assert a.locator(".pair-card").count()==20
    a.locator(".pair-card").filter(has_text="Заявки в заказы").get_by_text("Диагностика",exact=True).click()
    a.get_by_text("Тест доставки",exact=True).click()
    a.get_by_text("Отправить тест",exact=True).click()
    a.locator("#body code").filter(has_text="ID ·").wait_for()
    a.click("#close")
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    a.select_option(".link-filter select","portal")
    assert a.locator(".pair-card").count()==4
    a.locator(".pair-card").filter(has_text="Заказы и документы").get_by_text("Наблюдать",exact=True).click()
    a.get_by_text("Снять с контроля",exact=True).wait_for()
    a.locator(".link-filter button").filter(has_text="Наблюдаемые").click()
    assert a.locator(".pair-card").count()==1
    a.get_by_text("Как проверить",exact=True).click()
    a.locator("#body .service-check").nth(2).wait_for()
    a.click("#close")
    a.select_option(".link-filter select","")
    a.locator(".link-filter button").filter(has_text="Все").click()
    a.get_by_text("Подключение",exact=True).first.click()
    secret=secrets.token_hex(32)
    a.fill("#body input",secret)
    finish()
    assert secret in (forms/".env").read_text()
    assert secret not in a.content()
    tab("Обслуживание")
    forms_row=a.locator(".fleet-card").filter(has_text="Forms").first
    forms_row.locator("input").check()
    a.get_by_role("button",name="Проверить версии · 1",exact=True).click()
    a.get_by_role("button",name="Отмена",exact=True).click()
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    forms_row.get_by_role("button",name="Перезапустить",exact=True).click()
    a.locator("#body").get_by_text("Подтвердить",exact=True).click()
    a.locator("#cards .listrow").first.locator(".pill.ok").wait_for()
    assert (root/"control").read_text().strip()=="restart"
    tab("Ресурсы")
    a.get_by_text("45MiB",exact=True).wait_for()
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    a.locator(".resource button").click()
    a.locator("pre").filter(has_text="Data ready").wait_for()
    assert "private-value" not in a.locator("pre").inner_text()
    a.click("#close")
    a.locator("#tabs button").filter(has_text="Уведомления").click()
    a.get_by_text("Отметить все прочитанными").click()
    a.locator("#tabs .counter").wait_for(state="detached")
    a.get_by_text("Включить уведомления Linux",exact=True).click()
    a.get_by_text("Отключить уведомления Linux",exact=True).wait_for()
    tab("Расписание")
    plans=a.locator(".plan").filter(has_text="Forms")
    for i,clock in enumerate(("02:30","10:00")):
        plans.locator("button").nth(i).click()
        a.select_option("#body select","3")
        a.fill("#body input",clock)
        a.get_by_text("Включить расписание",exact=True).click()
        plans.get_by_text("Четверг · "+clock,exact=True).wait_for()
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    bridge.terminate()
    bridge.wait()
    # Simulate a sleeping host. A late backup must never stop the service on wake.
    state=hub/".agent"/"automation.sqlite"
    db=sqlite3.connect(state)
    with db:
        db.execute("UPDATE schedules SET due=?",(int(time.time())-3600,))
    db.close()
    (fixture/"later").touch()
    commit()
    bridge=start("bridge.py")
    for _ in range(150):
        if "Пропущено" in (root/"notifications").read_text():
            break
        time.sleep(.1)
    assert "Пропущено" in (root/"notifications").read_text()
    for _ in range(160):
        info=json.loads((hub/"reports/forms.json").read_text())
        if info["head"]!=info["tip"]:
            break
        time.sleep(.1)
    else:
        raise AssertionError("The scheduled check did not run")
    assert not (forms/"later").exists()
    assert len(list((root/"bazaltix-backups").glob("forms-*/manifest.json")))==2
    a.click("#refresh")
    a.locator("#tabs .counter").filter(has_text="2").wait_for()
    a.locator("#tabs button").filter(has_text="Уведомления").click()
    a.get_by_text("Копия пропущена из-за опоздания").wait_for()
    a.get_by_text("В main есть изменения").first.wait_for()
    assert "В main есть изменения" in (root/"notifications").read_text()
    a.get_by_text("Отметить все прочитанными").click()
    a.locator("#tabs .counter").wait_for(state="detached")
    a.reload()
    a.get_by_text("Агент подключён",exact=True).wait_for()
    assert a.locator("#tabs .counter").count()==0
    tab("Расписание")
    plans.get_by_text("Четверг · 02:30",exact=True).wait_for()
    # A backup due just before startup does run and is verified by agent.py.
    bridge.terminate()
    bridge.wait()
    db=sqlite3.connect(state)
    with db:
        db.execute("UPDATE schedules SET due=? WHERE action='backup'",(int(time.time())-30,))
    db.close()
    bridge=start("bridge.py")
    for _ in range(100):
        db=sqlite3.connect(state)
        result=db.execute("SELECT action,state FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
        db.close()
        if result==("backup","done"):
            break
        time.sleep(.1)
    assert result==("backup","done")
    assert len(list((root/"bazaltix-backups").glob("forms-*/manifest.json")))==3
    a.click("#refresh")
    a.locator("#agent").get_by_text("Создать копию · Forms · Готово",exact=True).wait_for()
    plans.locator("button").first.click()
    a.get_by_text("Отключить",exact=True).click()
    plans.get_by_text("Выключено",exact=True).wait_for()
    tab("Копии")
    a.locator(".copy-row").first.wait_for()
    assert a.locator(".copy-row").count()==3
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    a.get_by_text("Правила хранения",exact=True).click()
    a.locator("#body input[type=number]").first.fill("2")
    a.locator("#body input[type=number]").last.fill("7")
    a.locator("#body button").click()
    a.get_by_text("Минимум копий · 2",exact=False).wait_for()
    first=a.locator(".copy-row").first
    first.get_by_text("Защитить",exact=True).click()
    first.get_by_text("Защищена",exact=True).wait_for()
    first.get_by_text("Пробный запуск",exact=True).click()
    a.check("#body input[type=checkbox]")
    finish()
    a.locator("#cards .listrow").first.get_by_text("Проверено на копии",exact=False).wait_for()
    tab("Копии")
    first.get_by_text("Восстановить",exact=True).click()
    a.get_by_text("Проверить копию",exact=True).click()
    a.get_by_text("Восстановить отдельно",exact=True).wait_for()
    assert a.locator("#body button").is_disabled()
    a.check("#body input[type=checkbox]")
    a.locator("#body button").click()
    a.locator("#cards .listrow").first.locator("code").filter(has_text="recovery-forms-").wait_for()
    assert len(list((root/"bazaltix-backups").glob("recovery-forms-*/payload/data/forms.db")))==1
    assert secret in (forms/".env").read_text()
    assert secret not in a.content()
    # Age only our disposable fixture's index. Pinned copies are outside the keep count.
    db=sqlite3.connect(hub/".agent"/"vault.sqlite")
    with db:
        db.execute("UPDATE copies SET created=created-864000")
    db.close()
    tab("Копии")
    first.get_by_text("Снять защиту",exact=True).wait_for()
    assert not a.locator("#cards button").filter(has_text="Очистить").count()
    first.get_by_text("Снять защиту",exact=True).click()
    a.locator("#cards button").filter(has_text="Очистить · 1").click()
    assert a.locator("#body button").is_disabled()
    a.check("#body input[type=checkbox]")
    a.locator("#body button").click()
    a.get_by_text("Удалено копий · 1",exact=True).wait_for()
    assert len(list((root/"bazaltix-backups").glob("forms-*/manifest.json")))==2
    assert len(list((root/"bazaltix-backups").glob("recovery-forms-*/payload/data/forms.db")))==1
    tab("Восстановление")
    panel=a.locator(".storage.recovery")
    panel.locator(".row").filter(has_text="Forms").get_by_text("Выбрать",exact=True).click()
    a.locator("#body button").first.click()
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    panel.get_by_text("Проверить набор",exact=True).click()
    a.get_by_text("2. Перейти к восстановлению",exact=True).click()
    apply=a.locator("#body button")
    assert apply.is_disabled()
    a.check("#body input[type=checkbox]")
    apply.click()
    a.get_by_text("Данные восстановлены отдельно.",exact=False).wait_for()
    assert len(list((root/"bazaltix-backups").glob("recovery-forms-*/payload/data/forms.db")))==2
    assert secret in (forms/".env").read_text() and secret not in a.content()
    # Force multiple RPC blocks in both directions.
    docker=tools/"docker"
    docker.write_text(docker.read_text().replace(" cp) python3", ' cp) head -c 420000 /dev/urandom > "$3/media.bin"; python3'))
    tab("Перенос")
    a.get_by_text("Новые копии",exact=True).click()
    a.check("#body input[name=forms]")
    phrase=secrets.token_hex(18)
    for field in a.locator("#body input[type=password]").all():
        field.fill(phrase)
    a.get_by_text("Создать архив",exact=True).click()
    with a.expect_download() as downloaded:
        a.get_by_text("Скачать архив",exact=True).first.click()
    target=root/"test.zip.gpg"
    downloaded.value.save_as(target)
    assert target.stat().st_size>420000 and secret.encode() not in target.read_bytes()
    tab("Перенос")
    a.get_by_text("Загрузить архив",exact=True).click()
    a.locator("#body input[type=file]").set_input_files(target)
    a.fill("#body input[type=password]",phrase)
    a.check("#body input[type=checkbox]")
    a.get_by_text("Проверить и импортировать",exact=True).click()
    a.get_by_text("Установка и связи",exact=True).click()
    assert a.locator("#body input[name=forms]").is_checked()
    a.click("#close")
    a.get_by_text("Открыть в восстановлении",exact=True).click()
    panel.get_by_text("Выбор копий · 1",exact=False).wait_for()
    assert phrase not in a.content() and secret not in a.content()
    # Test the real volume helper on a disposable directory, including failed startup.
    live=root/"live"
    live.mkdir()
    (live/"previous").write_text("original")
    (forms/"compose.yaml").touch()
    git(forms,"add","compose.yaml")
    git(forms,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","--allow-empty","-qm","compose")
    executable(docker,r'''
case "$1" in
 ps) printf '%064d\n' 1 ;;
 inspect) case "$*" in
   *working_dir*) printf '%064d|bazaltix-forms|%s/Bazaltix-Forms|forms|running|healthy\n' 1 "$HOME" ;;
   *Mounts*) echo '[{"Destination":"/app/data","RW":true,"Name":"bazaltix-forms_responses","Type":"volume"}]' ;;
   *Image*) printf 'sha256:%064d\n' 1 ;;
   *Labels*) printf '[{"com.docker.compose.project.working_dir":"%s","com.docker.compose.project.config_files":"%s/compose.yaml","com.docker.compose.project":"bazaltix-forms","com.docker.compose.service":"forms"},[],"healthy"]\n' "$HOME/Bazaltix-Forms" "$HOME/Bazaltix-Forms" ;;
   *Health*) if [ -e "$HOME/stopped" ]; then echo 'exited|none'; else echo 'running|healthy'; fi ;;
   *) if [ -e "$HOME/stopped" ]; then echo exited; else echo running; fi ;;
 esac ;;
 run) if [ "$2" = "--cidfile" ]; then
        printf '%064d' 1 > "$3"
        cat >/dev/null
        echo '{"version":"0.4.0","changes":0}'
      else
        python3 -c 'import sys;from pathlib import Path;sys.path.insert(0,str(Path.home()/"hub"));import volume_switch;volume_switch.switch(Path.home()/"live",*sys.argv[-3:],sys.stdin.buffer)' "$@"
      fi ;;
 compose) if [ -e "$HOME/bad" ] && [ -f "$HOME/live/media.bin" ]; then exit 3; fi
          echo 0.4.0 ;;
 stop) touch "$HOME/stopped" ;;
 start) rm -f "$HOME/stopped" ;;
 cp) python3 -c 'import sqlite3,sys;sqlite3.connect(sys.argv[1]+"/forms.db").execute("CREATE TABLE forms(id)")' "$3" ;;
 rm) : ;;
 *) exit 99 ;;
esac
''')
    for bad in [True,False]:
        if bad:
            (root/"bad").touch()
        else:
            (root/"bad").unlink()
            tab("Восстановление")
            panel.locator(".row").filter(has_text="Forms").get_by_text("Выбрать",exact=True).click()
            a.locator("#body button").filter(has_text="forms-").nth(1).click()
        panel.get_by_text("Проверить набор",exact=True).click()
        current=a.locator("#cards .listrow").first
        current.get_by_text("Заменить рабочие данные…",exact=True).click()
        assert a.locator("#body button").is_disabled()
        a.fill("#body input","ЗАМЕНИТЬ")
        a.locator("#body button").click()
        if bad:
            current.get_by_text("Прежние данные возвращены",exact=False).wait_for()
            assert (live/"previous").read_text()=="original"
        else:
            current.get_by_text("Forms · Запущено",exact=True).wait_for()
            assert (live/"media.bin").stat().st_size==420000 and not (live/"previous").exists()
        assert not list(live.glob(".hub-switch-*"))
    # Exercise the owner UI and real agent with temporary Compose metadata.
    monitor=root/"Bazaltix-Monitor"
    git(root,"clone","-q",str(fixture),str(monitor))
    git(monitor,"remote","set-url","origin","https://github.com/pvtarget-glitch/Bazaltix-Monitor.git")
    git(hub,"init","-q")
    for folder in (hub,monitor):
        (folder/"compose.yaml").write_text("BAZALTIX_HUB_KEY BAZALTIX_HUB_ORIGIN")
        (folder/".env").write_text("HUB_PORT="+env["HUB_PORT"]+"\n")
        git(folder,"add","compose.yaml")
        git(folder,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","fixture")
    executable(tools/"docker",r'''
case "$1" in
 ps) echo 123456789abc ;;
 inspect) python3 - <<'PY'
import os,json,pathlib
p=pathlib.Path.cwd()
print(json.dumps([{"com.docker.compose.project.working_dir":str(p),
 "com.docker.compose.project.config_files":str(p/"compose.yaml"),
 "com.docker.compose.project":p.name.lower(),
 "com.docker.compose.service":"hub" if p.name=="hub" else p.name.split("-")[-1].lower()},
 (p/".env").read_text().splitlines(),"healthy"]))
PY
 ;;
 compose) echo "$@" >> "$HOME/commands"; case "$*" in *api/health*) echo 0.7.0 ;; esac ;;
 *) exit 99 ;;
esac
''')
    for action in ("Подключить","Отключить"):
        tab("Пользователи")
        a.get_by_role("button",name="Единый вход",exact=True).click()
        row=a.locator(".pair-row").filter(has_text="Monitor")
        row.get_by_role("button",name=action,exact=True).click()
        a.locator("#body").get_by_role("button",name=action,exact=True).click()
        a.locator("#cards .listrow").first.get_by_text("Проверены настройки",exact=False).wait_for()
        assert ("SSO_MONITOR_KEY=" in (hub/".env").read_text())==(action=="Подключить")
        assert "BAZALTIX_HUB_KEY" not in a.content()
    assert (root/"commands").read_text().count("--no-build")==4
    (fixture/"compose.yaml").write_text("BAZALTIX_HUB_KEY BAZALTIX_HUB_ORIGIN")
    commit()
    a.click("#wizard")
    def wizard_button(label):
        a.locator("#body").get_by_role("button",name=label,exact=True).click()
    wizard_button("Заявки и уведомления")
    wizard_button("Далее")
    assert a.locator('#body input[name="flow:notify"]').is_checked()
    assert a.locator('#body input[name="flow:portal"]').is_checked()
    wizard_button("Назад")
    wizard_button("Малый бизнес")
    assert a.locator("#body input[name=crm]").is_checked()
    wizard_button("Своя сборка")
    for item in ("docs","monitor"):
        a.locator(f"#body input[name={item}]").check()
    wizard_button("Далее")
    wizard_button("Далее")
    a.locator("#heading").get_by_text("Шаг 3",exact=False).wait_for()
    a.locator("#body input[name=monitor]").check()
    wizard_button("Далее")
    assert a.locator("#detail").evaluate("d=>d.scrollWidth<=d.clientWidth")
    wizard_button("Далее")
    wizard_button("Применить план")
    a.locator(".plan-progress").first.get_by_text("Выполнено 4 из 4",exact=True).wait_for()
    assert "SSO_MONITOR_KEY=" in (hub/".env").read_text()
    assert (root/"Bazaltix-Docs"/".env").exists()
    assert "BAZALTIX_HUB_KEY" not in a.content()
    tab("Настройки")
    a.locator("#cards .listrow").filter(has_text="Monitor").get_by_text("Настроить",exact=True).click()
    with socket.socket() as test:
        test.bind(("127.0.0.1",0))
        port=str(test.getsockname()[1])
    a.fill("#body input[name=MONITOR_PORT]",port)
    wizard_button("Проверить изменения")
    a.get_by_text("8150 → "+port,exact=True).wait_for()
    wizard_button("Назад")
    assert a.input_value("#body input[name=MONITOR_PORT]")==port
    wizard_button("Проверить изменения")
    wizard_button("Применить")
    a.locator("#cards .listrow").first.get_by_text("Настройки применены",exact=False).wait_for()
    assert "MONITOR_URL=http://127.0.0.1:"+port in (hub/".env").read_text()
    assert "MONITOR_PORT="+port in (monitor/".env").read_text()
    assert "SSO_MONITOR_KEY=" in (hub/".env").read_text()
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    bridge.terminate()
    bridge.wait()
    a.click("#refresh")
    a.get_by_text("Агент выключен",exact=True).wait_for()
    assert not errors,errors
    print("Agent browser workflow OK")
