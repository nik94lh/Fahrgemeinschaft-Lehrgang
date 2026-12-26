"""Root-owned helper for bms-deploy.service. Never imports code from the checkout."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile


DIRECTORY = Path("/srv/fpp/proxy/conf/bms-info")
MAX_BYTES = 256 * 1024


def docker(*args):
    return subprocess.check_output(
        ["docker", *args], timeout=15, stderr=subprocess.DEVNULL,
        env={**os.environ, "PATH": "/usr/bin:/usr/local/bin:/bin"},
    )


def deployed_page():
    # The server may host other Compose projects with a service called "web".
    candidates = docker(
        "ps", "-q", "--filter", "network=fpp-web", "--filter", "label=com.docker.compose.service=web",
    ).decode("ascii").split()
    aliases = '{{with index .NetworkSettings.Networks "fpp-web"}}{{json .Aliases}}{{else}}[]{{end}}'
    servers = [
        cid for cid in candidates if re.fullmatch("[0-9a-f]{12,64}", cid)
        and "bms-web" in (json.loads(docker("inspect", "--format", aliases, cid)) or [])
    ]
    if len(servers) != 1:
        raise SystemExit("BMS-Webdienst nicht eindeutig gefunden. Bisherige Startseite bleibt aktiv.")
    return docker(
        "exec", "--user", "bms", servers[0], "/usr/bin/head", "-c", str(MAX_BYTES + 1),
        "/opt/bms-info-page.html",
    )


def validate_page(content):
    if not 0 < len(content) <= MAX_BYTES:
        raise SystemExit("Ungültige Größe der Startseite.")
    try:
        page = content.decode("utf-8").strip().lower()
    except UnicodeDecodeError:
        raise SystemExit("Startseite ist kein UTF-8.") from None
    if (not page.startswith("<!doctype html>") or not page.endswith("</html>")
            or "<main>" not in page or "</main>" not in page or "<h1>" not in page
            or re.search(r"<(?:script|iframe|form|object|embed|a|base)\b|http-equiv\s*=", page)):
        raise SystemExit("Unerwartete Startseite. Bisherige Datei bleibt aktiv.")


def publish(directory=DIRECTORY):
    if directory.is_symlink() or not directory.is_dir():
        raise SystemExit("Verzeichnis der Startseite fehlt oder ist ein Link.")
    info = directory.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise SystemExit("Unsichere Verzeichnisrechte der Startseite.")
    # Serialize both manual setup and the normal service hook. Read the
    # running release only after taking the lock to avoid stale publications.
    lock = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        content = deployed_page()
        validate_page(content)
        page = directory / "index.html"
        if page.is_symlink() or (page.exists() and not page.is_file()):
            raise SystemExit("Zieldatei der Startseite ist keine reguläre Datei.")
        if page.exists() and page.read_bytes() == content:
            return False
        with NamedTemporaryFile(dir=directory, delete=False) as file:
            temp = Path(file.name)
            try:
                file.write(content)
                file.flush()
                os.fchmod(file.fileno(), 0o644)
                os.fsync(file.fileno())
                temp.replace(page)
            finally:
                temp.unlink(missing_ok=True)
        return True
    finally:
        os.close(lock)


if __name__ == "__main__":
    try:
        if publish():
            print("BMS-Startseite aktualisiert.")
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("BMS-Startseite nicht aktualisiert. Bisherige Datei bleibt aktiv.") from None
