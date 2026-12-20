Titanium Analytics   |   Extreme & Change Analytics Lab TS & WL
Interactive demonstration and presentation video — Corporate branding update
December 19, 2026
==================================================================

Install this update into the existing project
-------------------------------------------
IMPORTANT: Make a backup of the existing project before merging. Extract this
ZIP to the parent HTML folder (the folder containing build.py and source/), not
inside source/. Allow replacement of the files included in this update. Keep all
other existing files; do not delete the original source/film/ or source/test.mjs.

Windows project folder:
C:\Users\ablak\MorrisAutoGroup Dropbox\Alexander Blake\MorrisUniversalAutoGroup\ara\ara\Ange\projects\ara\Titanium Intelligent Solution\Titanium Analytics\working\extreme_values_TS_WL\info_main\demo video\HTML

Open index.html, or run python build.py from the HTML folder to rebuild the
standalone page and its deployment ZIP. Double-click exe_source/BUILD_EXE.cmd
with Go installed to rebuild Titanium_Analytics_Demo.exe using the new logo.
The existing executable is not overwritten by this archive; the build script
backs it up once before replacing it.

Quick start
-----------
On Windows, right-click the complete ZIP and choose Extract All. Open index.html
in a modern browser (Chrome, Edge, Firefox or Safari). All scripts, styles, the
new corporate logo, favicon, and the font are embedded. No install, database, sign-in or internet
connection is needed, and nothing is sent anywhere.

Files in this archive
---------------------
index.html                          Standalone demo and web entry point
Titanium_Analytics_TS_WL_Deploy.zip Upload-ready ZIP with index.html at its root
media/Titanium_Analytics_TS_WL_Demo.mp4
                                    88.8-second Full HD video (1920x1080, 30 fps,
                                    original music, new rebranded video) for presentations
source/                             Editable HTML, CSS, JavaScript, logo and font
source/corporate-logo.webp          Approved Titanium Analytics corporate logo
source/mark.png                     New monogram/favicon
source/mark.svg                     Compatibility wrapper for existing mark.svg references
source/model.js                     The fictional building data and cost rules,
                                    shared by the demo page and the video
source/sample/                      The sample report: the Word file, its chart,
                                    report.html (shown on the Sample report tab).
                                    Keep your original make_sample.py if present.
source/film/                        Keep the existing film.html, render.py and
                                    music.py from your original folder. Not supplied
                                    or changed in this update archive.
source/test.mjs                     Keep original numeric test (not supplied).
build.py                            Rebuilds index.html and the deploy ZIP
exe_source/                         Go Windows launcher source and BUILD_EXE.cmd
                                    (rebuild the executable locally; Go 1.24+).

Branding
--------
The new logo appears in the sticky header, generated summary, sample-report
cover and browser favicon. The copyright footer stays visible at the bottom of
the 7 interactive views. Both report views include the copyright statement.
The delivered video also contains updated branding and the footer.

© 2026 Titanium Analytics. Copyright protected. All rights reserved.

The historical Word sample is preserved byte-for-byte. The editable web source
was recovered from the supplied standalone HTML; the original film-rendering
source, make_sample.py and test.mjs were not available and are not overwritten.
Re-rendering from the original film source may restore the old video branding
until those source files are separately updated.

Private deployment
------------------
1. Choose a static host or an existing web server (for example the IIS site of the
   app) that serves HTML. Restrict access if the demo should not be public.
2. If the host accepts a static website ZIP, upload Titanium_Analytics_TS_WL_Deploy.zip.
   Otherwise copy only index.html into a new folder, for example /ta-demo/.
   Keep the existing website files as they are.
3. Open the folder or its index.html and check that the tabs work.
Only index.html is needed on the host. Keep the complete ZIP, source, video and
tools outside the web folder. Nothing in either package deploys automatically.

Demo walkthrough
----------------
1. Who we are: what the app does. Try "What does one leak
   alert cost?": change the response cost, how long the water runs and the alerts
   a year.
2. TS Analytics: pick a sensor and a period, move the z threshold and the
   persistence hours, and switch the weather adjustment. AHU-2 and CHW supply have
   a real setpoint shift on 2025-08-19.
3. WL Analytics: color the floor map by alerts, leak hours or cost a year; select
   a unit to see its sensors; the table lists the repeat leakers.
4. Cost & savings: change the rates. The calculation steps, the counting rules
   table and the recommendations are calculated again at once.
5. History & reporting: the saved runs of the year and the cost by month that
   Reporting tools read from ta.vw_CostBySiteMonth.
6. TS & WL Summary: the management report from the same numbers.
   Print it or save it as a PDF.
7. Sample report: a real Analytics TS & WL Summary produced by the app
   (La-Z-Boy Jensen Beach and Pickerington, 2024-03-14 to 2026-10-08), with the
   Word file to download.

About the data
--------------
The Sample report tab shows a real customer report (La-Z-Boy, Invesco) with
real figures and Network Ids. Check that the customer agrees before you show
or send the demo outside the company, or replace the files in source/sample/
and run build.py.

Everything else is illustrative data. Harbor Point Tower (20 floors, 286 leak sensors, six
temperature sensors) and Northwind Properties are fictional. One year of readings
is generated from a fixed seed, so the demo page and the video show the same
numbers. The rates are the app's defaults ($250 per leak alert, 0.5 gal/min,
$15.00 per 1,000 gal, 80% avoided by repairs; 10 kW, 25% wasted, $0.15 per kWh,
70% avoided). The demo's detection is a simplified version of the app's.

Optional developer workflow
---------------------------
Edit files in source/, then run from the extracted folder:

    python build.py

Python 3.9 or newer, standard library only. To check the numbers (Node.js 20+):

    cd source
    node test.mjs

To render the video again from your existing film source (Python with playwright,
numpy and scipy, Chrome or Chromium, and ffmpeg):

    cd source/film
    python music.py
    python render.py

The Inter font license (SIL Open Font License 1.1) is in source/OFL.txt and is
embedded in index.html. The original music is preserved and the corporate logo is embedded. This update
contains an already rendered branded MP4; original film rendering scripts
require a separate branding update before regenerating that MP4.
