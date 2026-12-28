"""The "References" section at the end of every report: how the report was built, the methods and
techniques it used, and credible sources for each of them.

    add_to_docx(blob) -> bytes     Word: a "References" section after everything else
    add_to_xlsx(blob) -> bytes     Excel: a "References" sheet at the end (added inside the file, so even a
                                   workbook with 100,000 data rows is not loaded and saved again)
    build(text) -> dict            {"built": [...], "methods": [...], "sources": [...]} for a report's text

Which methods a report used is read from the report itself: each entry of METHODS has the words that
appear in a report that uses it (e.g. "Bollinger", "Mann-Kendall", "ASHRAE Guideline 14"). So the list
always matches what the report shows, for every report type, without each report naming them.
Called for every Word and Excel file the app makes (services/branding.brand_file). Never fails a report.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

TITLE = "References"

# ------------------------------------------------------------------ sources (credible, citable)
SOURCES = {
    "nist": "NIST/SEMATECH (2012). e-Handbook of Statistical Methods. National Institute of Standards and Technology. "
            "https://www.itl.nist.gov/div898/handbook/",
    "bollinger": "Bollinger, J. (2001). Bollinger on Bollinger Bands. New York: McGraw-Hill.",
    "roberts": "Roberts, S. W. (1959). Control chart tests based on geometric moving averages. Technometrics, 1(3), 239-250.",
    "montgomery": "Montgomery, D. C. (2019). Introduction to Statistical Quality Control (8th ed.). Hoboken, NJ: Wiley.",
    "iglewicz": "Iglewicz, B., & Hoaglin, D. C. (1993). How to Detect and Handle Outliers. ASQC Basic References in "
                "Quality Control, Vol. 16. Milwaukee, WI: ASQC Quality Press.",
    "tukey": "Tukey, J. W. (1977). Exploratory Data Analysis. Reading, MA: Addison-Wesley.",
    "western": "Western Electric Company (1956). Statistical Quality Control Handbook. Indianapolis, IN: Western Electric Co.",
    "mann": "Mann, H. B. (1945). Nonparametric tests against trend. Econometrica, 13(3), 245-259.",
    "kendall": "Kendall, M. G. (1975). Rank Correlation Methods (4th ed.). London: Charles Griffin.",
    "theil": "Theil, H. (1950). A rank-invariant method of linear and polynomial regression analysis. Proceedings of the "
             "Koninklijke Nederlandse Akademie van Wetenschappen, 53, 386-392, 521-525, 1397-1412.",
    "sen": "Sen, P. K. (1968). Estimates of the regression coefficient based on Kendall's tau. Journal of the American "
           "Statistical Association, 63(324), 1379-1389.",
    "winters": "Winters, P. R. (1960). Forecasting sales by exponentially weighted moving averages. Management Science, "
               "6(3), 324-342.",
    "hyndman": "Hyndman, R. J., & Athanasopoulos, G. (2021). Forecasting: Principles and Practice (3rd ed.). Melbourne: "
               "OTexts. https://otexts.com/fpp3/",
    "liu": "Liu, F. T., Ting, K. M., & Zhou, Z.-H. (2008). Isolation Forest. Proceedings of the 8th IEEE International "
           "Conference on Data Mining (ICDM), 413-422.",
    "ashrae_fund": "ASHRAE (2021). ASHRAE Handbook - Fundamentals, Chapter 14: Climatic Design Information. Peachtree "
                   "Corners, GA: ASHRAE.",
    "kissock": "Kissock, J. K., Haberl, J. S., & Claridge, D. E. (2003). Inverse Modeling Toolkit: Numerical algorithms "
               "(ASHRAE RP-1050). ASHRAE Transactions, 109(2), 425-434.",
    "g14": "ASHRAE (2014). Guideline 14-2014: Measurement of Energy, Demand, and Water Savings. Atlanta, GA: ASHRAE.",
    "ipmvp": "Efficiency Valuation Organization (2022). International Performance Measurement and Verification Protocol "
             "(IPMVP) Core Concepts. https://evo-world.org",
    "reddy": "Reddy, T. A., & Claridge, D. E. (2000). Uncertainty of \"measured\" energy savings from statistical baseline "
             "models. HVAC&R Research, 6(1), 3-20.",
    "katipamula": "Katipamula, S., & Brambley, M. R. (2005). Methods for fault detection, diagnostics, and prognostics for "
                  "building systems - a review, Part I. HVAC&R Research, 11(1), 3-25.",
    "house": "House, J. M., Vaezi-Nejad, H., & Whitcomb, J. M. (2001). An expert rule set for fault detection in "
             "air-handling units. ASHRAE Transactions, 107(1), 858-871.",
    "ashrae55": "ASHRAE (2020). ANSI/ASHRAE Standard 55-2020: Thermal Environmental Conditions for Human Occupancy. "
                "Peachtree Corners, GA: ASHRAE.",
    "eia": "U.S. Energy Information Administration. Electric Power Monthly - average price of electricity to ultimate "
           "customers by end-use sector. https://www.eia.gov/electricity/monthly/",
    "epa_leak": "U.S. Environmental Protection Agency, WaterSense. Fix a Leak Week. https://www.epa.gov/watersense/fix-leak-week",
    "abi": "FinTech Global (2026, September 18). Smart buildings could cut Britain's GBP 1.8m daily water bill (Association of "
           "British Insurers and Aviva escape-of-water claim figures). https://fintech.global/2026/09/18/"
           "smart-buildings-could-cut-britains-1-8m-daily-water-bill/",
    "fips": "National Institute of Standards and Technology (2015). FIPS PUB 180-4: Secure Hash Standard (SHS). "
            "https://doi.org/10.6028/NIST.FIPS.180-4",
    "openai": "OpenAI. API documentation - text generation models. https://platform.openai.com/docs",
    "numpy": "Harris, C. R., et al. (2020). Array programming with NumPy. Nature, 585, 357-362. "
             "https://doi.org/10.1038/s41586-020-2649-2",
    "pandas": "McKinney, W. (2010). Data structures for statistical computing in Python. Proceedings of the 9th Python in "
              "Science Conference, 56-61. https://doi.org/10.25080/Majora-92bf1922-00a",
    "matplotlib": "Hunter, J. D. (2007). Matplotlib: A 2D graphics environment. Computing in Science & Engineering, 9(3), "
                  "90-95. https://doi.org/10.1109/MCSE.2007.55",
}

# ------------------------------------------------------------------ methods: (words in the report, what was done, sources)
METHODS = [
    (r"bollinger", "Extreme readings: rolling mean plus or minus K standard deviations over a moving window "
     "(Bollinger bands); a reading outside the band is extreme.", ["bollinger", "nist"]),
    (r"\bEWMA\b|exponentially weighted", "Exponentially weighted moving average (EWMA) baseline and limits.",
     ["roberts", "montgomery"]),
    (r"\bMAD\b|median absolute deviation|modified z", "Robust limits from the median and the median absolute deviation (MAD).",
     ["iglewicz"]),
    (r"\bIQR\b|interquartile|percentile", "Percentile / interquartile-range (IQR, Tukey fences) limits.", ["tukey", "nist"]),
    (r"\bz[- ]?score|\bROC\b|rate of change|K_E|\bKe\b", "Standardized scores (z-scores) of the readings and of their rate of "
     "change (ROC) against a rolling baseline.", ["nist", "montgomery"]),
    (r"persisten|confirmed|materiali[sz]ed shift", "Persistence and shift rules: a run of consecutive readings beyond a lower "
     "limit confirms a sustained change (control-chart run rules).", ["western", "montgomery"]),
    (r"mann.?kendall", "Mann-Kendall test for a monotonic trend.", ["mann", "kendall"]),
    (r"theil|sen'?s slope", "Theil-Sen estimator of the trend slope (median of pairwise slopes).", ["theil", "sen"]),
    (r"holt|winters|seasonal smoothing|forecast", "Forecasts: additive Holt-Winters seasonal smoothing blended with same-hour "
     "and same-weekday methods, weighted by recent accuracy.", ["winters", "hyndman"]),
    (r"isolation forest|ai anomaly|anomaly score", "AI anomaly score: an Isolation Forest on features scaled per sensor; the "
     "share of short random splits that isolate a reading.", ["liu"]),
    (r"outside temperature|outside temp", "Comparison with the outside temperature (difference and correlation per sensor).",
     ["nist"]),
    (r"degree.?day|weather.?adjust|\bCDD\b|\bHDD\b", "Weather adjustment with cooling and heating degree days (base 65 F / "
     "18.3 C) in a regression baseline.", ["ashrae_fund", "kissock"]),
    (r"guideline 14|ipmvp|verified savings|cv\(rmse\)|nmbe", "Measurement and verification of savings: baseline fitted on the "
     "days before a fix, avoided amount = adjusted baseline - actual; CV(RMSE), NMBE and the 90% fractional savings "
     "uncertainty.", ["g14", "ipmvp", "reddy"]),
    (r"fault diagnosis|short cycling|setback|frozen|probable cause", "Rule-based fault detection and diagnosis (FDD) of HVAC "
     "equipment from the readings, with a confidence for each fault.", ["katipamula", "house"]),
    (r"comfort band|occupied hours", "Comfort band in occupied hours (thermal comfort).", ["ashrae55"]),
    (r"\$/kwh|equipment kw|energy price|cost of|costs? and savings|cost per|yearly cost|savings", "Costs: hours or minutes "
     "affected x the rates in Cost and savings (equipment kW, energy price, waste share; leak flow, water price, cost per "
     "incident) - estimates from the user's rates.", ["eia", "epa_leak"]),
    (r"leak.?risk|water.?risk|escape.of.water|insurer|insured", "Leak-risk score per building from measured incidents, duration, repeat "
     "leakers, response and coverage; insured loss avoided is an estimate from a configurable claim cost.", ["abi", "epa_leak"]),
    (r"sha-?256", "Data integrity: SHA-256 fingerprints of the source file and the incident log.", ["fips"]),
    (r"written by openai|\bgpt-\d", "Written text: an OpenAI language model wrote from the computed figures only; sentences with numbers "
     "not in the figures were removed.", ["openai"]),
]
ALWAYS = ["numpy", "pandas", "matplotlib"]


def _build_no() -> str:
    try:
        p = Path(__file__).resolve().parent.parent / "static" / "build_info.json"
        b = json.loads(p.read_text(encoding="utf-8-sig"))
        return f"build {b.get('build')} ({b.get('version')})"
    except (OSError, ValueError):
        return ""


def build(text: str) -> dict:
    found, keys = [], []
    for pat, what, refs in METHODS:
        if re.search(pat, text or "", re.I):
            found.append((what, refs))
            for r in refs:
                if r not in keys:
                    keys.append(r)
    for r in ALWAYS:
        if r not in keys:
            keys.append(r)
    num = {k: i + 1 for i, k in enumerate(keys)}
    methods = [f"{what} [{', '.join(str(num[r]) for r in refs)}]" for what, refs in found]
    built = [
        f"Made by Titanium Analytics{(' ' + _build_no()) if _build_no() else ''} from the readings and settings chosen in "
        "the app. Every figure, table and chart is computed by the app's code from those readings; nothing is typed in by hand.",
        "Statistics, charts and files: Python with NumPy, pandas and Matplotlib; Word and Excel files with python-docx and "
        f"openpyxl [{num['numpy']}, {num['pandas']}, {num['matplotlib']}].",
        "Estimates (costs, savings, loss avoided) depend on the rates and assumptions stated in the report; measured values "
        "come from the sensors.",
    ]
    return {"built": built, "methods": methods, "sources": [f"[{num[k]}] {SOURCES[k]}" for k in keys]}


def markdown(text: str) -> list:
    """The section as Markdown lines, for reports shown on the page (the Generated report)."""
    r = build(text)
    out = ["", "---", "", f"## {TITLE}", "", "### How this report was built", ""]
    out += [f"- {x}" for x in r["built"]]
    if r["methods"]:
        out += ["", "### Methods and techniques used", ""] + [f"- {x}" for x in r["methods"]]
    out += ["", "### Sources", ""] + [f"- {x}" for x in r["sources"]]
    return out


# ------------------------------------------------------------------ Word
def _docx_text(doc) -> str:
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows[:40]:
            parts += [c.text for c in row.cells[:8]]
    return "\n".join(parts)


def add_to_docx(blob: bytes) -> bytes:
    from docx import Document
    from docx.shared import Pt
    doc = Document(io.BytesIO(blob))
    texts = [p.text.strip() for p in doc.paragraphs]
    if TITLE in texts and "How this report was built" in texts[texts.index(TITLE):]:
        return blob                                       # already there (e.g. from the report's own text)
    r = build(_docx_text(doc))
    doc.add_heading(TITLE, level=1)

    def para(text, bold=None, size=10, style=None):
        try:
            p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
        except KeyError:
            p = doc.add_paragraph()
            text = "- " + text
        run = p.add_run(text)
        run.font.size = Pt(size)
        if bold:
            run.bold = True
        return p

    para("How this report was built", bold=True, size=11)
    for line in r["built"]:
        para(line, style="List Bullet")
    if r["methods"]:
        para("Methods and techniques used", bold=True, size=11)
        for line in r["methods"]:
            para(line, style="List Bullet")
    para("Sources", bold=True, size=11)
    for line in r["sources"]:
        p = para(line, size=9)
        p.paragraph_format.left_indent = Pt(18)
        p.paragraph_format.first_line_indent = Pt(-18)
        p.paragraph_format.space_after = Pt(3)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ------------------------------------------------------------------ Excel (sheet added inside the .xlsx)
def _xlsx_text(z: zipfile.ZipFile) -> str:
    parts = []
    for n in z.namelist():
        if n == "xl/sharedStrings.xml" or (n.startswith("xl/worksheets/sheet") and n.endswith(".xml") and
                                            z.getinfo(n).file_size < 3_000_000):
            parts.append(re.sub(r"<[^>]+>", " ", z.read(n).decode("utf-8", "ignore")))
    return " ".join(parts)


def add_to_xlsx(blob: bytes) -> bytes:
    zin = zipfile.ZipFile(io.BytesIO(blob))
    names = zin.namelist()
    wb_xml = zin.read("xl/workbook.xml").decode("utf-8")
    if f'name="{TITLE}"' in wb_xml:
        return blob
    r = build(_xlsx_text(zin))
    rows = [("References", "")]
    rows += [("How this report was built", x) for x in r["built"]]
    rows += [("Method / technique", x) for x in r["methods"]]
    rows += [("Source", x) for x in r["sources"]]
    nums = [int(m) for m in re.findall(r"xl/worksheets/sheet(\d+)\.xml", " ".join(names))]
    k = (max(nums) if nums else 0) + 1
    sheet_path = f"xl/worksheets/sheet{k}.xml"

    def cell(ref, text):
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'
    body = "".join(f'<row r="{i}">{cell(f"A{i}", a)}{cell(f"B{i}", b) if b else ""}</row>'
                   for i, (a, b) in enumerate(rows, 1))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<cols><col min="1" max="1" width="28" customWidth="1"/><col min="2" max="2" width="140" customWidth="1"/></cols>'
             f'<sheetData>{body}</sheetData></worksheet>')
    rels_xml = zin.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    rids = [int(x) for x in re.findall(r'Id="rId(\d+)"', rels_xml)]
    rid = f"rId{(max(rids) if rids else 0) + 1}"
    rels_xml = rels_xml.replace("</Relationships>",
                                f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                                f'relationships/worksheet" Target="worksheets/sheet{k}.xml"/></Relationships>')
    ids = [int(x) for x in re.findall(r'sheetId="(\d+)"', wb_xml)]
    sid = (max(ids) if ids else 0) + 1
    wb_xml = wb_xml.replace("</sheets>", f'<sheet xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
                                         f'relationships" name="{TITLE}" sheetId="{sid}" r:id="{rid}"/></sheets>', 1)
    ct = zin.read("[Content_Types].xml").decode("utf-8")
    ct = ct.replace("</Types>", f'<Override PartName="/{sheet_path}" ContentType="application/vnd.openxmlformats-'
                                f'officedocument.spreadsheetml.worksheet+xml"/></Types>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/workbook.xml":
                data = wb_xml.encode("utf-8")
            elif item.filename == "xl/_rels/workbook.xml.rels":
                data = rels_xml.encode("utf-8")
            elif item.filename == "[Content_Types].xml":
                data = ct.encode("utf-8")
            zout.writestr(item, data)
        zout.writestr(sheet_path, sheet)
    return out.getvalue()
