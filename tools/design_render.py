"""Render static pages in headless Chromium and collect what went wrong.

A page is served from a local root over HTTP, so that root-relative references, module
scripts and ``fetch`` behave as they do when deployed, rather than under ``file://``.
Every page requested by an ``.html`` or ``.htm`` path gets a capture script injected as
the first child of ``<head>``, ahead of anything the page loads, which records failed
resource loads, fetches and XMLHttpRequests answered with an error status, Content
Security Policy refusals, uncaught errors, unhandled rejections and ``console.error``
calls into a ``data-render-errors`` attribute on ``<html>``. Chromium's ``--dump-dom``
then hands back the DOM after scripts have run, attribute included.
"""

import contextlib
import dataclasses
import functools
import html.parser
import http.server
import json
import os
import pathlib
import re
import signal
import string
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator

ERRORS_ATTRIBUTE = "data-render-errors"

DEFAULT_CHROMIUM = "chromium"
DEFAULT_BUDGET_MS = 5000
DEFAULT_TIMEOUT_S = 60
GROUP_EXIT_TIMEOUT_S = 10

# The `error` listener captures, since a failed <link>, <script> or <img> load fires a
# non-bubbling `error` at the element. The attribute starts as `[]`, so its absence
# proves the script never ran. Loads a stylesheet starts, such as fonts, background
# images and @import, fire no event at an element, and a fetch or XMLHttpRequest
# answered with an error status fires no event at all, so their failures are read from
# Resource Timing, which skips initiators an `error` event already reports, and beacons.
# A failed @import's `error` at a <style> carries no URL, so it is left to Resource
# Timing. A browser without `responseStatus` is recorded as unable to check. The icon
# headless Chromium fetches reaches Resource Timing before or after the DOM is dumped,
# varying by run, so it is skipped there, and `missing_icons` requests each icon a
# <link> names instead.
CAPTURE_SCRIPT = """<script>(function () {
  var root = document.documentElement;
  var errors = [];
  function record(entry) {
    errors.push(entry);
    root.setAttribute('ERRORS_ATTRIBUTE', JSON.stringify(errors));
  }
  function text(value) {
    if (value instanceof Error) { return value.stack || String(value); }
    if (typeof value === 'string') { return value; }
    // JSON.stringify gives undefined for undefined, a function or a Symbol.
    try { return JSON.stringify(value) ?? String(value); }
    catch (e) { return String(value); }
  }
  root.setAttribute('ERRORS_ATTRIBUTE', '[]');
  window.addEventListener('error', function (event) {
    var target = event.target;
    if (target && target !== window && target.tagName) {
      if (target.tagName.toLowerCase() === 'style') { return; }
      record({kind: 'resource', tag: target.tagName.toLowerCase(),
              url: target.currentSrc || target.src || target.href || ''});
    } else {
      record({kind: 'error', message: text(event.error || event.message),
              source: event.filename || '', line: event.lineno || 0});
    }
  }, true);
  window.addEventListener('unhandledrejection', function (event) {
    record({kind: 'unhandledrejection', message: text(event.reason)});
  });
  document.addEventListener('securitypolicyviolation', function (event) {
    record({kind: 'csp', directive: event.effectiveDirective,
            url: event.blockedURI});
  });
  var consoleError = console.error;
  console.error = function () {
    record({kind: 'console.error',
            message: Array.prototype.map.call(arguments, text).join(' ')});
    return consoleError.apply(console, arguments);
  };
  var reportedElsewhere = {img: true, link: true, script: true, beacon: true};
  if (!('responseStatus' in PerformanceResourceTiming.prototype)) {
    record({kind: 'unsupported',
            message: 'no PerformanceResourceTiming.responseStatus, so failed ' +
                     'loads started from CSS, fetch or XMLHttpRequest cannot be ' +
                     'seen'});
    return;
  }
  function browserIcon(entry) {
    if (entry.initiatorType !== 'other') { return false; }
    if (entry.name === location.origin + '/favicon.ico') { return true; }
    return Array.prototype.some.call(
      document.querySelectorAll('link[rel~="icon" i]'),
      function (link) { return link.href === entry.name; });
  }
  new PerformanceObserver(function (list) {
    list.getEntries().forEach(function (entry) {
      if (entry.responseStatus >= 400 &&
          !reportedElsewhere.hasOwnProperty(entry.initiatorType) &&
          !browserIcon(entry)) {
        record({kind: 'response', initiator: entry.initiatorType,
                status: entry.responseStatus, url: entry.name});
      }
    });
  }).observe({type: 'resource', buffered: true});
})();</script>""".replace("ERRORS_ATTRIBUTE", ERRORS_ATTRIBUTE)

_CLASS_SELECTOR = re.compile(r"\.(-?[A-Za-z_][A-Za-z0-9_-]*)")

HTML_SUFFIXES = frozenset({".html", ".htm"})
# The pages a static server answers a directory with.
INDEX_PAGES = http.server.SimpleHTTPRequestHandler.index_pages


class RenderError(Exception):
    """A page could not be rendered, or its render could not be read."""


@dataclasses.dataclass(frozen=True)
class Render:
    """The DOM Chromium dumped for a page, and the errors captured in it."""

    dom: str
    errors: list[dict]


def _line_starts(text: str) -> list[int]:
    """Return the offset of the first character of each line of ``text``."""
    return [0] + [index + 1 for index, char in enumerate(text) if char == "\n"]


def _offset(starts: list[int], position: tuple[int, int]) -> int:
    line, column = position
    return starts[line - 1] + column


class _InsertionPoint(html.parser.HTMLParser):
    """Find where the first child of ``<head>`` goes, as a parser sees the markup."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self._starts = _line_starts(text)
        self.after_head: int | None = None
        self.after_html: int | None = None
        self.after_doctype: int | None = None

    def _end_of_tag(self) -> int:
        return _offset(self._starts, self.getpos()) + len(self.get_starttag_text())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "head" and self.after_head is None:
            self.after_head = self._end_of_tag()
        elif tag == "html" and self.after_html is None:
            self.after_html = self._end_of_tag()

    def handle_decl(self, decl: str) -> None:
        if self.after_doctype is None and decl.lower().startswith("doctype"):
            self.after_doctype = _offset(self._starts, self.getpos()) + len(decl) + 3


def inject_capture(text: str) -> str:
    """Return ``text`` with the capture script as the first child of ``<head>``.

    Where the page omits ``<head>``, the script goes where the parser would open the
    implied head: after ``<html>``, else after the doctype, else first.
    """
    finder = _InsertionPoint(text)
    finder.feed(text)
    finder.close()
    for point in (finder.after_head, finder.after_html, finder.after_doctype):
        if point is not None:
            return text[:point] + CAPTURE_SCRIPT + text[point:]
    return CAPTURE_SCRIPT + text


class _HtmlAttributes(html.parser.HTMLParser):
    """Collect the attributes of the first ``<html>`` element."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.attributes: dict[str, str | None] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "html" and self.attributes is None:
            self.attributes = dict(attrs)


def parse_render_errors(dom: str) -> list[dict]:
    """Return the errors the capture script recorded in a dumped DOM.

    Raises RenderError when the attribute is missing, since that means the capture
    script never ran and the page's silence proves nothing.
    """
    parser = _HtmlAttributes()
    parser.feed(dom)
    parser.close()
    value = (parser.attributes or {}).get(ERRORS_ATTRIBUTE)
    if value is None:
        raise RenderError(
            f"no {ERRORS_ATTRIBUTE} attribute on <html>: the capture script "
            "did not run, so the page was not checked"
        )
    return json.loads(value)


_DESCRIPTIONS = {
    "resource": "failed to load <{tag}> {url}",
    "response": "failed to load {url} (HTTP {status}, started by {initiator})",
    "csp": "Content Security Policy {directive} refused {url}",
    "unsupported": "not checked: {message}",
    "unhandledrejection": "unhandledrejection: {message}",
    "console.error": "console.error: {message}",
}


def describe_error(entry: dict) -> str:
    """Return a one-line description of a captured error entry."""
    if entry["kind"] == "error":
        where = f" (at {entry['source']}:{entry['line']})" if entry["source"] else ""
        return f"uncaught error: {entry['message']}{where}"
    return _DESCRIPTIONS[entry["kind"]].format_map(entry)


def parse_class_selector(selector: str) -> str:
    """Return the class name in a simple ``.name`` selector.

    Raises ValueError for anything richer, rather than matching it wrongly.
    """
    match = _CLASS_SELECTOR.fullmatch(selector)
    if match is None:
        raise ValueError(
            f"unsupported selector {selector!r}: only a single class, "
            "such as '.load-error', is supported"
        )
    return match.group(1)


class _ClassFinder(html.parser.HTMLParser):
    def __init__(self, class_name: str) -> None:
        super().__init__(convert_charrefs=True)
        self._class_name = class_name
        self.matches: list[tuple[str, int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name == "class" and value and self._class_name in value.split():
                self.matches.append((tag, self.getpos()[0]))
                return


def find_marked(dom: str, class_name: str) -> list[tuple[str, int]]:
    """Return the tag name and DOM line of each element with ``class_name``."""
    finder = _ClassFinder(class_name)
    finder.feed(dom)
    finder.close()
    return finder.matches


class _Icons(html.parser.HTMLParser):
    """Collect the first ``<base>`` href and each icon ``<link>``'s href."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.base: str | None = None
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        # A backslash reads as a slash, as in the http(s) URL of every served page.
        href = (attributes.get("href") or "").strip(" \t\n\r\f").replace("\\", "/")
        if tag == "base" and self.base is None and "href" in attributes:
            self.base = href
        relations = (attributes.get("rel") or "").lower().split()
        if tag == "link" and "icon" in relations and href:
            self.hrefs.append(href)


def missing_icons(dom: str, url: str, base_url: str) -> list[str]:
    """Return a description of each icon in a dumped DOM that the server fails.

    ``url`` is the page's, and ``base_url`` the server's, so an icon elsewhere goes
    unchecked.
    """
    finder = _Icons()
    finder.feed(dom)
    finder.close()
    base = urllib.parse.urljoin(url, finder.base or "")
    # The server is on the loopback, so the request goes direct, as Chromium's go,
    # whatever proxy the environment names.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    missing = []
    for href in finder.hrefs:
        # Sent as a browser sends it, with each character outside printable ASCII
        # percent-encoded in UTF-8.
        icon = urllib.parse.quote(urllib.parse.urljoin(base, href), string.punctuation)
        if not icon.startswith(base_url):
            continue
        request = urllib.request.Request(icon, method="HEAD")
        try:
            opener.open(request, timeout=DEFAULT_TIMEOUT_S).close()
        except urllib.error.HTTPError as error:
            error.close()
            missing.append(f"failed to load icon {icon} (HTTP {error.code})")
    return missing


def refused(directory: str, url: str, path: str) -> bool:
    """Whether a server of ``directory`` refuses ``url``, which it maps to ``path``.

    The tree served is usually a whole repository, so a segment starting ``.``, as in
    ``.git``, is refused in the URL or the real path, as is a real path outside
    ``directory``. A directory is judged by its index, where it has one.
    """
    segments = urllib.parse.unquote(urllib.parse.urlsplit(url).path).split("/")
    if any(segment.startswith(".") for segment in segments):
        return True
    root = pathlib.Path(directory).resolve()
    served = pathlib.Path(path)
    if served.is_dir():
        indexes = (served / name for name in INDEX_PAGES)
        served = next((index for index in indexes if index.is_file()), served)
    target = served.resolve()
    if not target.is_relative_to(root):
        return True
    return any(part.startswith(".") for part in target.relative_to(root).parts)


class _InjectingHandler(http.server.SimpleHTTPRequestHandler):
    """Serve a directory, injecting the capture script into HTML pages.

    Pages are served as UTF-8. Bytes that are not valid UTF-8 pass through unchanged
    rather than failing the request. What ``refused`` names is answered 404.
    """

    def _refuse(self) -> bool:
        """Answer a refused request; return True when answered."""
        if refused(self.directory, self.path, self.translate_path(self.path)):
            self.send_error(404)
            return True
        return False

    def do_GET(self) -> None:
        if self._refuse():
            return
        path = pathlib.Path(self.translate_path(self.path))
        if path.suffix.lower() not in HTML_SUFFIXES or not path.is_file():
            super().do_GET()
            return
        text = path.read_bytes().decode("utf-8", errors="surrogateescape")
        body = inject_capture(text).encode("utf-8", errors="surrogateescape")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self) -> None:
        if not self._refuse():
            super().do_HEAD()

    def log_message(self, format: str, *args: object) -> None:
        """Keep request logs off stderr, where findings go."""


@contextlib.contextmanager
def serve(root: pathlib.Path) -> Iterator[str]:
    """Serve ``root`` on an ephemeral loopback port; yield its base URL."""
    handler = functools.partial(_InjectingHandler, directory=os.path.abspath(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def served_path(root: pathlib.Path, page: pathlib.Path) -> str:
    """Return the path ``page`` is served at below ``root``, in POSIX form.

    A symlinked page keeps its own path, so its relative references resolve beside the
    link. Raises ValueError when ``page`` is not inside ``root``.
    """
    page_path = pathlib.Path(os.path.abspath(page))
    real_root = root.resolve()
    candidates = (
        (pathlib.Path(os.path.abspath(root)), page_path),
        (real_root, page_path),
        (real_root, page_path.parent.resolve() / page_path.name),
    )
    for base, path in candidates:
        if path.is_relative_to(base):
            return path.relative_to(base).as_posix()
    raise ValueError(f"{page} is not inside the served root {root}")


def page_url(base_url: str, root: pathlib.Path, page: pathlib.Path) -> str:
    """Return the URL ``page`` has when ``root`` is served at ``base_url``."""
    return base_url + urllib.parse.quote(served_path(root, page))


def _chromium(
    url: str,
    flags: list[str],
    output: tuple[str, str] | None = None,
    *,
    chromium: str = DEFAULT_CHROMIUM,
    budget_ms: int = DEFAULT_BUDGET_MS,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> str | bytes:
    """Run headless Chromium on ``url`` with ``flags``; return its stdout.

    Given ``output``, a flag that writes a file and the file's name, return the file's
    bytes instead.
    """
    with tempfile.TemporaryDirectory(prefix="design-render-") as profile:
        if output is not None:
            flag, name = output
            out = pathlib.Path(profile) / name
            flags = [*flags, f"{flag}={out}"]
        command = [
            chromium,
            "--headless",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            f"--user-data-dir={profile}",
            f"--virtual-time-budget={budget_ms}",
            *flags,
            url,
        ]
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired as error:
            raise RenderError(
                f"{chromium} did not finish {url} within {timeout_s}s"
            ) from error
        finally:
            _end_group(process, chromium)
        if process.returncode != 0:
            raise RenderError(
                f"{chromium} exited {process.returncode} on {url}: {stderr.strip()}"
            )
        return stdout if output is None else out.read_bytes()


def _end_group(process: subprocess.Popen, chromium: str) -> None:
    """Kill the process group ``process`` leads, and wait until it is gone.

    Chromium's renderer, GPU and crashpad processes outlive the browser process and go
    on writing to the profile, whose removal would then fail. The group is given
    ``GROUP_EXIT_TIMEOUT_S`` to go once the leader has.
    """
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.stdout.close()
    process.stderr.close()
    process.wait()
    deadline = time.monotonic() + GROUP_EXIT_TIMEOUT_S
    while True:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        if time.monotonic() > deadline:
            raise RenderError(
                f"processes {chromium} started survived SIGKILL "
                f"for {GROUP_EXIT_TIMEOUT_S}s"
            )
        time.sleep(0.05)


def dump_dom(url: str, **options: object) -> str:
    """Load ``url`` in headless Chromium and return the DOM it settles on."""
    return _chromium(url, ["--dump-dom"], **options)


def screenshot(url: str, width: int, height: int, **options: object) -> bytes:
    """Return a PNG of ``url`` in a ``width`` by ``height`` window, ground clear."""
    flags = [
        f"--window-size={width},{height}",
        "--hide-scrollbars",
        "--default-background-color=00000000",
    ]
    return _chromium(
        url,
        flags,
        ("--screenshot", "screenshot.png"),
        **options,
    )


def render_url(url: str, **chromium_options: object) -> Render:
    """Render ``url`` and return its DOM with the captured errors."""
    dom = dump_dom(url, **chromium_options)
    return Render(dom=dom, errors=parse_render_errors(dom))
