"""Installiert nur die statische Startseite im bestehenden Caddyfile.

Lokal mit python3 ops/install_info_page.py --print-command den vollständigen
Befehl für die SSH-Sitzung ausgeben. Auf dem Server mit vorhandenem Checkout
alternativ sudo python3 -I ops/install_info_page.py ausführen. Voraussetzung
ist das als /etc/caddy eingehängte Konfigurationsverzeichnis in proxy-caddy-1.
"""
import argparse
from contextlib import contextmanager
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
OLD_COPY = (
    "Lehrgänge und Fahrgemeinschaften Das Buchungsmanagement unterstützt die Organisation von "
    "Lehrgangsbuchungen und die Vermittlung von Fahrgemeinschaften. Wenn für deinen Lehrgang eine "
    "Teilnahmeabfrage vorgesehen ist, erhältst du deinen persönlichen Link mit der Einladung."
)


def updated_config(config, page):
    match = INFO.search(config)
    if (len(re.findall(HOST, config, re.MULTILINE)) != 1 or not match
            or re.search(r"(?m)^[ \t]*respond[ \t]+@info\b|<<", match["before"] + match["after"])):
        raise SystemExit("Infoseite nicht eindeutig gefunden. Nichts geändert.")
    current = re.findall(r"<(?:h1|p)>([^<]+)</(?:h1|p)>", page)
    if len(current) != 3 or re.search(r"(?m)^[ \t]*HTML\b", page):
        raise SystemExit("Ungültige HTML-Vorlage. Nichts geändert.")

    replacement = "".join(match["indent"] + line + match["nl"] for line in page.splitlines())
    if match["page"] == replacement:
        return config

    # Nur die beiden bekannten Fassungen ohne zusätzliche Inhalte, Links oder Rechtstexte ersetzen.
    old = re.sub(r"(?is)<(style|title)\b[^>]*>.*?</\1>", "", match["page"])
    old = re.sub(r"(?i)<!doctype html>|</?(?:html|head|meta|body|main|div|h1|p)\b[^>]*>", " ", old)
    if (" ".join(unescape(old).split()) not in (OLD_COPY, " ".join(current))
            or re.search(r"(?i)impressum|datenschutz", match["page"])):
        raise SystemExit("Unbekannte Inhalte auf der Infoseite. Nichts geändert.")
    return config[:match.start("page")] + replacement + config[match.end("page"):]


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
