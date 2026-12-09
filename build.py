#!/usr/bin/env python3
"""Build the static book site from FULL-GUIDE-A-TO-Z.md.

Reads ~/workspace/hackathon-mcp/FULL-GUIDE-A-TO-Z.md (the complete A-to-Z
guide to the FDE Hackathon Stockroom MCP project) and generates
index.html in this folder. style.css and book.js are hand-written
companions loaded by that page; this script only converts the guide.

Converter (Python stdlib only, no dependencies):
  - # / ## / ### headings with stable slug anchor ids
    (## = chapter, ### = sub-section; both go into the sidebar TOC)
  - **bold**, *italic*, `inline code`
  - fenced code blocks (``` with optional language)
  - GFM tables (header + separator row, with :-- / --: / :-: alignment)
  - unordered and ordered lists (nested by indent, blank-line tolerant)
  - [links](url) (external links get target=_blank) and bare URLs
  - ![alt](src) images (a lone image paragraph plus a following
    "*Figure: ...*" caption paragraph merge into one <figure>)
  - raw HTML blocks (lines starting with <tag ...>, e.g. <figure> /
    <video>), passed through verbatim for embedded media
  - blockquotes (> ...), horizontal rules (---)
  - full UTF-8 (en-dash, arrows, etc.)

Nothing is shortened or summarised: every paragraph, table, list, code
block and link in the guide appears in the output. The guide's title
(# heading) and its five front-matter lines (Project/Student/Client/
Written/Status) are rendered once, in the cover header, instead of in
the body text, so the visible word count stays comparable.

Usage:  python3 build.py
Output: index.html  (plus a verification report printed to stdout)
"""

import html
import re
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GUIDE = ROOT.parent / "FULL-GUIDE-A-TO-Z.md"
OUT = ROOT / "index.html"

# ---------------------------------------------------------------- slugify

def slugify(text):
    """Stable anchor id from heading text: lowercase, ascii, hyphens."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[`'\"()\[\]{}]", "", text)
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"\s+", "-", text.strip())
    text = re.sub(r"-+", "-", text).strip("-")
    return text or "section"


def plain_text(md):
    """Heading text with markdown markup stripped (for TOC labels)."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", md)
    text = text.replace("`", "")
    text = text.replace("**", "").replace("__", "")
    text = text.replace("*", "")
    return text.strip()


# ---------------------------------------------------------------- inline

class InlineParser:
    """Inline markdown -> HTML. Stash code/links as placeholders so later
    passes (bold/italic/bare-URL) cannot mangle their contents."""

    def __init__(self):
        self.store = []

    def stash(self, fragment):
        self.store.append(fragment)
        return "\x00%d\x00" % (len(self.store) - 1)

    def parse(self, text):
        text = html.escape(text)

        # `inline code`
        text = re.sub(r"`([^`]+)`",
                      lambda m: self.stash("<code>%s</code>" % m.group(1)),
                      text)

        # ![alt](src) -- images (must run before the link rule, or the
        # link regex would eat the [alt](src) part and leave a stray !)
        text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)",
                      lambda m: self.stash(
                          '<img src="%s" alt="%s" loading="lazy">'
                          % (html.escape(m.group(2).strip(), quote=True),
                             html.escape(m.group(1), quote=True))),
                      text)

        # [label](url) -- label may itself carry inline markup
        def _link(m):
            label = InlineParser().parse(html.unescape(m.group(1)))
            url = m.group(2).strip()
            if url.startswith(("http://", "https://", "mailto:")):
                return self.stash(
                    '<a href="%s" target="_blank" rel="noopener">%s</a>'
                    % (html.escape(url, quote=True), label))
            return self.stash('<a href="%s">%s</a>'
                              % (html.escape(url, quote=True), label))

        text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)",
                      _link, text)

        # bare URLs (markdown links are already stashed away)
        def _bare(m):
            url = m.group(0)
            # drop trailing punctuation that is not part of the URL
            while url and url[-1] in ".,;:!?":
                url = url[:-1]
            return self.stash(
                '<a href="%s" target="_blank" rel="noopener">%s</a>'
                % (html.escape(url, quote=True), html.escape(url)))

        text = re.sub(r"https?://[^\s<>\"')\]*]+", _bare, text)

        # **bold** then *italic* (asterisk form only, so snake_case
        # identifiers and _meta-style names are never mangled)
        text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)

        # Restore in reverse order: a fragment stashed later (e.g. a link)
        # can contain placeholders stashed earlier (e.g. inline code inside
        # the link label). Restoring highest-first exposes those inner
        # placeholders in the text before their own turn comes; ascending
        # order leaked them verbatim (found Dec 10, 2026: 213 leaked
        # placeholders in the issues-index links).
        for i in range(len(self.store) - 1, -1, -1):
            text = text.replace("\x00%d\x00" % i, self.store[i])
        return text


def inline(text):
    return InlineParser().parse(text)


# ---------------------------------------------------------------- blocks

def _split_row(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [cell.strip() for cell in line.split("|")]


def _is_separator(line):
    cells = _split_row(line)
    return bool(cells) and all(
        re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def _alignments(line):
    aligns = []
    for cell in _split_row(line):
        if cell.startswith(":") and cell.endswith(":"):
            aligns.append("center")
        elif cell.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


_LIST_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")


def _parse_list(lines, i):
    """Parse a (possibly nested) list starting at lines[i].

    Returns (list_node, next_index). list_node = {"ordered": bool,
    "items": [{"text": str, "children": [list_node, ...]}]}.
    Nested items are recognised by deeper indent; a blank line followed
    by another same-level item does not end the list."""
    first = _LIST_RE.match(lines[i])
    base_indent = len(first.group(1))
    ordered = bool(re.match(r"\d+[.)]", first.group(2)))
    node = {"ordered": ordered, "items": []}
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            # peek past blank lines: same-level item continues the list
            j = i
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines):
                m = _LIST_RE.match(lines[j])
                if m and len(m.group(1)) == base_indent:
                    i = j
                    continue
            break
        m = _LIST_RE.match(line)
        if not m:
            break
        indent = len(m.group(1))
        if indent < base_indent:
            break
        if indent == base_indent:
            node["items"].append({"text": m.group(3), "children": []})
            i += 1
            continue
        # deeper indent: nested list (or continuation) for the last item
        if indent > base_indent and node["items"]:
            if _LIST_RE.match(line):
                sub, i = _parse_list(lines, i)
                node["items"][-1]["children"].append(sub)
            else:
                node["items"][-1]["text"] += " " + line.strip()
                i += 1
            continue
        break
    return node, i


_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
_FENCE_RE = re.compile(r"^```(\w*)\s*$")
_RAW_HTML_RE = re.compile(r"^<[a-zA-Z][^>]*>")
_IMG_LINE_RE = re.compile(
    r"^!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)$")


def _starts_block(line, next_line=None):
    if not line.strip():
        return False
    if _HEADING_RE.match(line) or _FENCE_RE.match(line):
        return True
    if _RAW_HTML_RE.match(line.strip()):
        return True
    if line.strip() in ("---", "***"):
        return True
    if line.startswith(">"):
        return True
    if _LIST_RE.match(line):
        return True
    if line.strip().startswith("|") and next_line is not None \
            and _is_separator(next_line):
        return True
    return False


def parse_blocks(lines):
    """Split the guide body into block dicts."""
    blocks = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        m = _FENCE_RE.match(line)
        if m:
            lang = m.group(1)
            buf = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1  # closing fence
            blocks.append({"type": "code", "lang": lang,
                           "text": "\n".join(buf).rstrip("\n")})
            continue

        m = _HEADING_RE.match(line)
        if m:
            blocks.append({"type": "heading", "level": len(m.group(1)),
                           "text": m.group(2).strip()})
            i += 1
            continue

        if _RAW_HTML_RE.match(line.strip()):
            # raw HTML block (figures / videos): pass through verbatim.
            # Collect until the matching close tag, or a blank line.
            tag_m = re.match(r"^<\s*([a-zA-Z][a-zA-Z0-9]*)", line.strip())
            tag = tag_m.group(1).lower() if tag_m else None
            buf = [line.rstrip()]
            i += 1
            if tag and ("</%s>" % tag) not in buf[0]:
                while i < len(lines) and lines[i].strip():
                    buf.append(lines[i].rstrip())
                    if ("</%s>" % tag) in lines[i]:
                        i += 1
                        break
                    i += 1
            blocks.append({"type": "raw", "text": "\n".join(buf)})
            continue

        if line.strip() in ("---", "***"):
            blocks.append({"type": "hr"})
            i += 1
            continue

        if line.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(lines[i][1:].lstrip())
                i += 1
            blocks.append({"type": "quote", "lines": buf})
            continue

        if line.strip().startswith("|") and i + 1 < len(lines) \
                and _is_separator(lines[i + 1]):
            header = _split_row(line)
            aligns = _alignments(lines[i + 1])
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i]))
                i += 1
            blocks.append({"type": "table", "header": header,
                           "aligns": aligns, "rows": rows})
            continue

        if _LIST_RE.match(line):
            node, i = _parse_list(lines, i)
            blocks.append({"type": "list", "node": node})
            continue

        # paragraph: consecutive lines until a blank line or a new block
        buf = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip():
            nxt = lines[i + 1] if i + 1 < len(lines) else None
            if _starts_block(lines[i], nxt):
                break
            buf.append(lines[i].strip())
            i += 1
        blocks.append({"type": "para", "text": " ".join(buf)})
    return blocks


# ---------------------------------------------------------------- rendering

def render_list(node):
    tag = "ol" if node["ordered"] else "ul"
    out = ["<%s>" % tag]
    for item in node["items"]:
        inner = inline(item["text"])
        for child in item["children"]:
            inner += render_list(child)
        out.append("<li>%s</li>" % inner)
    out.append("</%s>" % tag)
    return "".join(out)


def render_block(block, headings):
    """Render one block to HTML. Headings are recorded (level, slug,
    plain text) for the TOC and chapter splitting."""
    t = block["type"]
    if t == "raw":
        return block["text"]
    if t == "figure":
        return ('<figure class="media"><img src="%s" alt="%s" loading="lazy">'
                '<figcaption>%s</figcaption></figure>'
                % (html.escape(block["src"], quote=True),
                   html.escape(block["alt"], quote=True),
                   inline(block["caption"])))
    if t == "para":
        return "<p>%s</p>" % inline(block["text"])
    if t == "hr":
        return "<hr>"
    if t == "code":
        cls = (' class="language-%s"' % block["lang"]) if block["lang"] else ""
        return "<pre><code%s>%s</code></pre>" % (
            cls, html.escape(block["text"]))
    if t == "quote":
        return "<blockquote><p>%s</p></blockquote>" % inline(
            " ".join(block["lines"]))
    if t == "list":
        return render_list(block["node"])
    if t == "table":
        th = "".join(
            '<th scope="col" style="text-align:%s">%s</th>' % (
                block["aligns"][k] if k < len(block["aligns"]) else "left",
                inline(cell))
            for k, cell in enumerate(block["header"]))
        rows = []
        for row in block["rows"]:
            tds = "".join(
                '<td style="text-align:%s">%s</td>' % (
                    block["aligns"][k]
                    if k < len(block["aligns"]) else "left",
                    inline(cell))
                for k, cell in enumerate(row))
            rows.append("<tr>%s</tr>" % tds)
        return ("<div class=\"table-wrap\"><table><thead><tr>%s</tr></thead>"
                "<tbody>%s</tbody></table></div>") % (th, "".join(rows))
    if t == "heading":
        slug = slugify(plain_text(block["text"]))
        base, n = slug, 2
        while slug in headings["used"]:
            slug = "%s-%d" % (base, n)
            n += 1
        headings["used"].add(slug)
        headings["list"].append({
            "level": block["level"], "slug": slug,
            "text": plain_text(block["text"])})
        return '<h%d id="%s">%s</h%d>' % (
            block["level"], slug, inline(block["text"]), block["level"])
    return ""


# ---------------------------------------------------------------- main

def main():
    src = GUIDE.read_text(encoding="utf-8")
    lines = src.splitlines()

    # --- title (# heading, line 1) and front-matter bold lines ---
    title = None
    front = {}
    body_start = 0
    for idx, line in enumerate(lines):
        m = _HEADING_RE.match(line)
        if m and len(m.group(1)) == 1:
            title = plain_text(m.group(2))
            body_start = idx + 1
            break
    fm_re = re.compile(r"^\*\*([^*:]+):\*\*\s*(.*)$")
    j = body_start
    while j < len(lines):
        line = lines[j]
        if not line.strip():
            j += 1
            continue
        m = fm_re.match(line)
        if m:
            front[m.group(1).strip()] = m.group(2).strip()
            j += 1
            continue
        break
    # skip the front-matter separator (---) and any blank lines
    while j < len(lines) and (not lines[j].strip() or lines[j].strip() == "---"):
        j += 1

    blocks = parse_blocks(lines[j:])

    # merge a lone-image paragraph with a following "*Figure: ...*"
    # caption paragraph into one figure block (caption -> <figcaption>)
    merged = []
    k = 0
    while k < len(blocks):
        b = blocks[k]
        if (b["type"] == "para"
                and _IMG_LINE_RE.match(b["text"].strip())
                and k + 1 < len(blocks)
                and blocks[k + 1]["type"] == "para"
                and blocks[k + 1]["text"].strip().startswith("*Figure:")):
            m = _IMG_LINE_RE.match(b["text"].strip())
            cap = blocks[k + 1]["text"].strip()
            if cap.startswith("*") and cap.endswith("*"):
                cap = cap[1:-1]
            merged.append({"type": "figure", "alt": m.group(1),
                           "src": m.group(2), "caption": cap})
            k += 2
            continue
        merged.append(b)
        k += 1
    blocks = merged

    headings = {"used": set(), "list": []}
    rendered = [render_block(b, headings) for b in blocks]

    # --- split rendered blocks into chapters at every ## heading ---
    chapters = []          # each: {"slug", "title", "html": [strings]}
    current = None
    for block, html_out in zip(blocks, rendered):
        if block["type"] == "heading" and block["level"] == 2:
            # find this heading's slug from the recorded list, in order
            current = {"html": [html_out]}
            chapters.append(current)
            continue
        if current is None:
            current = {"html": []}
            chapters.append(current)
        current["html"].append(html_out)

    # recover chapter slugs/titles from the heading list, in order
    h2s = [h for h in headings["list"] if h["level"] == 2]
    # chapters created above line up 1:1 with ## headings (plus a
    # possible leading intro chapter); align from the end
    n_h2 = len(h2s)
    chapter_objs = chapters[-n_h2:] if n_h2 else []
    for chap, h in zip(chapter_objs, h2s):
        chap["slug"] = h["slug"]
        chap["title"] = h["text"]

    # strip a stray <hr> at the very start/end of a chapter (the guide
    # puts a --- separator directly before most ## headings)
    for chap in chapters:
        while chap["html"] and chap["html"][0] == "<hr>":
            chap["html"].pop(0)
        while chap["html"] and chap["html"][-1] == "<hr>":
            chap["html"].pop()

    # --- prev/next navigation inside each chapter ---
    content_parts = []
    for k, chap in enumerate(chapters):
        if "slug" not in chap:
            # intro material before the first ## heading (none expected)
            content_parts.append(
                '<section class="chapter intro">%s</section>'
                % "".join(chap["html"]))
            continue
        nav = ['<nav class="chapter-nav" aria-label="Chapter navigation">']
        if k > 0 and "slug" in chapters[k - 1]:
            prev = chapters[k - 1]
            nav.append(
                '<a class="nav-prev" href="#%s">&larr; Previous: %s</a>'
                % (prev["slug"], html.escape(prev["title"])))
        else:
            nav.append('<span class="nav-prev nav-disabled"></span>')
        nav.append('<a class="nav-top" href="#top">Top</a>')
        if k + 1 < len(chapters) and "slug" in chapters[k + 1]:
            nxt = chapters[k + 1]
            nav.append(
                '<a class="nav-next" href="#%s">Next: %s &rarr;</a>'
                % (nxt["slug"], html.escape(nxt["title"])))
        else:
            nav.append('<span class="nav-next nav-disabled"></span>')
        nav.append("</nav>")
        content_parts.append(
            '<section class="chapter" aria-labelledby="%s">%s%s</section>'
            % (chap["slug"], "".join(chap["html"]), "".join(nav)))
    content_html = "\n".join(content_parts)

    # --- sidebar TOC: every ## as a chapter, every ### as a sub-section ---
    toc_items = []
    for h in headings["list"]:
        if h["level"] == 2:
            if toc_items:
                toc_items.append("</ul></li>")
            toc_items.append(
                '<li class="toc-chapter"><a href="#%s">%s</a><ul>'
                % (h["slug"], html.escape(h["text"])))
        elif h["level"] == 3 and toc_items:
            toc_items.append(
                '<li class="toc-section"><a href="#%s">%s</a></li>'
                % (h["slug"], html.escape(h["text"])))
    if toc_items:
        toc_items.append("</ul></li>")
    toc_html = '<ul class="toc-list">%s</ul>' % "".join(toc_items)

    # --- key links, extracted from the guide's own "Key links" list ---
    key_links = []
    for line in lines:
        m = re.match(r"^- ([^:]+):\s*(https?://\S+)", line)
        if m and ("Bootcamp" in m.group(1) or "fork" in m.group(1)
                  or "Live MCP" in m.group(1) or "Submission form" in m.group(1)
                  or "Live Claude demo" in m.group(1)):
            key_links.append((m.group(1).strip(), m.group(2).rstrip(")")))
    links_html = "".join(
        '<li><a href="%s" target="_blank" rel="noopener">%s</a></li>'
        % (html.escape(url, quote=True), html.escape(label))
        for label, url in key_links)

    meta_rows = "".join(
        '<div class="cover-meta-row"><dt>%s</dt><dd>%s</dd></div>'
        % (html.escape(k), inline(v))
        for k, v in front.items())

    guide_words = len(re.findall(r"\S+", src))
    n_chapters = len(h2s)
    n_sections = len([h for h in headings["list"] if h["level"] == 3])
    n_tables = sum(1 for b in blocks if b["type"] == "table")

    page = TEMPLATE
    page = page.replace("__TITLE__", html.escape(title or "Full Guide A–Z"))
    page = page.replace("__SUBTITLE__",
                        html.escape(front.get(
                            "Project",
                            "Pakistan's First FDE Hackathon")))
    page = page.replace("__AUTHOR__",
                        html.escape(front.get("Student", "Carlo")))
    page = page.replace("__META_ROWS__", meta_rows)
    page = page.replace("__KEY_LINKS__", links_html)
    page = page.replace("__TOC__", toc_html)
    page = page.replace("__CONTENT__", content_html)
    page = page.replace("__GUIDE_WORDS__", "{:,}".format(guide_words))
    page = page.replace("__CHAPTERS__", str(n_chapters))
    page = page.replace("__SECTIONS__", str(n_sections))
    page = page.replace("__TABLES__", str(n_tables))
    page = page.replace("__DATE__", date.today().isoformat())
    OUT.write_text(page, encoding="utf-8")

    print("Wrote %s (%d bytes)" % (OUT, OUT.stat().st_size))
    print("Guide words (wc): %d" % guide_words)
    print("Chapters (##): %d, sub-sections (###): %d, tables: %d"
          % (n_chapters, n_sections, n_tables))
    print("Key links extracted: %d" % len(key_links))
    for label, url in key_links:
        print("  - %s: %s" % (label, url))
    print("Headings recorded: %d (slugs unique: %s)"
          % (len(headings["list"]),
             len(headings["used"]) == len(headings["list"])))


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ — Full Guide A–Z</title>
<meta name="description" content="The complete A–Z guide to the FDE Hackathon Stockroom MCP project: what it is, every file and folder, steps 00 to 21, and the full build history.">
<link rel="stylesheet" href="style.css">
</head>
<body id="top">
<div class="progress" id="progress" aria-hidden="true"><span id="progress-fill"></span></div>

<button class="toc-toggle" id="toc-toggle" aria-expanded="false" aria-controls="sidebar">Contents</button>

<header class="cover">
  <p class="cover-kicker">__SUBTITLE__</p>
  <h1>__TITLE__</h1>
  <p class="cover-byline">By __AUTHOR__</p>
  <dl class="cover-meta">
__META_ROWS__
  </dl>
  <p class="cover-stats">__GUIDE_WORDS__ words &middot; __CHAPTERS__ chapters &middot; __SECTIONS__ sections &middot; __TABLES__ tables</p>
  <nav class="cover-links" aria-label="Key links">
    <ul>
__KEY_LINKS__
    </ul>
  </nav>
</header>

<div class="layout">
  <aside class="sidebar" id="sidebar" aria-label="Table of contents">
    <div class="sidebar-inner">
      <label class="search-label" for="toc-search">Search this book</label>
      <input type="search" id="toc-search" placeholder="Type to filter, Enter to jump&hellip;" autocomplete="off">
      <p class="search-hint" id="search-hint"></p>
      <nav class="toc" aria-label="Chapters">
__TOC__
      </nav>
    </div>
  </aside>

  <main class="content">
__CONTENT__
    <footer class="book-footer">
      <p>Built from <code>FULL-GUIDE-A-TO-Z.md</code> — the complete A&ndash;Z guide to the
      FDE Hackathon Stockroom MCP project, written December 9, 2026. This is a static,
      dependency-free site: no external fonts, scripts, or trackers. Generated __DATE__.</p>
    </footer>
  </main>
</div>

<script src="book.js"></script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
