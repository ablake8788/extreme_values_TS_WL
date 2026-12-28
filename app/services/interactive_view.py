"""Interactive view of any Word report: one self-contained HTML page (no internet, no app needed) with
the report's interactive charts on top and the whole report below (headings, text, lists, tables and
pictures, taken from the .docx itself).

    attach(token, charts)            keep the charts of a stored report (<token>.view.json next to it)
    charts_for(token) -> list        the charts kept for it ([] when none)
    render(token, name, blob) -> str the HTML page

charts: [{"type": "ridge", "data": ridge_data.build(...)}                         3D ridges per sensor
         {"type": "line",  "spec": {title, x, series: [{name, color, values, dash}], marker, unit}}
         {"type": "bar",   "spec": {title, items: [{label, value, color, note}], unit}}]

Served by GET /api/ai-report/view/<token> (open in the browser) and ?download=1 (save the .html file).
"""
from __future__ import annotations

import base64
import html
import json
from datetime import datetime
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static" / "js"


# ------------------------------------------------------------------ charts kept next to a report
def _dir() -> Path:
    from app.routes.ai_report import _report_dir
    return _report_dir()


def attach(token: str, charts: list | None) -> None:
    charts = [c for c in (charts or []) if c and (c.get("data") or c.get("spec"))]
    if not token or not charts:
        return
    try:
        (_dir() / f"{token}.view.json").write_text(json.dumps(charts, default=str), encoding="utf-8")
    except OSError:
        pass


def charts_for(token: str) -> list:
    try:
        return json.loads((_dir() / f"{token}.view.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def ridge_chart(ridge: dict | None, title: str = "") -> dict | None:
    return {"type": "ridge", "title": title, "data": ridge} if ridge and ridge.get("lanes") else None


def ridge_from_payload(data: dict) -> dict | None:
    """The 3D ridges from the analysis payload (readings only, no extreme flags) - for reports made
    without the analysis table. None when the file cannot be read."""
    try:
        from app.modules import common
        from app.services.ridge_data import from_loaded
        return ridge_chart(from_loaded(common.load(data)))
    except Exception:  # noqa: BLE001 - the view still shows the report
        return None


# ------------------------------------------------------------------ Word -> HTML
def _runs_html(p) -> str:
    out = []
    for r in p.runs:
        t = html.escape(r.text or "")
        if not t:
            continue
        if r.bold:
            t = f"<b>{t}</b>"
        if r.italic:
            t = f"<i>{t}</i>"
        out.append(t)
    return "".join(out) or html.escape(p.text or "")


def _images(p, doc) -> list:
    out = []
    for blip in p._p.xpath(".//a:blip"):
        rid = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
        part = doc.part.related_parts.get(rid) if rid else None
        if part is None:
            continue
        ct = getattr(part, "content_type", "image/png")
        out.append(f'<img alt="" src="data:{ct};base64,{base64.b64encode(part.blob).decode()}">')
    return out


def docx_body(blob: bytes) -> str:
    import io
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    doc = Document(io.BytesIO(blob))
    parts, in_list = [], False
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            style = (p.style.name if p.style is not None else "") or ""
            imgs = _images(p, doc)
            text = _runs_html(p)
            is_list = "List" in style
            if in_list and not is_list:
                parts.append("</ul>")
                in_list = False
            if imgs:
                parts.append(f'<figure>{"".join(imgs)}</figure>')
            if not text.strip():
                continue
            if style == "Title":
                parts.append(f"<h1>{text}</h1>")
            elif style.startswith("Heading"):
                lvl = "".join(ch for ch in style if ch.isdigit()) or "1"
                lvl = str(min(4, int(lvl) + 1))
                parts.append(f"<h{lvl}>{text}</h{lvl}>")
            elif is_list:
                if not in_list:
                    parts.append("<ul>")
                    in_list = True
                parts.append(f"<li>{text}</li>")
            else:
                parts.append(f"<p>{text}</p>")
        elif tag == "tbl":
            if in_list:
                parts.append("</ul>")
                in_list = False
            t = Table(child, doc)
            rows = []
            for k, row in enumerate(t.rows):
                cells, seen = [], set()
                for c in row.cells:
                    if id(c._tc) in seen:            # merged cells repeat
                        continue
                    seen.add(id(c._tc))
                    txt = "<br>".join(html.escape(pp.text) for pp in c.paragraphs if pp.text.strip())
                    imgs = "".join(img for pp in c.paragraphs for img in _images(pp, doc))
                    cells.append(f"<{'th' if k == 0 else 'td'}>{txt}{imgs}</{'th' if k == 0 else 'td'}>")
                rows.append("<tr>" + "".join(cells) + "</tr>")
            parts.append('<div class="tw"><table>' + "".join(rows) + "</table></div>")
    if in_list:
        parts.append("</ul>")
    return "\n".join(parts)


# ------------------------------------------------------------------ page
CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #f4f6fa; color: #1f2a33; font: 14px/1.55 "Segoe UI", system-ui, -apple-system, Arial, sans-serif; }
header.top { background: linear-gradient(135deg, #ffffff 0%, #eef3fb 100%); border-bottom: 1px solid #dfe6ef; padding: 18px 28px; display: flex;
  justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }
header.top .brand { font-weight: 800; color: #1f3a5f; letter-spacing: .02em; font-size: 13px; text-transform: uppercase; }
header.top h1 { margin: 2px 0 0; font-size: 22px; }
header.top .meta { color: #5d6975; font-size: 12.5px; }
header.top a.dl { background: #1f3a5f; color: #fff; text-decoration: none; padding: 8px 14px; border-radius: 8px; font-weight: 600; font-size: 13px; }
main { max-width: 1180px; margin: 0 auto; padding: 18px 24px 40px; }
section.charts { margin-bottom: 22px; } section.charts > h2 { font-size: 17px; margin: 6px 0 10px; }
.chart { margin: 0 0 16px; }
article { background: #fff; border: 1px solid #dfe6ef; border-radius: 14px; padding: 18px 26px; }
article h1 { font-size: 22px; } article h2 { font-size: 19px; margin-top: 26px; color: #1f3a5f; } article h3 { font-size: 16px; } article h4 { font-size: 14.5px; }
article figure { margin: 12px 0; } article img { max-width: 100%; height: auto; border-radius: 8px; border: 1px solid #e3e8ef; }
.tw { overflow-x: auto; margin: 10px 0; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th { background: #f3f5f7; text-align: left; font-weight: 600; color: #3a4753; }
th, td { border-bottom: 1px solid #e8edf3; padding: 6px 8px; vertical-align: top; }
footer { text-align: center; color: #7b8794; font-size: 12px; margin-top: 18px; }
.vc-card { background: linear-gradient(135deg,#ffffff 0%,#f4f7fc 100%); border: 1px solid #dfe6ef; border-radius: 16px; padding: 14px 16px; }
.vc-title { font-weight: 800; font-size: 16px; margin: 0; } .vc-sub { color: #5d6975; font-size: 12.5px; margin: 2px 0 6px; }
.vc-legend { display: flex; flex-wrap: wrap; gap: 4px 10px; margin: 4px 0 6px; }
.vc-legend button { background: none; border: none; cursor: pointer; font: 600 12px/1.3 inherit; color: #1f2a33; display: inline-flex; gap: 6px; align-items: center; padding: 2px 4px; }
.vc-legend button.off { opacity: .35; text-decoration: line-through; } .vc-legend i, .vc-tip i { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.vc-ax { font-size: 11px; fill: #7b8794; }
.vc-tip { position: absolute; pointer-events: none; background: rgba(255,255,255,.97); border: 1px solid #d5dbe1; border-radius: 9px;
  box-shadow: 0 6px 18px rgba(31,42,51,.14); padding: 8px 10px; font-size: 12px; min-width: 170px; }
.vc-tip div { display: flex; justify-content: space-between; gap: 10px; white-space: nowrap; }
.vc-bar { display: grid; grid-template-columns: minmax(120px, 28%) 1fr 90px; gap: 10px; align-items: center; padding: 4px 0; font-size: 13px; }
.vc-bar .tr { background: #eef2f7; border-radius: 6px; height: 14px; overflow: hidden; } .vc-bar .fl { display: block; height: 100%; border-radius: 6px; }
.vc-bar .vl { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; } .vc-bar .nt { grid-column: 2 / 4; color: #7b8794; font-size: 11.5px; margin-top: -4px; }
.vc-bar:hover .lb { color: #0b5cad; }
@media print { header.top a.dl { display: none; } body { background: #fff; } article { border: none; padding: 0; } }
"""


def render(token: str, name: str, blob: bytes, charts: list | None = None) -> str:
    charts = charts if charts is not None else charts_for(token)
    title = Path(name).stem.replace("_", " ")
    body = docx_body(blob)
    ridge_js = (STATIC / "ridge3d.js").read_text(encoding="utf-8")
    view_js = (STATIC / "view_charts.js").read_text(encoding="utf-8")
    blocks, mounts = [], []
    for k, c in enumerate(charts):
        blocks.append(f'<div class="chart" id="c{k}"></div>')
        if c.get("type") == "ridge":
            mounts.append(f"TAL_ridge3d.mount(document.getElementById('c{k}'), CH[{k}].data, {json.dumps(Path(name).stem)});")
        elif c.get("type") in ("line", "bar"):
            mounts.append(f"TAL_viewCharts.{c['type']}(document.getElementById('c{k}'), CH[{k}].spec);")
    data = json.dumps(charts, default=str).replace("</", "<\\/")
    charts_html = (f'<section class="charts"><h2>Interactive charts</h2>{"".join(blocks)}</section>' if blocks else "")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} - interactive</title><style>{CSS}</style></head>
<body>
<header class="top"><div><div class="brand">Titanium Analytics</div><h1>{html.escape(title)}</h1>
<div class="meta">Interactive view of {html.escape(name)} · made {stamp} · works offline in any browser</div></div>
<a class="dl" href="?download=1" id="dlLink">Save this page (.html)</a></header>
<main>{charts_html}<article>{body}</article>
<footer>© 2026 Titanium Analytics. Copyright protected. All rights reserved.</footer></main>
<script>window.TAL_STANDALONE = true; var CH = {data};
if (location.protocol === 'file:') {{ var d = document.getElementById('dlLink'); if (d) d.remove(); }}</script>
<script>{ridge_js}</script>
<script>{view_js}</script>
<script>{" ".join(mounts)}</script>
</body></html>"""


def attach_reports(reports: list, charts: list | None) -> None:
    """attach() for every Word file in a route's "reports" answer."""
    charts = [c for c in (charts or []) if c]
    if not charts:
        return
    for r in reports or []:
        if str(r.get("filename", "")).lower().endswith(".docx") and r.get("token"):
            attach(r["token"], charts)


def ridge_from_table(table, extras=None, keep=None, value_label: str = "Value", title: str = "") -> dict | None:
    try:
        from app.services.ridge_data import build
        return ridge_chart(build(table, extras, keep, value_label), title)
    except Exception:  # noqa: BLE001
        return None
