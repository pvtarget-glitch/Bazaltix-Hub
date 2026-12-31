"""Install the optional Bazaltix Hub agent as a Linux user service."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
UNIT = "bazaltix-hub-agent.service"
MARKER = "# Managed by Bazaltix Hub"


def quote(value):
    text = str(value)
    if any(ord(c) < 32 for c in text):
        raise ValueError("Недопустимый путь к Hub")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def render():
    # systemd expands $ in ExecStart even inside double quotes.
    script = quote(ROOT / "bridge.py").replace("$", "$$")
    return f"""{MARKER}
[Unit]
Description=Bazaltix Hub local agent
StartLimitIntervalSec=120
StartLimitBurst=4

[Service]
Type=exec
ExecStart={quote(Path(sys.executable).resolve())} -u {script}
Environment=BZ_HUB_SERVICE=1
UMask=0077
Restart=on-failure
RestartSec=10
KillMode=mixed
TimeoutStopSec=30min

[Install]
WantedBy=default.target
"""


def control(*args):
    subprocess.run(["systemctl", "--user", *args], check=True)


def manage(command):
    if command == "print":
        print(render(), end="")
        return
    if command not in ("install", "uninstall"):
        control(command, UNIT)
        return
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = config / "systemd" / "user" / UNIT
    if path.is_symlink() or (path.exists() and not path.read_text().startswith(MARKER + "\n")):
        sys.exit(f"Проверьте существующий файл {path}. Hub не будет его менять.")
    if command == "uninstall":
        if path.exists():
            control("disable", "--now", UNIT)
            path.unlink()
            control("daemon-reload")
        print("Служба удалена. Копии, расписание и история сохранены.")
        return
    if sys.version_info < (3, 10):
        sys.exit("Нужен Python 3.10 или новее")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(render())
    os.replace(tmp.name, path)
    control("daemon-reload")
    control("enable", UNIT)
    control("restart", UNIT)
    print("Служба установлена для текущего пользователя. Проверка — python3 service.py status")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["install", "start", "restart", "status", "stop", "uninstall", "print"])
    try:
        manage(parser.parse_args().command)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
