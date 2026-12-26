"""Installiert die statische BMS-Startseite im bestehenden Caddyfile.

Mit --automatic einmalig die Aktualisierung durch bms-deploy.service einrichten.
Lokal mit python3 ops/install_info_page.py --print-command den vollständigen
Befehl für die SSH-Sitzung ausgeben. Auf dem Server mit vorhandenem Checkout
alternativ sudo python3 -I ops/install_info_page.py ausführen. Voraussetzung
ist das als /etc/caddy eingehängte Konfigurationsverzeichnis in proxy-caddy-1.
"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from html import unescape
import os
from pathlib import Path
import re
import runpy
import subprocess
from tempfile import NamedTemporaryFile


CONFIG = Path("/srv/fpp/proxy/conf/Caddyfile")
DROP_IN = Path("/etc/systemd/system/bms-deploy.service.d")
SERVICE = "bms-deploy.service"
STATIC_HANDLER = """# BMS-Startseite (automatisch)
header @info Cache-Control "no-cache"
file_server @info {
    root /etc/caddy/bms-info
    index index.html
}"""
HOST = r"^bms-ab\.de[ \t]*\{[ \t]*\r?\n"
INFO = re.compile(
    HOST + r"(?P<before>(?:(?!^\}).)*?)^[ \t]*respond[ \t]+@info[ \t]+<<HTML[ \t]*(?P<nl>\r?\n)"
    r"(?P<page>.*?)^(?P<indent>[ \t]*)HTML[ \t]*\r?$(?P<after>.*?)^\}[ \t]*\r?$",
    re.MULTILINE | re.DOTALL,
)
DEFAULT_CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
ICON_CSP = DEFAULT_CSP.replace("base-uri", "img-src data:; base-uri")
CSP_HEADER = re.compile(
    r'(?m)^[ \t]*header[ \t]+\{[ \t]*\r?\n'
    r'[ \t]*Content-Security-Policy[ \t]+"(?P<value>[^"\r\n]+)"[ \t]*\r?$'
)
OLD_COPY = (
    "Lehrgänge und Fahrgemeinschaften Das Buchungsmanagement unterstützt die Organisation von "
    "Lehrgangsbuchungen und die Vermittlung von Fahrgemeinschaften. Wenn für deinen Lehrgang eine "
    "Teilnahmeabfrage vorgesehen ist, erhältst du deinen persönlichen Link mit der Einladung."
)
PREVIOUS_COPY = (
    "Gemeinsam zum Lehrgang BMS hilft dir, eine Fahrgemeinschaft zur Feuerwehrschule zu finden. "
    "Wenn du eine Einladung per E-Mail erhältst, kannst du über deinen persönlichen Link zu- oder absagen. "
    "Sobald du und mindestens eine weitere Person zugesagt habt, seht ihr im Portal eure freigegebenen "
    "Kontaktdaten. Treffpunkt und Abfahrtszeit vereinbart ihr direkt miteinander."
)
# SHA-256 der ausgelieferten Vorlagen einschließlich SVG und abschließendem LF.
PREVIOUS_PAGE_HASHES = {
    "c58feb976c64426fb25dfee9565033011bc5542b9ee1c64feaba613d14b65884",  # BMS 0.46.2
    "cab74c32df3ca64756e9b3c7c9ab0ea4bb1b3f84834a33b810d9d6f1a1862bfb",  # BMS 0.46.1
    "3a11da4f683444ec06dc7ecf54d57c185ee13e5f1888af4e437297dbfce4f838",  # BMS 0.44.1
    "e5788b25adbf6dbfbf28ac799936909ec97e3eedbab71ea86273fcfb3f0f701d",  # Logo ohne Link
    "a7fac6b1f36ea86b11dcb54ae0bf70f9e001eb9bbe5426aa3458ab5a6fed2f8a",  # BMS 0.39.0
    "d69f096c139e4b99d7a66388c75edb865a930a72ffa3fcc828c14a0fc9baeb0e",  # Drei Orte
}


def known_page(block, indent):
    # Nur die vom Installer ergänzte Caddy-Einrückung und die Zeilenenden normalisieren.
    lines = block.replace("\r\n", "\n").splitlines(keepends=True)
    if all(line.startswith(indent) for line in lines):
        source = "".join(line[len(indent):] for line in lines)
        if sha256(source.encode("utf-8")).hexdigest() in PREVIOUS_PAGE_HASHES:
            return True

    # Die beiden früheren Textfassungen ohne Logo, Links oder zusätzliche Inhalte.
    old = re.sub(r"(?is)<(style|title)\b[^>]*>.*?</\1>", "", block)
    old = re.sub(r"(?i)<!doctype html>|</?(?:html|head|meta|body|main|div|h1|p)\b[^>]*>", " ", old)
    return (" ".join(unescape(old).split()) in (OLD_COPY, PREVIOUS_COPY)
            and not re.search(r"(?i)impressum|datenschutz", block))


def updated_headers(before, after):
    # Alte Installationen ohne CSP beibehalten. Nur die bekannte Standardregel erweitern.
    policies = re.findall(r"(?i)\bContent-Security-Policy\b", before + after)
    if not policies:
        return before
    header = CSP_HEADER.search(before)
    if len(policies) != 1 or not header or header["value"] not in (DEFAULT_CSP, ICON_CSP):
        raise SystemExit("Eigene oder mehrdeutige Content-Security-Policy. Nichts geändert.")
    return before[:header.start("value")] + ICON_CSP + before[header.end("value"):]


def updated_config(config, page):
    match = INFO.search(config)
    if (len(re.findall(HOST, config, re.MULTILINE)) != 1 or not match
            or re.search(r"(?m)^[ \t]*respond[ \t]+@info\b|<<", match["before"] + match["after"])):
        raise SystemExit("Infoseite nicht eindeutig gefunden. Nichts geändert.")
    sections = re.findall(r"<(h1|p)\b[^>]*>.+?</\1>", page, re.DOTALL)
    if sections != ["h1", "p", "p"] or re.search(r"(?m)^[ \t]*HTML\b", page):
        raise SystemExit("Ungültige HTML-Vorlage. Nichts geändert.")

    replacement = "".join(match["indent"] + line + match["nl"] for line in page.splitlines())
    if match["page"] != replacement and not known_page(match["page"], match["indent"]):
        raise SystemExit("Unbekannte Inhalte auf der Infoseite. Nichts geändert.")
    headers = updated_headers(match["before"], match["after"])
    return (config[:match.start("before")] + headers + config[match.end("before"):match.start("page")]
            + replacement + config[match.end("page"):])


def automatic_config(config, page):
    """Keep the original host, matcher, policy, other routes and all other sites."""
    host = re.search(HOST + r"(?P<body>.*?)^\}[ \t]*\r?$", config, re.MULTILINE | re.DOTALL)
    if not host or len(re.findall(HOST, config, re.MULTILINE)) != 1:
        raise SystemExit("Infoseite nicht eindeutig gefunden. Nichts geändert.")
    body = host["body"]
    matcher = re.findall(r"(?m)^[ \t]*@info[ \t]*\{([^{}]*)\}", body)
    if (len(matcher) != 1 or sorted(" ".join(line.split()) for line in matcher[0].splitlines() if line.strip())
            != ["method GET HEAD", "path /"] or not CSP_HEADER.search(body)):
        raise SystemExit("Unerwartete Freigabe der Infoseite. Nichts geändert.")
    headers = updated_headers(body, "")
    if STATIC_HANDLER.splitlines()[0] in body:
        if (body.count("file_server") != 1 or
                "\n".join(line.strip() for line in STATIC_HANDLER.splitlines()) not in
                "\n".join(line.strip() for line in body.splitlines())):
            raise SystemExit("Abweichende automatische Konfiguration. Nichts geändert.")
        return config[:host.start("body")] + headers + config[host.end("body"):]
    if re.search(r"(?m)^[ \t]*file_server\b", body):
        raise SystemExit("Bestehende Dateiauslieferung auf der Infoseite. Nichts geändert.")
    normalized = updated_config(config, page)
    match = INFO.search(normalized)
    start = match.end("before")
    indent = re.match(r"[ \t]*", normalized[start:])[0]
    fragment = (match["nl"] + indent).join(STATIC_HANDLER.splitlines())
    end = match.start("after")
    if normalized[end - 1] == "\r":
        end -= 1
    return normalized[:start] + indent + fragment + normalized[end:]


def caddy(action, path):
    subprocess.run(
        ["docker", "exec", "proxy-caddy-1", "caddy", action,
         "--config", "/etc/caddy/" + path.name, "--adapter", "caddyfile"],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


@contextmanager
def staged(path, data, info):
    with NamedTemporaryFile(dir=path.parent, prefix=".Caddyfile-", delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fchown(file.fileno(), info.st_uid, info.st_gid)
            os.fchmod(file.fileno(), info.st_mode & 0o777)
            os.fsync(file.fileno())
            yield temp
        finally:
            temp.unlink(missing_ok=True)


def replace(path, temp, expected, data):
    if path.is_symlink() or path.read_bytes() != expected or temp.read_bytes() != data:
        raise SystemExit("Datei wurde zwischenzeitlich geändert. Kein Überschreiben.")
    temp.replace(path)


def install(page, path=CONFIG, backups=Path("/root"), *, automatic=False):
    import fcntl

    with path.open("rb") as source:
        fcntl.flock(source, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original = source.read()
        transform = automatic_config if automatic else updated_config
        changed = transform(original.decode("utf-8"), page).encode("utf-8")
        if changed == original:
            print("Die Infoseite ist bereits aktuell.")
            return

        info = os.fstat(source.fileno())
        with staged(path, changed, info) as candidate:
            try:
                caddy("validate", candidate)
            except (OSError, subprocess.CalledProcessError):
                raise SystemExit("Caddy-Prüfung fehlgeschlagen. Nichts geändert.") from None
            if path.read_bytes() != original:
                raise SystemExit("Caddyfile wurde geändert. Kein Überschreiben.")
            with NamedTemporaryFile(dir=backups, prefix="Caddyfile-", suffix=".bak", delete=False) as backup:
                backup.write(original)
                backup.flush()
                os.fsync(backup.fileno())
            print("Sicherung unter", backup.name, flush=True)
            replace(path, candidate, original, changed)
        try:
            caddy("reload", path)
        except (OSError, subprocess.CalledProcessError, KeyboardInterrupt):
            with staged(path, original, info) as previous:
                replace(path, previous, changed, original)
            try:
                caddy("reload", path)
            except (OSError, subprocess.CalledProcessError):
                raise SystemExit("Vorige Datei wiederhergestellt. Caddy konnte sie nicht neu laden.") from None
            raise SystemExit("Neuladen fehlgeschlagen. Die vorige Konfiguration ist wieder aktiv.") from None
        print("Infoseite aktualisiert.")


def systemctl(*args):
    return subprocess.check_output(["systemctl", *args], text=True, timeout=30)


def enable_automatic(page, path=CONFIG, backups=Path("/root"), drop_in=DROP_IN):
    # Install a fixed helper once. The service never executes scripts from a
    # moving checkout or grants the web container access to the proxy.
    config = path.read_text(encoding="utf-8")
    automatic_config(config, page)
    properties = systemctl("show", SERVICE, "--all", "--property=LoadState,Type,User")
    state = dict(line.split("=", 1) for line in properties.splitlines() if "=" in line)
    if state.get("LoadState") != "loaded" or state.get("Type") != "oneshot" or state.get("User") not in ("", "root", "0"):
        raise SystemExit("Einrichtung benötigt den vorhandenen BMS-Deploy-Dienst als root/oneshot.")
    source = Path(__file__).with_name("publish_info_page.py")
    helper = drop_in / "bms-info.py"
    hook = drop_in / "70-bms-info.conf"
    unit = f"[Service]\nExecStartPost=-/usr/bin/python3 -I {helper}\n"
    files = {helper: source.read_bytes(), hook: unit.encode()}
    drop_in.mkdir(mode=0o755, exist_ok=True)
    if drop_in.is_symlink() or drop_in.stat().st_uid != os.geteuid() or drop_in.stat().st_mode & 0o022:
        raise SystemExit("Unsichere Dienstkonfiguration. Nichts geändert.")
    for target, content in files.items():
        if target.is_symlink() or (target.exists() and (
            target.stat().st_uid != os.geteuid() or target.stat().st_mode & 0o022 or target.read_bytes() != content
        )):
            raise SystemExit("Abweichender BMS-Installationsschritt. Nichts überschrieben.")
    directory = path.parent / "bms-info"
    if not directory.exists():
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
    if directory.is_symlink() or not directory.is_dir():
        raise SystemExit("Ungültiges Verzeichnis der Startseite.")
    if not helper.exists() and any(directory.iterdir()):
        # A previous setup may have stopped after preparing the first page.
        index = directory / "index.html"
        if (list(directory.iterdir()) != [index] or index.is_symlink() or not index.is_file()
                or index.stat().st_uid != os.geteuid() or index.stat().st_mode & 0o022
                or index.read_bytes() != page.encode("utf-8")):
            raise SystemExit("Das Verzeichnis der Startseite ist bereits belegt.")
    created = []
    try:
        for target, content in files.items():
            if not target.exists():
                with target.open("xb") as file:
                    created.append(target)
                    file.write(content)
                    os.fchmod(file.fileno(), 0o644)
        runpy.run_path(str(helper))["publish"](directory)
        visible = subprocess.check_output(
            ["docker", "exec", "proxy-caddy-1", "cat", "/etc/caddy/bms-info/index.html"], timeout=15,
        )
        if visible != (directory / "index.html").read_bytes():
            raise SystemExit("Startseite im Caddy-Container nicht verfügbar.")
        systemctl("daemon-reload")
        if str(helper) not in systemctl("show", SERVICE, "--property=ExecStartPost", "--value"):
            raise SystemExit("BMS-Installationsschritt wurde nicht geladen.")
        install(page, path, backups, automatic=True)
    except BaseException:
        for target in reversed(created):
            target.unlink(missing_ok=True)
        # Leave the validated page intact even if Caddy's rollback also failed.
        if hook in created:
            systemctl("daemon-reload")
        raise
    print("Automatische Aktualisierung der BMS-Startseite aktiviert.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--print-command", action="store_true", help="Nur den SSH-Befehl ausgeben.")
    options.add_argument("--automatic", action="store_true", help="Startseite einmalig an bms-deploy.service anbinden.")
    source = Path(__file__)
    html = source.with_name("info_page.html").read_text(encoding="utf-8")
    args = parser.parse_args()
    if args.automatic:
        try:
            enable_automatic(html)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise SystemExit(
                "Einrichtung fehlgeschlagen. Prüfe den BMS-Deploy-Dienst, das laufende Web-Image "
                "ab 0.47.0 und das Caddy-Verzeichnis."
            ) from None
    elif args.print_command:
        program = source.read_text(encoding="utf-8").split('\nif __name__ == "__main__":')[0]
        print("sudo python3 -I - <<'BMS_INFO'")
        print(program)
        print("install(")
        for line in html.splitlines(keepends=True):
            print("    " + repr(line))
        print(")\nBMS_INFO")
    else:
        install(html)
