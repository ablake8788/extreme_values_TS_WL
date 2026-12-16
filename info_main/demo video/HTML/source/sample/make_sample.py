"""Turn the sample Word report into the HTML shown on the demo's Sample report tab.
Needs pandoc and beautifulsoup4 (developer step only; the result report.html is kept in source/sample/).
  python make_sample.py
"""
import re
import subprocess
from pathlib import Path

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
DOCX = HERE / "Analytics_TS_WL_Summary_La-Z-Boy_sample.docx"
RATING = {"below": "b-bad", "action needed": "b-bad", "close": "b-warn", "needs attention": "b-warn",
          "meets": "b-ok", "above": "b-ok", "good": "b-ok"}

html = subprocess.run(["pandoc", str(DOCX), "-t", "html", "--wrap=none"], capture_output=True, text=True, check=True).stdout
soup = BeautifulSoup(html, "html.parser")

# cover: everything before the first heading
cover = soup.new_tag("div", attrs={"class": "rep-cover"})
first_h = soup.find("h1")
for el in list(first_h.find_previous_siblings())[::-1]:
    cover.append(el.extract())
ps = cover.find_all("p")
ps[0]["class"] = "rep-brand"; ps[1]["class"] = "rep-title"; ps[2]["class"] = "rep-sub"; ps[3]["class"] = "rep-desc"
meta = soup.new_tag("dl", attrs={"class": "rep-meta"})
for p in ps[4:]:
    b = p.find("strong")
    if b:
        k = b.get_text().rstrip(":"); b.extract()
        dt = soup.new_tag("dt"); dt.string = k; dd = soup.new_tag("dd"); dd.string = p.get_text().strip()
        meta.append(dt); meta.append(dd); p.extract()
cover.append(meta)
first_h.insert_before(cover)

# executive summary table -> tiles
t = first_h.find_next("table")
cells = [c.get_text(" ", strip=True) for c in t.find_all(["th", "td"])]
vals, labs = cells[0:3] + cells[6:9], cells[3:6] + cells[9:12]
grid = soup.new_tag("div", attrs={"class": "exec"})
for i, (v, l) in enumerate(zip(vals, labs)):
    d = soup.new_tag("div", attrs={"class": "rate" if i == 0 else ("save" if i == 1 else "")})
    b = soup.new_tag("b"); b.string = v; s = soup.new_tag("small"); s.string = l
    d.append(b); d.append(s); grid.append(d)
t.replace_with(grid)

for tb in soup.find_all("table"):
    tb["class"] = "t rep-t"
    for cg in tb.find_all("colgroup"):
        cg.decompose()
    for td in tb.find_all("td"):
        txt = td.get_text(strip=True).lower()
        if txt in RATING:
            td.clear(); sp = soup.new_tag("span", attrs={"class": f"badge {RATING[txt]}"}); sp.string = txt.capitalize(); td.append(sp)
for img in soup.find_all("img"):
    img.attrs = {"src": "./sample/chart.png", "alt": "Estimated cost and savings a year by analysis", "class": "rep-img"}
for h in soup.find_all("h1"):
    h.name = "h3"; h["class"] = "rep-h"
for p in soup.find_all("p"):
    if p.find_parent("div", class_="rep-cover"):
        continue
    if p.find("strong") and len(p.get_text(strip=True)) < 60 and p.get_text(strip=True) == p.find("strong").get_text(strip=True):
        p.name = "h4"; p["class"] = "rep-h4"; p.string = p.get_text(strip=True)

out = str(soup)
out = re.sub(r"\n{2,}", "\n", out)
(HERE / "report.html").write_text(out, encoding="utf-8")
print("report.html", len(out), "chars")
