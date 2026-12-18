"""Install or launch the local, on-demand systemd user service."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
SERVICE = "paperless-linker.service"
ENTRY = "paperless-linker.desktop"
MARK = "# Managed by Paperless Linker"
HOME = Path.home()


def systemctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True)


def targets():
    config = Path(os.getenv("XDG_CONFIG_HOME") or HOME / ".config")
    data = Path(os.getenv("XDG_DATA_HOME") or HOME / ".local/share")
    yield config / "systemd/user" / SERVICE
    yield data / "applications" / ENTRY
    if shutil.which("xdg-user-dir"):
        desktop = Path(
            subprocess.check_output(["xdg-user-dir", "DESKTOP"], text=True).strip()
        )
    else:
        desktop = HOME / "Desktop"
    if desktop.is_absolute() and desktop != HOME and desktop.is_dir():
        yield desktop / ENTRY


def files():
    if any(c in str(ROOT) for c in '\n\r"\\%$`'):
        raise ValueError("Choose a simpler installation path.")
    python = ROOT / ".venv/bin/python"
    if not python.exists():
        raise ValueError("Create .venv in the project folder first.")
    unit = f'''{MARK}
[Unit]
Description=Paperless Linker local server
[Service]
Type=simple
Environment=HOST=127.0.0.1
UnsetEnvironment=MODE VERIFIED_VERSION TEST_IDS PAPERLESS_API_TOKEN PAPERLESS_URL PORT
ExecStart="{python}" "{ROOT}/main.py"
UMask=0077
NoNewPrivileges=yes
'''
    entry = f'''{MARK}
[Desktop Entry]
Type=Application
Name=Paperless Linker
Comment=Match and link documents in Paperless-ngx
Exec="{python}" "{ROOT}/desktop.py"
Icon={ROOT}/static/linker.svg
Terminal=false
Categories=Office;
Actions=Stop;

[Desktop Action Stop]
Name=Stop Paperless Linker
Exec=systemctl --user stop {SERVICE}
'''
    return unit, entry


def install(remove=False):
    paths = list(targets())
    for path in paths:
        if path.is_symlink() or (
            path.exists() and not path.read_text().startswith(MARK)
        ):
            raise ValueError(f"Refusing to replace unmanaged file {path}")
    if remove and paths[0].exists():
        systemctl("stop", SERVICE)
    unit, entry = files()
    for i, path in enumerate(paths):
        if remove:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(entry if i else unit)
            path.chmod(0o755 if i == 2 else 0o644)
        print(path)
    systemctl("daemon-reload")


def launch(open_browser=True):
    settings = dotenv_values(ROOT / ".env")
    if settings.get("HOST", "127.0.0.1") != "127.0.0.1":
        raise ValueError("The desktop launcher requires HOST=127.0.0.1.")
    port = int(settings.get("PORT", "8000"))
    url = f"http://127.0.0.1:{port}/"
    systemctl("start", SERVICE)
    with httpx.Client(timeout=2, trust_env=False) as client:
        for _ in range(120):
            try:
                response = client.get(url)
                if (
                    response.status_code == 200
                    and "<title>Paperless Linker</title>" in response.text
                ):
                    if open_browser:
                        subprocess.run(["xdg-open", url], check=True)
                    return
                raise ValueError(f"Another application is using port {port}.")
            except httpx.RequestError:
                if subprocess.run(
                    ["systemctl", "--user", "is-active", "--quiet", SERVICE]
                ).returncode:
                    break
                time.sleep(0.5)
    raise RuntimeError(
        "Server unavailable. Check systemctl --user status paperless-linker."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    for arg in ("install", "uninstall", "no-browser"):
        group.add_argument("--" + arg, action="store_true")
    args = parser.parse_args()
    try:
        if args.install or args.uninstall:
            install(args.uninstall)
        else:
            launch(not args.no_browser)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        if not any(vars(args).values()) and shutil.which("zenity"):
            subprocess.run(["zenity", "--error", "--no-markup", "--text", str(exc)])
        sys.exit(1)
