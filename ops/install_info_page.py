"""Installiert nur die statische Startseite im bestehenden Caddyfile.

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
import subprocess
from tempfile import NamedTemporaryFile


CONFIG = Path("/srv/fpp/proxy/conf/Caddyfile")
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


def install(page, path=CONFIG, backups=Path("/root")):
    import fcntl

    with path.open("rb") as source:
        fcntl.flock(source, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original = source.read()
        changed = updated_config(original.decode("utf-8"), page).encode("utf-8")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print-command", action="store_true", help="Nur den SSH-Befehl ausgeben.")
    source = Path(__file__)
    html = source.with_name("info_page.html").read_text(encoding="utf-8")
    if parser.parse_args().print_command:
        program = source.read_text(encoding="utf-8").split('\nif __name__ == "__main__":')[0]
        print("sudo python3 -I - <<'BMS_INFO'")
        print(program)
        print("install(")
        for line in html.splitlines(keepends=True):
            print("    " + repr(line))
        print(")\nBMS_INFO")
    else:
        install(html)
