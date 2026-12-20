@echo off
setlocal
pushd "%~dp0" || exit /b 1
echo Building Titanium Analytics Windows demo...
where go.exe >nul 2>&1
if errorlevel 1 (
  echo Go 1.24 or newer is required. Install Go from https://go.dev/dl/ and try again.
  goto fail
)
go version
if errorlevel 1 goto fail
rem Use the current parent HTML if it has the new brand, otherwise retain the
rem included branded copy rather than accidentally embedding the old page.
powershell.exe -NoProfile -Command "$p='..\index.html'; if(Test-Path -LiteralPath $p){$s=[IO.File]::ReadAllText((Resolve-Path -LiteralPath $p).Path);if($s.Contains('corporateLogo') -and $s.Contains('copyright-strip')){Copy-Item -LiteralPath $p -Destination 'index.html' -Force;Write-Host 'Copied branded HTML from parent folder.'}}; if(-not (Test-Path -LiteralPath 'index.html')){exit 1}; $s=[IO.File]::ReadAllText((Resolve-Path -LiteralPath 'index.html').Path); if(-not ($s.Contains('corporateLogo') -and $s.Contains('copyright-strip'))){Write-Error 'Branded HTML is missing. Run build.py from the HTML folder first.';exit 1}"
if errorlevel 1 goto fail
set GOOS=windows
set GOARCH=amd64
set CGO_ENABLED=0
set GOTOOLCHAIN=local
set "OUT=..\Titanium_Analytics_Demo.exe"
set "TEMP_EXE=..\Titanium_Analytics_Demo.new.exe"
go build -trimpath -ldflags "-H windowsgui -s -w" -o "%TEMP_EXE%" .
if errorlevel 1 goto fail
if exist "%OUT%" (
  if not exist "..\Titanium_Analytics_Demo.previous.exe" (
    copy /Y "%OUT%" "..\Titanium_Analytics_Demo.previous.exe" >nul
    if errorlevel 1 goto fail
  )
)
move /Y "%TEMP_EXE%" "%OUT%" >nul
if errorlevel 1 goto fail
echo.
echo Successfully built "%OUT%".
echo The executable is unsigned unless you sign it with your certificate.
popd
pause
exit /b 0
:fail
echo.
echo Build failed. Your existing executable has not been intentionally replaced.
popd
pause
exit /b 1
