Titanium_Analytics_Demo.exe - the demo page (index.html) as one file to hand out

What it does
  Double-click: the page opens in its own window (Microsoft Edge app mode - no address bar, no tabs).
  No Edge: Chrome in app mode; neither: the default browser. Nothing is installed, no internet needed.
  The page is unpacked to %LOCALAPPDATA%\Titanium Analytics Demo\index.html (refreshed on every start).

Rebuild after index.html changes (any PC with Go 1.24+):
  copy ..\index.html .
  set GOOS=windows& set GOARCH=amd64& set CGO_ENABLED=0
  go build -trimpath -ldflags "-H windowsgui -s -w" -o ..\Titanium_Analytics_Demo.exe .

Note: the program is not code-signed, so Windows SmartScreen may show "Windows protected your PC"
the first time: More info > Run anyway. Sign it with your code-signing certificate before wide release.
