"""tools/preview-serve, on a fabricated tree served from a thread."""

from __future__ import annotations

import contextlib
import http.client
import io
import re
import threading
from unittest import mock

import command_line
import temp_tree
import tools_loader

preview_serve = tools_loader.load("preview-serve")


class PreviewServeTest(temp_tree.TempTreeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("preview/index.html", "<p>preview</p>")
        self.write("preview/app.webmanifest", "{}")
        self.write("preview/font.ttf", b"\0\1")
        self.write(".env", "secret")
        quiet = mock.patch.object(preview_serve.PreviewHandler, "log_message")
        quiet.start()
        self.addCleanup(quiet.stop)
        server = preview_serve.make_server(
            self.root, "127.0.0.1", 0, "/preview/", ["Preview.test"]
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def request(
        self, path: str, method: str = "GET", host: str | None = None
    ) -> http.client.HTTPResponse:
        """PATH, sent to the server's address with HOST as its Host, if given."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, headers={"Host": host} if host else {})
        response = connection.getresponse()
        response.body = response.read()
        return response

    def test_root_redirects_to_the_start(self) -> None:
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                response = self.request("/?x=1", method)
                self.assertEqual(response.status, 302)
                self.assertEqual(response.getheader("Location"), "/preview/")

    def test_serves_the_page_uncached(self) -> None:
        response = self.request("/preview/")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, b"<p>preview</p>")
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertEqual(response.getheader("Content-Type"), "text/html; charset=utf-8")

    def test_head_of_a_file_sends_its_headers_without_a_body(self) -> None:
        response = self.request("/preview/index.html", "HEAD")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, b"")

    def test_types(self) -> None:
        manifest = self.request("/preview/app.webmanifest").getheader("Content-Type")
        self.assertEqual(manifest, "application/manifest+json; charset=utf-8")
        binary = self.request("/preview/font.ttf").getheader("Content-Type")
        self.assertNotIn("charset", binary)

    def test_lists_a_directory_leaving_out_what_is_refused(self) -> None:
        self.write("a&b/.env", "secret")
        self.write("a&b/odd name%.txt", "o")
        self.write("a&b/c/d.txt", "d")
        (self.root / "a&b/secret").symlink_to("../.env")
        response = self.request("/a%26b/")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "text/html; charset=utf-8")
        listing = response.body.decode("utf-8")
        self.assertEqual(
            re.findall(r'<a href="([^"]*)">([^<]*)</a>', listing),
            [("c/", "c/"), ("odd%20name%25.txt", "odd name%.txt")],
        )
        self.assertIn("<title>Directory listing for /a&amp;b/</title>", listing)

    def test_listing_an_unreadable_directory_is_not_found(self) -> None:
        self.write("listed/a.txt", "a")
        with mock.patch.object(
            preview_serve.os, "listdir", side_effect=PermissionError
        ):
            response = self.request("/listed/")
        self.assertEqual(response.status, 404)

    def test_refuses_what_design_render_refuses(self) -> None:
        (self.root / "public-config").symlink_to(".env")
        for path in ("/.env", "/public-config"):
            for method in ("GET", "HEAD"):
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.request(path, method).status, 404)

    def test_answers_localhost_an_address_and_an_allowed_name(self) -> None:
        for host in ("LocalHost", "127.0.0.1:8080", "[::1]:8080", "preview.TEST:8080"):
            with self.subTest(host=host):
                self.assertEqual(self.request("/preview/", host=host).status, 200)

    def test_refuses_any_other_host_reading_nothing(self) -> None:
        # Names under .invalid, which never resolve; none is looked up, since the
        # request goes to the server's address.
        hosts = ("rebound.invalid:8080", "localhost.invalid", "127.0.0.1.invalid")
        with mock.patch("builtins.open", side_effect=AssertionError) as opened:
            for host in hosts:
                for path in ("/", "/preview/"):
                    for method in ("GET", "HEAD"):
                        with self.subTest(host=host, path=path, method=method):
                            response = self.request(path, method, host)
                            self.assertEqual(response.status, 421)
        opened.assert_not_called()


class ArgumentsTest(temp_tree.TempTreeTestCase):
    def run_usage_error(self, *arguments: str) -> str:
        return command_line.usage_error(
            self, preview_serve.parse_arguments, "preview-serve", *arguments
        )

    def test_usage_errors(self) -> None:
        self.assertIn(
            "is not a directory",
            self.run_usage_error("--root", "/no/such", "--start", "/p/"),
        )
        self.assertIn(
            "is not a port",
            self.run_usage_error(
                "--root", str(self.root), "--start", "/p/", "--port", "70000"
            ),
        )

    def test_main_serves_until_interrupted(self) -> None:
        server = mock.Mock(server_address=("0.0.0.0", 1234))
        server.serve_forever.side_effect = KeyboardInterrupt
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            mock.patch.object(
                preview_serve, "make_server", return_value=server
            ) as made,
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            status = preview_serve.main(
                [
                    "--root",
                    str(self.root),
                    "--start",
                    "/p/",
                    "--address",
                    "0.0.0.0",
                    "--allow-host",
                    "a.test",
                    "--allow-host",
                    "b.test",
                ]
            )
        self.assertEqual(status, 0)
        made.assert_called_once_with(
            self.root.resolve(), "0.0.0.0", 8080, "/p/", ["a.test", "b.test"]
        )
        server.server_close.assert_called_once_with()
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(
            stderr.getvalue(),
            f"preview-serve: {self.root} at http://0.0.0.0:1234/\n",
        )
