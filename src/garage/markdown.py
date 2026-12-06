"""The small Markdown dialect of the vehicle notes: headings, lists, tables, quotes, links, images and code, as safe
HTML.

Everything is escaped first; links to PDFs of the vehicle open the built-in reader, other notes the note viewer,
images of the vehicle are shown inline, and only web (http, https) or site-relative addresses are kept, so a note can
never inject a script.
"""

import html
import posixpath
import re
from urllib.parse import quote

from garage import reader

DOCUMENT = re.compile(r"\.(pdf|md)$", re.I)
IMAGE = re.compile(r"\.(png|jpe?g|gif|webp|svg|heic)$", re.I)
ORDERED = re.compile(r"^\s*\d+[.)]\s+")
TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
BULLET = re.compile(r"^\s*[-*]\s+")


def viewer_url(veh: str, rel: str) -> str:
    return f"/v/{quote(veh, safe='')}/file?path={quote(rel, safe='/')}"


def document_url(veh: str, rel: str) -> str:
    """A PDF opens in the built-in reader (`#page=N` kept), a note in the note viewer."""
    path, _, fragment = rel.partition("#")
    if path.lower().endswith(".pdf"):
        page = re.match(r"page=(\d+)", fragment)
        return reader.url(reader.vehicle_pdf(veh, path), int(page[1]) if page else None)
    return viewer_url(veh, path)


def local(folder: str, url: str) -> str | None:
    """A path of the vehicle relative to the note, None if it climbs out of the vehicle."""
    rel = posixpath.normpath(posixpath.join(folder, url))
    return None if rel.startswith("..") or rel.startswith("/") else rel


def inline(text: str, veh: str, folder: str, refs: dict[str, str] | None = None) -> str:
    text = html.escape(text)
    codes: list[str] = []
    text = re.sub(r"`([^`]+)`", lambda m: codes.append(m.group(1)) or f"\x00{len(codes) - 1}\x00", text)
    images: list[str] = []

    def image(m: re.Match) -> str:
        alt, url = m.group(1), html.unescape(m.group(2))
        if url.startswith("/") and not url.startswith("//"):
            src = url
        elif IMAGE.search(url) and not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) and (rel := local(folder, url)):
            src = viewer_url(veh, rel)
        else:
            return alt
        images.append(f'<img src="{html.escape(src, quote=True)}" alt="{alt}" loading="lazy">')
        return f"\x01{len(images) - 1}\x01"

    text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", image, text)

    if refs:  # « RM616E p. 1081 », « (NCF258E, p. 266) » → the manual at that page in the reader
        codes_alt = "|".join(sorted((re.escape(c) for c in refs), key=len, reverse=True))
        pattern = re.compile(rf"\b({codes_alt})\b(?:([^\n.;<\x00\x01\x02\[\]]{{0,40}}?)\bp\.\s?(\d{{1,4}}))?")

        def reference(m: re.Match) -> str:
            page = int(m.group(3)) if m.group(3) else None
            href = html.escape(reader.url(reader.vehicle_pdf(veh, refs[m.group(1)]), page), quote=True)
            images.append(f'<a class="ref" href="{href}">{m.group(0)}</a>')
            return f"\x01{len(images) - 1}\x01"

        text = pattern.sub(reference, text)

    def link(m: re.Match) -> str:
        label, url = m.group(1), html.unescape(m.group(2))
        if re.match(r"^https?://", url):
            return f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">{label}</a>'
        if url.startswith("/") and not url.startswith("//"):
            target = url
        elif DOCUMENT.search(url.partition("#")[0]) and not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):
            rel = local(folder, url)
            if rel is None:
                return label
            target = document_url(veh, rel)
        else:
            return label  # javascript:, data: ... are shown as plain text
        return f'<a href="{html.escape(target, quote=True)}">{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", text)
    text = re.sub(r"\x01(\d+)\x01", lambda m: images[int(m.group(1))], text)

    def restore(m: re.Match) -> str:
        code = codes[int(m.group(1))]
        if DOCUMENT.search(code):
            rel = local(folder, code) if code.startswith(".") else code
            if rel:
                href = html.escape(document_url(veh, rel), quote=True)
                return f'<a href="{href}"><code>{html.escape(code)}</code></a>'
        return f"<code>{html.escape(code)}</code>"

    return re.sub(r"\x00(\d+)\x00", restore, text)


def to_html(text: str, veh: str, folder: str, refs: dict[str, str] | None = None) -> str:
    out: list[str] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if TABLE_ROW.match(line) and i + 1 < len(lines) and TABLE_RULE.match(lines[i + 1]):
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2
            table = "<table><tr>" + "".join(f"<th>{inline(c, veh, folder, refs)}</th>" for c in header) + "</tr>"
            while i < len(lines) and TABLE_ROW.match(lines[i]):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                table += "<tr>" + "".join(f"<td>{inline(c, veh, folder, refs)}</td>" for c in cells) + "</tr>"
                i += 1
            out.append(table + "</table>")
            continue
        if line.strip().startswith("```"):
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
            i += 1
            continue
        if ORDERED.match(line):
            items = []
            while i < len(lines) and ORDERED.match(lines[i]):
                items.append("<li>" + inline(ORDERED.sub("", lines[i]), veh, folder, refs) + "</li>")
                i += 1
            out.append("<ol>" + "".join(items) + "</ol>")
            continue
        if m := re.match(r"^(#{1,6})\s+(.*)", line):
            n = len(m.group(1))
            out.append(f"<h{n}>{inline(m.group(2), veh, folder, refs)}</h{n}>")
        elif line.startswith(">"):
            out.append(f"<blockquote>{inline(line[1:].strip(), veh, folder, refs)}</blockquote>")
        elif BULLET.match(line):
            items = []
            while i < len(lines) and BULLET.match(lines[i]):
                items.append("<li>" + inline(BULLET.sub("", lines[i]), veh, folder, refs) + "</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif line.strip():
            out.append("<p>" + inline(line, veh, folder, refs) + "</p>")
        i += 1
    return "\n".join(out)
