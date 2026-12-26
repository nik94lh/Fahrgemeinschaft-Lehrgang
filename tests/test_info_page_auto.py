from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ops import install_info_page as installer, publish_info_page as publisher
from tests.test_info_page import NEW_POLICY, OLD_POLICY, OTHER, PAGE, PREVIOUS, config


def site(page=PAGE):
    return config(page).replace(
        "bms-ab.de {\n",
        "bms-ab.de {\n\theader {\n"
        f'\t\tContent-Security-Policy "{OLD_POLICY}"\n\t}}\n'
        "\t@info {\n\t\tpath /\n\t\tmethod GET HEAD\n\t}\n",
    ).replace("\troute {\n", '\troute {\n\t\theader @info Content-Type "text/html; charset=utf-8"\n')


class AutomaticPageTests(TestCase):
    def test_scoped_conversion_and_repeat(self):
        for newline in ("\n", "\r\n"):
            for old in (PREVIOUS, PAGE):
                source = site(old).replace("\n", newline)
                result = installer.automatic_config(source, PAGE)
                self.assertEqual(installer.automatic_config(result, PAGE), result)
                self.assertEqual(result.count(OTHER.replace("\n", newline)), 2)
                self.assertIn(NEW_POLICY, result)
                self.assertIn("file_server @info {", result)
                self.assertIn("root /etc/caddy/bms-info", result)
                self.assertIn('header @info Cache-Control "no-cache"', result)
                self.assertNotIn("<h1>", result)
                self.assertNotIn("\n", result.replace(newline, ""))

    def test_refuse_an_unknown_page_or_an_unexpected_route(self):
        source = site()
        enabled = installer.automatic_config(source, PAGE)
        for invalid in (
            config(PAGE), source + source, site("Individuelle Seite"),
            source.replace("path /", "path /*"), source.replace("HEAD", "HEAD POST"),
            source.replace(OLD_POLICY, "default-src *"),
            source.replace("route {\n", "route {\n\t\tfile_server\n"),
            enabled.replace("file_server @info", "file_server"),
            enabled.replace("/etc/caddy/bms-info", "/etc/caddy"),
        ):
            with self.assertRaises(SystemExit):
                installer.automatic_config(invalid, PAGE)

    def test_publish_only_changed_valid_files(self):
        with TemporaryDirectory() as temp, patch.object(publisher, "deployed_page") as served:
            root = Path(temp)
            page = root / "index.html"
            served.return_value = PAGE.encode()
            self.assertTrue(publisher.publish(root))
            self.assertEqual(page.stat().st_mode & 0o777, 0o644)
            inode = page.stat().st_ino
            self.assertFalse(publisher.publish(root))
            self.assertEqual(page.stat().st_ino, inode)
            for invalid in (
                b"", b"\xff", b"failure", b"x" * (publisher.MAX_BYTES + 1),
                PAGE.replace("<main>", "<main><script></script>").encode(),
                PAGE.replace("</body>", '<a href="/">Test</a></body>').encode(),
            ):
                served.return_value = invalid
                with self.assertRaises(SystemExit):
                    publisher.publish(root)
                self.assertEqual(page.read_bytes(), PAGE.encode())
            served.return_value = PAGE.replace("<h1>", "<h1>Neu ").encode()
            self.assertTrue(publisher.publish(root))
            self.assertNotEqual(page.stat().st_ino, inode)
            self.assertEqual(page.read_bytes(), served.return_value)
            self.assertEqual(list(root.iterdir()), [page])

    def test_refuse_symlinks_or_writable_destination(self):
        with TemporaryDirectory() as temp, patch.object(publisher, "deployed_page", return_value=PAGE.encode()):
            root = Path(temp)
            (root / "index.html").symlink_to(root / "private")
            with self.assertRaises(SystemExit):
                publisher.publish(root)
            self.assertFalse((root / "private").exists())
            (root / "index.html").unlink()
            root.chmod(0o777)
            with self.assertRaises(SystemExit):
                publisher.publish(root)

    def test_require_exactly_one_web_container(self):
        for responses in ([b""], [b"123456789abc", b'["other"]'],
                          [b"123456789abc\n123456789abd", b'["bms-web"]', b'["bms-web"]']):
            with patch.object(publisher, "docker", side_effect=responses), self.assertRaises(SystemExit):
                publisher.deployed_page()


class AutomaticInstallationTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "Caddyfile"
        self.config.write_text(site(), encoding="utf-8")
        self.drop_in = self.root / "bms-deploy.service.d"
        self.helper = self.drop_in / "bms-info.py"
        self.hook = self.drop_in / "70-bms-info.conf"
        self.page = self.root / "bms-info" / "index.html"
        self.caddy = self.enterContext(patch.object(installer, "caddy"))
        self.service = self.enterContext(patch.object(installer, "systemctl", side_effect=self.systemctl))
        self.enterContext(patch("subprocess.check_output", side_effect=self.docker))
        self.enterContext(redirect_stdout(StringIO()))

    def systemctl(self, *args):
        if "--all" in args:
            return "LoadState=loaded\nType=oneshot\nUser=\n"
        if "--property=ExecStartPost" in args:
            return str(self.helper)
        self.assertEqual(args, ("daemon-reload",))

    def docker(self, args, **kwargs):
        self.assertEqual(args[0], "docker")
        if args[1] == "ps":
            return b"123456789abc\n"
        if args[1] == "inspect":
            return b'["bms-web"]'
        if args[2] == "proxy-caddy-1":
            return self.page.read_bytes()
        self.assertEqual(args[1:5], ["exec", "--user", "bms", "123456789abc"])
        self.assertEqual(args[-1], "/opt/bms-info-page.html")
        return PAGE.encode()

    def install(self):
        installer.enable_automatic(PAGE, self.config, self.root, self.drop_in)

    def test_repeat_setup_uses_fixed_helper_and_preserves_backup(self):
        self.install()
        self.install()
        self.assertEqual(self.helper.read_bytes(), Path(publisher.__file__).read_bytes())
        self.assertEqual(self.hook.read_text(), f"[Service]\nExecStartPost=-/usr/bin/python3 -I {self.helper}\n")
        self.assertEqual(self.config.read_text(), installer.automatic_config(site(), PAGE))
        self.assertEqual([p.read_text() for p in self.root.glob("*.bak")], [site()])
        self.assertEqual([call.args[0] for call in self.caddy.call_args_list], ["validate", "reload"])

    def test_failed_reload_removes_new_hook_but_keeps_page_and_allows_retry(self):
        self.caddy.side_effect = [None, subprocess.CalledProcessError(1, "reload"), None]
        with self.assertRaises(SystemExit):
            self.install()
        self.assertEqual(self.config.read_text(), site())
        self.assertFalse(self.helper.exists())
        self.assertFalse(self.hook.exists())
        self.assertEqual(self.page.read_bytes(), PAGE.encode())
        self.caddy.side_effect = None
        self.install()
        self.assertTrue(self.hook.exists())

    def test_unknown_service_or_foreign_helper_left_alone(self):
        self.service.side_effect = None
        self.service.return_value = "LoadState=loaded\nType=simple\nUser=root\n"
        with self.assertRaises(SystemExit):
            self.install()
        self.assertFalse(self.drop_in.exists())
        self.service.side_effect = self.systemctl
        self.drop_in.mkdir()
        self.helper.write_text("custom")
        with self.assertRaises(SystemExit):
            self.install()
        self.assertEqual(self.helper.read_text(), "custom")
        self.assertFalse(self.hook.exists())
        self.assertEqual(self.config.read_text(), site())
        self.caddy.assert_not_called()
