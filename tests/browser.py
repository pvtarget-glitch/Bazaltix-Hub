"""Linux smoke test. Uses local Git fixtures and a fake Docker executable only."""
import os
import secrets
import shutil
import socket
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
    for name in ("bridge.py","agent.py","main.py"):
        shutil.copyfile(SOURCE/name,hub/name)
    for name in ("static","assets"):
        (hub/name).symlink_to(SOURCE/name)
    tools=root/"bin"
    tools.mkdir()
    executable(tools/"docker",r'''
case "$1" in
 ps) echo '123456789abc|bazaltix-forms|forms|running|32kB (virtual 101MB)' ;;
 stats) echo '123456789abc|2.3%|45MiB / 3GiB' ;;
 logs) echo 'Data ready'; echo 'Authorization: private-value' ;;
 network|stop|start) : ;;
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
    (fixture/"main.py").write_text('def manifest(): return dict(spec="1.0")')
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
    for p in ("CRM","PORTAL","DOCS","DESK","FORMS","ANALYTICS","CMS"):
        env[p+"_URL"]=""
    bridge=start("bridge.py")
    api=start("main.py")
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
    a.fill("input",env["ADMIN_PASSWORD"])
    a.click("#login button")
    a.get_by_text("Агент подключён",exact=True).wait_for()
    def tab(text):
        a.locator("nav").get_by_text(text,exact=True).click()
    def finish():
        a.click("#body form button")
        a.locator("#cards .listrow").first.get_by_text("Готово",exact=True).wait_for()
    a.locator("article").filter(has_text="Bazaltix Forms").get_by_text("Установить").click()
    finish()
    forms=root/"Bazaltix-Forms"
    assert (forms/".env").is_file()
    (fixture/"updated").touch()
    commit()
    tab("Приложения")
    a.locator("article").filter(has_text="Bazaltix Forms").get_by_text("Подробнее").click()
    a.locator("#body").get_by_text("Обновить",exact=True).click()
    finish()
    assert (forms/"updated").exists() and list((root/"bazaltix-backups").glob("forms-*/manifest.json"))
    tab("Интеграции")
    a.get_by_text("Подключение",exact=True).first.click()
    secret=secrets.token_hex(32)
    a.fill("#body input",secret)
    finish()
    assert secret in (forms/".env").read_text()
    assert secret not in a.content()
    tab("Ресурсы")
    a.get_by_text("45MiB",exact=True).wait_for()
    assert a.evaluate("document.documentElement.scrollWidth")<=375
    a.locator(".resource button").click()
    a.locator("pre").filter(has_text="Data ready").wait_for()
    assert "private-value" not in a.locator("pre").inner_text()
    a.click("#close")
    bridge.terminate()
    bridge.wait()
    a.click("#refresh")
    a.get_by_text("Агент выключен",exact=True).wait_for()
    assert not errors,errors
    print("Agent browser workflow OK")
