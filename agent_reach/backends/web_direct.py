"""Read small public pages without an intermediary or browser."""

from __future__ import annotations

import http.client
import ipaddress
import os
import socket
import ssl
import time
import urllib.request
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

from agent_reach.runtime.result import BAD_INPUT, NOT_FOUND, UPSTREAM_BROKEN, ReachError, make_item
from agent_reach.utils.url import normalize_public_http_url

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
_SKIP = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside"}
_BLOCKS = {"article", "section", "main", "div", "p", "br", "li", "tr", "pre", "blockquote",
           "h1", "h2", "h3", "h4", "h5", "h6"}


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title: list[str] = []
        self.body: list[str] = []
        self.skip: list[str] = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip.append(tag)
        elif not self.skip:
            if tag == "title":
                self.in_title = True
            elif tag in _BLOCKS:
                self.body.append("\n")
            elif tag in ("td", "th"):
                self.body.append(" ")

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
        elif tag == "title":
            self.in_title = False
        elif tag in _BLOCKS:
            self.body.append("\n")

    def handle_data(self, data):
        if not self.skip:
            (self.title if self.in_title else self.body).append(data)


def _page_item(url: str, content: str, html: bool) -> dict:
    title = ""
    text = content.strip()
    if html:
        page = _Page()
        page.feed(content)
        page.close()
        title = " ".join("".join(page.title).split())
        lines = (" ".join(line.split()) for line in "".join(page.body).splitlines())
        text = "\n".join(line for line in lines if line)
        if (title.casefold().startswith(("just a moment...", "attention required! | cloudflare"))
                or "/cdn-cgi/challenge-platform/" in content[:4096]
                or text.casefold().startswith(("enable javascript to continue", "please enable javascript"))):
            raise ReachError(UPSTREAM_BROKEN, "Direct fetch returned a challenge or JavaScript shell")
    if not text:
        raise ReachError(UPSTREAM_BROKEN, "Direct fetch returned no readable text")
    return make_item(title=title, text=text, url=url)


def _remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def _connect(host: str, port: int, tls: bool, deadline: float) -> http.client.HTTPConnection:
    # Validate the entire answer, then connect to a numeric address from that
    # answer. Resolving the original name again would allow DNS rebinding.
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for *_, addr in addresses:
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ReachError(BAD_INPUT, "Direct fetch requires a public address")

    context = ssl.create_default_context() if tls else None
    if context and os.name == "nt" and not os.environ.get("SSL_CERT_FILE"):
        # Windows may only download a public root on first use by a native app.
        # Supplement its store with the CA bundle already shipped with Requests.
        from requests.utils import DEFAULT_CA_BUNDLE_PATH

        context.load_verify_locations(cafile=DEFAULT_CA_BUNDLE_PATH)
    conn = http.client.HTTPConnection(host, port)
    for family, kind, proto, _, addr in addresses:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(_remaining(deadline))
            sock.connect(addr)
        except OSError:
            sock.close()
            continue
        try:
            conn.sock = context.wrap_socket(sock, server_hostname=host) if context else sock
            return conn
        except BaseException:
            sock.close()
            raise
    _remaining(deadline)
    raise OSError("Cannot connect to the public page")


def direct_read(url: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    proxies = urllib.request.getproxies()
    for _ in range(6):  # Initial request and at most five redirects.
        try:
            url = normalize_public_http_url(url)
        except ValueError:
            raise ReachError(BAD_INPUT, "Direct fetch requires a public HTTP(S) URL") from None
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii")
        if (parts.scheme in proxies or "all" in proxies) and not urllib.request.proxy_bypass(host):
            # A proxy resolves the target itself. Leave it to the hosted readers.
            raise ReachError(UPSTREAM_BROKEN, "Direct fetch unavailable with an outbound proxy")
        if parts.fragment.startswith(("/", "!")):
            raise ReachError(UPSTREAM_BROKEN, "Client-side route requires a rendered page")
        path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
        if parts.query:
            path += "?" + quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")
        tls = parts.scheme == "https"
        conn = _connect(host, parts.port or (443 if tls else 80), tls, deadline)
        try:
            authority = f"[{host}]" if ":" in host else host
            if parts.port is not None:
                authority += f":{parts.port}"
            headers = {"Host": authority, "User-Agent": "Mozilla/5.0",
                       "Accept": "text/html,application/xhtml+xml,text/plain"}
            conn.request("GET", path, headers=headers)
            with conn.getresponse() as resp:
                if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                    url = urljoin(url, resp.getheader("Location"))
                    continue
                if resp.status in (404, 410):
                    raise ReachError(NOT_FOUND, f"the page answered HTTP {resp.status}")
                if resp.status != 200:
                    raise ReachError(UPSTREAM_BROKEN, f"Direct fetch returned HTTP {resp.status}")
                mime = resp.headers.get_content_type()
                if (mime not in {"text/html", "application/xhtml+xml", "text/plain"}
                        or resp.getheader("Content-Encoding", "identity") != "identity"):
                    raise ReachError(UPSTREAM_BROKEN, "Unsupported direct response format")
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ReachError(UPSTREAM_BROKEN, "Direct response exceeds size limit")
                if resp.length:
                    raise ReachError(UPSTREAM_BROKEN, "Incomplete direct response")
                content = raw.decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
                return _page_item(url, content, mime != "text/plain")
        finally:
            conn.close()
    raise ReachError(UPSTREAM_BROKEN, "Too many redirects")
