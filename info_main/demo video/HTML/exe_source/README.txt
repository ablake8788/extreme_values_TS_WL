Titanium Analytics Windows launcher — Corporate Branding Update
==============================================================

The Windows launcher embeds the updated standalone index.html, including the
new corporate logo, browser favicon, analytics report branding and persistent
© 2026 Titanium Analytics. Copyright protected. All rights reserved. footer.
The original application data and bundled Word report are preserved.

Installation and build (Windows)
--------------------------------
1. Merge the full update archive into the existing HTML project folder. The
   exe_source folder contains the updated main.go, ptr.go, go.mod, index.html,
   BUILD_EXE.cmd and this README. Keep any additional original files.
2. If you have edited the web source, first run "python build.py" in HTML.
3. Close any running Titanium Analytics demo window.
4. With Go 1.24 or newer installed, double-click BUILD_EXE.cmd in exe_source.
   The script copies the current branded HTML if available, compiles a 64-bit
   Windows GUI executable, backs up the existing executable once, and places
   the new Titanium_Analytics_Demo.exe in the parent HTML folder.
5. Double-click Titanium_Analytics_Demo.exe to confirm the new logo and footer.

Equivalent manual commands (Command Prompt opened in exe_source):
    copy ..\index.html .
    set GOOS=windows
    set GOARCH=amd64
    set CGO_ENABLED=0
    set GOTOOLCHAIN=local
    go build -trimpath -ldflags "-H windowsgui -s -w" -o ..\Titanium_Analytics_Demo.exe .

What the launcher does
----------------------
It writes the embedded page to %LOCALAPPDATA%\Titanium Analytics Demo\index.html
if the stored copy is missing or outdated, and opens it in Edge app mode, then
Chrome app mode, then the default browser. No installation or internet
connection is needed to use the demo.

The existing EXE was not modified. The new source is ready to build with Go;
this environment did not contain the Go programming-language compiler, so a new
Windows executable was not compiled or run here. The rebuilt executable will
be unsigned; sign it using your organization's code-signing certificate before
external distribution.
