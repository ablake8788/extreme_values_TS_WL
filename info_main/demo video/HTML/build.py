"""Rebuild index.html and Titanium_Analytics_TS_WL_Deploy.zip from the editable files in source/.
Run with Python 3.9+ (standard library only, no network):   python build.py
"""
import re
from base64 import b64encode
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "source"
DEPLOY = ROOT / "Titanium_Analytics_TS_WL_Deploy.zip"


def read(name):
    return (SRC / name).read_text(encoding="utf-8")


def build():
    html = read("index.html")
    font = "data:font/woff2;base64," + b64encode((SRC / "inter.woff2").read_bytes()).decode()
    css = read("styles.css").replace('url("./inter.woff2")', f'url("{font}")')
    html = html.replace('<link rel="stylesheet" href="./styles.css">', "<style>\n" + css + "\n</style>")
    icon = "data:image/svg+xml;base64," + b64encode((SRC / "mark.svg").read_bytes()).decode()
    html = html.replace('href="./mark.svg"', f'href="{icon}"')
    sample = SRC / "sample"
    report = (sample / "report.html").read_text(encoding="utf-8")
    report = report.replace("./sample/chart.png", "data:image/png;base64," + b64encode((sample / "chart.png").read_bytes()).decode())
    html = html.replace("<!--SAMPLE-->", report)
    docx = sample / "Analytics_TS_WL_Summary_La-Z-Boy_sample.docx"
    html = html.replace('href="./sample/' + docx.name + '"', 'href="data:application/vnd.openxmlformats-officedocument.wordprocessingml.document;base64,'
                        + b64encode(docx.read_bytes()).decode() + '"')
    js = "\n".join(read(n) for n in ("model.js", "illus.js", "app.js"))
    assert "</script" not in js
    html = re.sub(r'<script src="\./model\.js"></script>\s*<script src="\./illus\.js"></script>\s*<script src="\./app\.js"></script>',
                  lambda m: "<script>\n" + js + "\n</script>", html)
    csp = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
           "script-src 'unsafe-inline'; font-src data:; img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'\">")
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n  ' + csp, 1)
    html = html.replace("</head>", '<script type="text/plain" id="inter-license">\n' + read("OFL.txt") + "\n</script>\n</head>")
    assert 'src="./' not in html and 'href="./' not in html, "a ./ link is left"
    return html


def save(html):
    data = html.encode("utf-8")
    tmp = DEPLOY.with_suffix(".tmp")
    item = ZipInfo("index.html", (2026, 12, 16, 0, 0, 0))
    item.create_system = 3
    item.external_attr = 0o100644 << 16
    with ZipFile(tmp, "w") as z:
        z.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(tmp) as z:
        if z.testzip() or z.read("index.html") != data:
            raise RuntimeError("ZIP check failed")
    (ROOT / "index.html").write_bytes(data)
    tmp.replace(DEPLOY)
    print(f"Rebuilt index.html ({len(data) / 1024:.0f} KB) and {DEPLOY.name}")


if __name__ == "__main__":
    save(build())
