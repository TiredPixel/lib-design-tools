"""tools/preview-serve, on a fabricated tree served from a thread."""

from __future__ import annotations

import contextlib
import http.client
import io
import re
import socket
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
        server = preview_serve.make_server(self.root, "127.0.0.1", 0, "/preview/")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def request(self, path: str, method: str = "GET") -> http.client.HTTPResponse:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path)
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
            "is not a /-rooted path",
            self.run_usage_error("--root", str(self.root), "--start", "p/"),
        )
        self.assertIn(
            "is not a port",
            self.run_usage_error(
                "--root", str(self.root), "--start", "/p/", "--port", "70000"
            ),
        )

    def test_start_on_another_host_is_a_usage_error(self) -> None:
        cases = {
            "//example.com/": "names another host",
            "/\\example.com/": "names another host",
            "\\/example.com/": "is not a /-rooted path",
            "///example.com/": "names another host",
        }
        for start, expected in cases.items():
            with self.subTest(start=start):
                self.assertIn(
                    expected,
                    self.run_usage_error("--root", str(self.root), "--start", start),
                )

    def test_start_outside_printable_ascii_is_a_usage_error(self) -> None:
        for start in ("/p/\r\nSet-Cookie: x=1", "/café/"):
            with self.subTest(start=start):
                self.assertIn(
                    "percent-encode it",
                    self.run_usage_error("--root", str(self.root), "--start", start),
                )

    def test_start_on_root_itself_is_a_usage_error(self) -> None:
        for start in ("/", "/?x", "/a/..", "/p\\..\\", "/%2e/", "/%2E"):
            with self.subTest(start=start):
                self.assertIn(
                    "which would redirect to itself",
                    self.run_usage_error("--root", str(self.root), "--start", start),
                )

    def test_start_on_this_host_is_accepted(self) -> None:
        for start in ("/p//q/", "/a/../p/", "/%2e/p/", "/p?x=/../"):
            with self.subTest(start=start):
                arguments = preview_serve.parse_arguments(
                    ["--root", str(self.root), "--start", start]
                )
                self.assertEqual(arguments.start, start)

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
                ["--root", str(self.root), "--start", "/p/", "--address", "0.0.0.0"]
            )
        self.assertEqual(status, 0)
        made.assert_called_once_with(self.root.resolve(), "0.0.0.0", 8080, "/p/")
        server.server_close.assert_called_once_with()
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(
            stderr.getvalue(),
            f"preview-serve: {self.root} at http://0.0.0.0:1234/\n",
        )

    def run_main(self, *arguments: str) -> tuple[int, str]:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            status = preview_serve.main(
                ["--root", str(self.root), "--start", "/p/", *arguments]
            )
        return status, stderr.getvalue()

    def test_main_fails_on_a_port_in_use(self) -> None:
        held = self.enterContext(socket.socket())
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        status, stderr = self.run_main("--port", str(port))
        self.assertEqual(status, 1)
        self.assertEqual(
            stderr,
            f"preview-serve: cannot listen on 127.0.0.1:{port}:"
            " Address already in use\n",
        )
