from ast import literal_eval
from base64 import b64encode
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from ops import install_info_page as installer


SCRIPT = Path(installer.__file__)
PAGE = SCRIPT.with_name("info_page.html").read_text(encoding="utf-8")
PREVIOUS = """<html><head><title>BMS</title><style>body { margin: 0; }</style></head>
<body><main>
<h1>Lehrgänge und Fahrgemeinschaften</h1>
<p>Das Buchungsmanagement unterstützt die Organisation von Lehrgangsbuchungen und die Vermittlung von Fahrgemeinschaften.</p>
<p>Wenn für deinen Lehrgang eine Teilnahmeabfrage vorgesehen ist, erhältst du deinen persönlichen Link mit der Einladung.</p>
</main></body></html>"""
PREVIOUS_TEXT_ONLY = """<h1>Gemeinsam zum Lehrgang</h1>
<p>BMS hilft dir, eine Fahrgemeinschaft zur Feuerwehrschule zu finden. Wenn du eine Einladung per E-Mail erhältst, kannst du über deinen persönlichen Link zu- oder absagen.</p>
<p>Sobald du und mindestens eine weitere Person zugesagt habt, seht ihr im Portal eure freigegebenen Kontaktdaten. Treffpunkt und Abfahrtszeit vereinbart ihr direkt miteinander.</p>
"""
OTHER = "example.invalid {\n\trespond @info <<HTML\nUnverändert\nHTML\n}\n"
OLD_POLICY = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
NEW_POLICY = OLD_POLICY.replace("base-uri", "img-src data:; base-uri")


def config(html, indent="\t\t"):
    content = "".join(indent + line + "\n" for line in html.splitlines())
    return OTHER + "bms-ab.de {\n\troute {\n\t\trespond @info <<HTML\n" + content + indent + "HTML\n\t}\n}\n" + OTHER


class InfoPageTests(TestCase):
    def test_only_info_page_changes_with_both_known_texts(self):
        for old in (PREVIOUS, PREVIOUS_TEXT_ONLY):
            for indent in ("", "    ", "\t\t"):
                expected = config(PAGE, indent).replace("\n", "\r\n")
                current = config(old, indent).replace("\n", "\r\n")
                self.assertEqual(installer.updated_config(current, PAGE), expected)
                self.assertEqual(installer.updated_config(expected, PAGE), expected)

    def test_only_exact_previous_page_with_logo_is_upgraded(self):
        previous = '<svg>\n    <circle r="4"/>\n</svg>\n<strong>BMS</strong>\n' + PREVIOUS_TEXT_ONLY
        digest = sha256(previous.encode("utf-8")).hexdigest()
        with patch.object(installer, "PREVIOUS_PAGE_HASHES", {digest}):
            for indent in ("", "    ", "\t\t"):
                for newline in ("\n", "\r\n"):
                    original = config(previous, indent).replace("\n", newline)
                    expected = config(PAGE, indent).replace("\n", newline)
                    self.assertEqual(installer.updated_config(original, PAGE), expected)
                    self.assertEqual(installer.updated_config(expected, PAGE), expected)
                    for changed in (original.replace('r="4"', 'r="5"'),
                                    original.replace("BMS", "Datenschutz"),
                                    original.replace("<circle", " <circle")):
                        with self.assertRaises(SystemExit):
                            installer.updated_config(changed, PAGE)

    def test_static_logo_links_to_its_own_home_only(self):
        self.assertEqual(PAGE.count("<a "), 1)
        self.assertIn('<a class="brand" href="/" aria-label="BMS – Zur Startseite"', PAGE)
        self.assertNotIn("portal.bms-ab.de", PAGE)

    def test_public_page_embeds_the_same_favicon_as_portal_and_participants(self):
        project = SCRIPT.parent.parent
        icon = (project / "bookings/templates/ride_portal/favicon.html").read_text(encoding="utf-8").strip()
        data = b64encode((project / "config/favicon.png").read_bytes()).decode("ascii")
        self.assertIn(f'href="data:image/png;base64,{data}"', icon)
        self.assertEqual(PAGE.count('rel="icon"'), 1)
        self.assertIn(icon, PAGE.split("</head>")[0])

    def test_only_the_known_info_policy_is_extended(self):
        def site(html, policy):
            headers = f'\theader {{\n\t\tContent-Security-Policy "{policy}"\n\t}}\n'
            return config(html).replace("bms-ab.de {\n", "bms-ab.de {\n" + headers)

        other = f'portal.example {{\n\theader Content-Security-Policy "{OLD_POLICY}"\n}}\n'
        for nl in ("\n", "\r\n"):
            expected = (other + site(PAGE, NEW_POLICY) + other).replace("\n", nl)
            for html in (PREVIOUS, PAGE):
                for policy in (OLD_POLICY, NEW_POLICY):
                    source = (other + site(html, policy) + other).replace("\n", nl)
                    self.assertEqual(installer.updated_config(source, PAGE), expected)
        for custom in (
            site(PREVIOUS, OLD_POLICY + "; img-src 'self'"),
            site(PAGE, "default-src 'none'"),
            site(PREVIOUS, OLD_POLICY).replace("header {", "header @other {"),
            site(PREVIOUS, OLD_POLICY).replace("route {", 'route {\n\t\theader content-security-policy "custom"'),
        ):
            with self.assertRaisesRegex(SystemExit, "Content-Security-Policy"):
                installer.updated_config(custom, PAGE)

    def test_refuses_missing_ambiguous_or_custom_pages(self):
        original = config(PREVIOUS)
        for text in (
            OTHER, original * 2, original.replace("@info", "@other"),
            original.replace("route {", "route {\n\t\trespond @info <<HTML\nExtra\nHTML"),
            original.replace("Lehrgänge", "Anderer Text"),
            original.replace("</body>", '<a href="/info"></a></body>'),
            original.replace("</body>", "<footer>Impressum</footer></body>"),
            original.replace("respond @info <<HTML", "respond @other <<HTML", 2),
        ):
            with self.subTest(text=text), self.assertRaises(SystemExit):
                installer.updated_config(text, PAGE)
        with self.assertRaises(SystemExit):
            installer.updated_config(original, PAGE + "\nHTML\nrespond 200")

    def test_standalone_command_is_valid_and_contains_the_source_page(self):
        command = subprocess.check_output([sys.executable, SCRIPT, "--print-command"], text=True)
        start, *program, end = command.splitlines()
        self.assertEqual((start, end), ("sudo python3 -I - <<'BMS_INFO'", "BMS_INFO"))
        self.assertNotIn(end, program)
        self.assertEqual("".join(map(literal_eval, program[program.index("install(") + 1:-1])), PAGE)
        compile("\n".join(program), "<SSH>", "exec")

    def test_install_backup_noop_and_rollback(self):
        for failure in ("", "validate", "reload", "concurrent"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "Caddyfile"
                path.write_text(config(PREVIOUS))
                path.chmod(0o640)
                actions = []

                def caddy(action, candidate):
                    actions.append(action)
                    self.assertEqual(candidate.read_text(), config(PAGE if len(actions) < 3 else PREVIOUS))
                    if action == "validate":
                        self.assertEqual(path.read_text(), config(PREVIOUS))
                        if failure == "concurrent":
                            path.write_text("changed")
                    if failure == action and len(actions) < 3:
                        raise subprocess.CalledProcessError(1, action)

                with patch.object(installer, "caddy", caddy), redirect_stdout(StringIO()):
                    if failure:
                        with self.assertRaises(SystemExit):
                            installer.install(PAGE, path, path.parent)
                    else:
                        installer.install(PAGE, path, path.parent)
                        installer.install(PAGE, path, path.parent)
                self.assertEqual(path.read_text(), "changed" if failure == "concurrent" else config(PREVIOUS if failure else PAGE))
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)
                self.assertFalse(list(path.parent.glob(".Caddyfile-*")))
                backups = list(path.parent.glob("*.bak"))
                if failure in ("validate", "concurrent"):
                    self.assertEqual(actions, ["validate"])
                    self.assertFalse(backups)
                else:
                    self.assertEqual(actions, ["validate", "reload"] + (["reload"] if failure else []))
                    self.assertEqual(len(backups), 1)
                    self.assertEqual(backups[0].read_text(), config(PREVIOUS))
                    self.assertEqual(backups[0].stat().st_mode & 0o777, 0o600)
