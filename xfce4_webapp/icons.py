"""Find a website's name and best icon, and turn it into a file XFCE can display."""

from __future__ import annotations

import json
import re
import zlib
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
PAGE_TIMEOUT = 10
ICON_TIMEOUT = 6
MAX_BYTES = 5 * 1024 * 1024
MAX_ICON_SIZE = 256
PNG_SIG = b"\x89PNG\r\n\x1a\n"


@dataclass
class IconData:
    data: bytes
    ext: str  # png, svg, ico, jpg, gif, webp


@dataclass
class IconCandidate:
    url: str
    score: int


@dataclass
class SiteInfo:
    url: str
    name: str = ""
    candidates: list[IconCandidate] = field(default_factory=list)
    error: str = ""


def _fetch(url: str, timeout: float) -> tuple[bytes, str, str]:
    """(body, final URL, content type)."""
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urlopen(req, timeout=timeout) as resp:
        body = resp.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError(f"response too large: {url}")
        return body, resp.geturl(), resp.headers.get_content_charset() or "utf-8"


class _HeadParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "link":
            self.links.append(a)
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key:
                self.meta.setdefault(key, a.get("content", ""))
        elif tag == "title" and not self.title:
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _declared_size(sizes: str) -> int:
    best = 0
    for token in sizes.lower().split():
        if token == "any":
            best = max(best, 512)
        m = re.fullmatch(r"(\d+)x(\d+)", token)
        if m:
            best = max(best, min(int(m.group(1)), int(m.group(2))))
    return best


def _link_score(rel_tokens: set[str], sizes: str, href: str) -> int:
    size = _declared_size(sizes)
    if size:
        return size
    if urlsplit(href).path.lower().endswith(".svg"):
        return 256
    if "fluid-icon" in rel_tokens:
        return 512
    if rel_tokens & {"apple-touch-icon", "apple-touch-icon-precomposed"}:
        return 180
    return 32


_ICON_RELS = {"icon", "apple-touch-icon", "apple-touch-icon-precomposed", "fluid-icon"}


def parse_html(html: str, base_url: str) -> tuple[str, list[IconCandidate], str]:
    """(site name, icon candidates, manifest URL) from a page's HTML."""
    p = _HeadParser()
    try:
        p.feed(html)
    except Exception:  # malformed HTML: keep whatever was parsed
        pass
    candidates = []
    manifest = ""
    for link in p.links:
        rel = set(link.get("rel", "").lower().split())
        href = link.get("href", "").strip()
        if not href:
            continue
        if "manifest" in rel and not manifest:
            manifest = urljoin(base_url, href)
        elif rel & _ICON_RELS:
            candidates.append(
                IconCandidate(urljoin(base_url, href), _link_score(rel, link.get("sizes", ""), href))
            )
    name = (
        p.meta.get("application-name")
        or p.meta.get("og:site_name")
        or p.meta.get("apple-mobile-web-app-title")
        or p.title
    )
    return _clean(name), candidates, manifest


def parse_manifest(text: str, base_url: str) -> tuple[str, list[IconCandidate]]:
    data = json.loads(text)
    if not isinstance(data, dict):
        return "", []
    name = _clean(str(data.get("short_name") or data.get("name") or ""))
    candidates = []
    for icon in data.get("icons") or []:
        if not isinstance(icon, dict) or not icon.get("src"):
            continue
        score = _declared_size(str(icon.get("sizes", ""))) or 128
        purposes = str(icon.get("purpose", "any")).split()
        if "any" not in purposes:  # maskable/monochrome-only icons look worse in menus
            score //= 2
        candidates.append(IconCandidate(urljoin(base_url, str(icon["src"])), score))
    return name, candidates


def inspect_site(url: str) -> SiteInfo:
    """Fetch the page (and its manifest) and collect name and icon candidates.

    Never raises for network problems; they are reported in SiteInfo.error.
    """
    info = SiteInfo(url=url)
    manifest_url = ""
    try:
        body, final_url, charset = _fetch(url, PAGE_TIMEOUT)
        info.url = final_url
        html = body[:512 * 1024].decode(charset, errors="replace")
        info.name, info.candidates, manifest_url = parse_html(html, final_url)
    except (URLError, OSError, ValueError) as e:
        info.error = f"Could not load {url}: {getattr(e, 'reason', e)}"
    if manifest_url:
        try:
            body, final, _ = _fetch(manifest_url, PAGE_TIMEOUT)
            m_name, m_icons = parse_manifest(body.decode("utf-8", errors="replace"), final)
            info.name = m_name or info.name
            info.candidates += m_icons
        except (URLError, OSError, ValueError):
            pass
    origin = urljoin(info.url, "/")
    known = {c.url for c in info.candidates}
    for path, score in (("apple-touch-icon.png", 179), ("favicon.ico", 16)):
        fallback = urljoin(origin, path)
        if fallback not in known:
            info.candidates.append(IconCandidate(fallback, score))
    # Highest score first; PNG/SVG before ICO at equal score.
    info.candidates.sort(key=lambda c: (-c.score, c.url.lower().endswith(".ico")))
    return info


def sniff(data: bytes) -> str | None:
    if data.startswith(PNG_SIG):
        return "png"
    if data[:4] == b"\x00\x00\x01\x00":
        return "ico"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"GIF8":
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    head = data[:2048].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return "svg"
    return None


def _ico_best_png(data: bytes) -> bytes | None:
    """Largest PNG image embedded in an .ico file, if any."""
    count = int.from_bytes(data[4:6], "little")
    best: tuple[int, bytes] | None = None
    for i in range(count):
        entry = data[6 + 16 * i: 22 + 16 * i]
        if len(entry) < 16:
            break
        width = entry[0] or 256
        size = int.from_bytes(entry[8:12], "little")
        offset = int.from_bytes(entry[12:16], "little")
        blob = data[offset:offset + size]
        if blob.startswith(PNG_SIG) and (best is None or width > best[0]):
            best = (width, blob)
    return best[1] if best else None


def _gdk_pixbuf():
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        return GdkPixbuf
    except Exception:
        return None


def _to_png(data: bytes) -> bytes | None:
    """Decode any image format GdkPixbuf knows and re-encode as PNG (max 256px)."""
    GdkPixbuf = _gdk_pixbuf()
    if GdkPixbuf is None:
        return None
    try:
        loader = GdkPixbuf.PixbufLoader()
        loader.write(data)
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return None
        w, h = pixbuf.get_width(), pixbuf.get_height()
        if max(w, h) > MAX_ICON_SIZE:
            scale = MAX_ICON_SIZE / max(w, h)
            pixbuf = pixbuf.scale_simple(
                max(1, round(w * scale)), max(1, round(h * scale)), GdkPixbuf.InterpType.HYPER
            )
        ok, buf = pixbuf.save_to_bufferv("png", [], [])
        return bytes(buf) if ok else None
    except Exception:
        return None


def normalize(data: bytes) -> IconData | None:
    """Turn downloaded bytes into an icon file XFCE can show, or None if not an image."""
    ext = sniff(data)
    if ext is None:
        return None
    if ext == "svg":
        return IconData(data, "svg")  # scalable, keep as is
    png = _to_png(data)
    if png:
        return IconData(png, "png")
    if ext == "ico":  # no GdkPixbuf: use an embedded PNG if there is one
        embedded = _ico_best_png(data)
        if embedded:
            return IconData(embedded, "png")
    return IconData(data, ext)


def fetch_site_icon(url: str, site: SiteInfo | None = None) -> IconData | None:
    site = site or inspect_site(url)
    for candidate in site.candidates:
        try:
            body, _, _ = _fetch(candidate.url, ICON_TIMEOUT)
        except (URLError, OSError, ValueError):
            continue
        icon = normalize(body)
        if icon:
            return icon
    return None


def load_local_icon(path: str | Path) -> IconData:
    data = Path(path).expanduser().read_bytes()
    icon = normalize(data)
    if icon is None:
        raise ValueError(f"Not a supported image file: {path}")
    return icon


_PALETTE = [
    "#e53935", "#d81b60", "#8e24aa", "#5e35b1", "#3949ab", "#1e88e5", "#039be5",
    "#00897b", "#43a047", "#7cb342", "#f4511e", "#6d4c41", "#546e7a",
]


def letter_icon(name: str, seed: str = "") -> IconData:
    """A coloured circle with the app's first letter, for sites without a usable icon."""
    letter = next((c for c in name if c.isalnum()), "?").upper()
    color = _PALETTE[zlib.crc32((seed or name).encode()) % len(_PALETTE)]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
        f'<circle cx="128" cy="128" r="120" fill="{color}"/>'
        '<text x="128" y="172" text-anchor="middle" font-family="sans-serif" '
        f'font-weight="bold" font-size="128" fill="#ffffff">{escape(letter)}</text></svg>\n'
    )
    return IconData(svg.encode(), "svg")
