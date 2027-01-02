"""Owner UI and real Hub agent with disposable Git projects and simulated Compose."""
from contextlib import ExitStack
from pathlib import Path
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import sync_playwright


with ExitStack() as stack:
    root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
    source=Path(__file__).resolve().parents[1]
    hub=root/"Bazaltix-Hub"
    hub.mkdir()
    for path in source.glob("*.py"):
        shutil.copyfile(path,hub/path.name)
    for folder in ("assets","static"):
        (hub/folder).symlink_to(source/folder)
    for name in ("CRM","Docs","Flow"):
        folder=root/("Bazaltix-"+name)
        folder.mkdir()
        (folder/"compose.yaml").touch()
        if name!="CRM":
            (folder/".env").write_text("ADMIN_PASSWORD=test\n")
        if name=="Docs":
            (folder/"compose.crm.yaml").touch()
        def git(*args):
            subprocess.run(["git",*args],cwd=folder,check=True)
        git("init","-q")
        git("remote","add","origin","https://github.com/pvtarget-glitch/"+folder.name+".git")
        git("add","*.yaml")
        git("-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","fixture")
    docker=root/"docker"
    docker.write_text('''#!/usr/bin/env python3
from pathlib import Path
import json,sys
p=Path.cwd()
args=sys.argv[1:]
if args[0]=="network":print("network")
elif args[0]=="ps":
    if "label=com.docker.compose.service=web" in args:print("b"*12)
    elif "label=com.docker.compose.service=api" in args:print("a"*12)
    else:print("c"*12)
elif args[0]=="inspect":
    name={"a":"api","b":"web"}.get(args[-1][0],p.name.split("-")[-1].lower())
    env=(p/".env").read_text().splitlines() if (p/".env").exists() else []
    files=[str(p/"compose.yaml")]
    if "CRM_NETWORK=bazaltix-crm_default" in env:files.append(str(p/"compose.crm.yaml"))
    print(json.dumps([{"com.docker.compose.project.working_dir":str(p),
      "com.docker.compose.project.config_files":",".join(files),"com.docker.compose.project":p.name.lower(),
      "com.docker.compose.service":name},env,"running" if name=="web" else "healthy"]))
elif "psql" in args:
    for i in (1,2):print(json.dumps(dict(id=str(i)*8+"-0000-0000-0000-000000000001",name="Мастерская "+str(i))))
elif "impact" in args:
    active=int((p.parent/"busy").exists())
    print(json.dumps(dict(active=active,pending=0,total=1,rules=[dict(id=1,name="Заявка на обслуживание",enabled=bool(active))])))
elif "node" in args:print("ok" if "templates" in args[-1] else "1.1.0-beta.13")
elif "python" in args:print("0.7.0")
elif "up" not in args:sys.exit(1)
''')
    docker.chmod(0o700)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=str(sock.getsockname()[1])
    url="http://127.0.0.1:"+port
    env=dict(os.environ,PATH=str(root)+":"+os.environ["PATH"],HOME=str(root),
             HUB_PORT=port,HUB_ORIGIN=url,ADMIN_PASSWORD=secrets.token_hex(18))
    for file in ("bridge.py","main.py"):
        proc=subprocess.Popen([sys.executable,file],cwd=hub,env=env)
        stack.callback(proc.wait)
        stack.callback(proc.terminate)
    driver=stack.enter_context(sync_playwright())
    browser=driver.chromium.launch(executable_path=os.getenv("CHROMIUM") or None)
    stack.callback(browser.close)
    page=browser.new_page(viewport=dict(width=375,height=800))
    page.set_default_timeout(12000)
    page.on("pageerror",lambda e: print(e,flush=True))
    for i in range(60):
        try:
            page.goto(url)
            break
        except Exception:
            time.sleep(.15)
    page.fill("input[name=password]",env["ADMIN_PASSWORD"])
    page.click("#login button")
    page.click("#mode")
    page.get_by_text("Агент подключён",exact=True).wait_for()
    dialog=page.locator("#detail")
    def open_keys():
        page.locator("nav").get_by_text("Интеграции",exact=True).click()
        page.get_by_role("button",name="Ключи интеграций",exact=True).click()
        dialog.get_by_text("CRM 1.1.0-beta.13",exact=True).wait_for()
        assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth")
    def action(label):
        dialog.get_by_role("button",name=label,exact=True).click()
        dialog.get_by_text("Подтвердить",exact=True).click()
        page.locator("#cards .listrow").first.get_by_text("Готово",exact=True).wait_for()
    open_keys()
    dialog.get_by_text("Подключить",exact=True).click()
    dialog.get_by_text("Выберите организацию.",exact=True).wait_for()
    dialog.locator("select").last.select_option(index=2)
    action("Подключить")
    crm=root/"Bazaltix-CRM"/".env"
    assert "CRM_DOCS_ORG=22222222" in crm.read_text()
    old=crm.read_text()
    open_keys()
    action("Заменить ключ")
    assert old!=crm.read_text()
    (root/"busy").touch()
    open_keys()
    assert dialog.get_by_text("Отключить",exact=True).is_disabled()
    if os.getenv("KEY_SCREENSHOT"):
        page.set_viewport_size(dict(width=1250,height=900))
        dialog.screenshot(path=os.environ["KEY_SCREENSHOT"])
    (root/"busy").unlink()
    dialog.get_by_text("Проверить снова",exact=True).click()
    action("Отключить")
    assert "CRM_DOCS_KEY" not in crm.read_text()
    assert "CRM_NETWORK=" in (root/"Bazaltix-Docs"/".env").read_text()
    print("Key manager OK")
