# 0_release.ps1 - ONE command for a release: git, full rebuild, check-in, tag, server package,
# Remote Desktop to the server. The deploy itself then runs on the server with one pasted line.
#
# Run from the extreme_values_TS_WL folder in a PowerShell window from the Start menu
# (not PyCharm's Terminal):
#
#   .\0_release.ps1 -Message "Cost results for reporting"            the normal release
#   .\0_release.ps1 -Message "..." -Fresh                           ...with a brand-new .venv
#   .\0_release.ps1 -Message "..." -MergeTo main                    ...and merge dev into main
#   .\0_release.ps1 -Message "..." -NoConnect                       ...do not open Remote Desktop
#   .\0_release.ps1 -NoGit                                          rebuild + package only, no git
#   .\0_release.ps1 -Message "..." -Yes                             no "Start?" question
#
# What it does (stops at the first problem, nothing is half checked in):
#   1. checks: right folder and branch, git present, config.local.ini not tracked by git,
#      gets newer commits from GitHub first (git pull --ff-only)
#   2. upgrades the PC's history database if this build needs new tables / views
#      (python -m app.services.db_upgrade - adds objects only; -NoDb to skip)
#   3. full rebuild + tests + .exe + server package, then check-in and push:
#      .\1_full_rebuild.ps1 -Commit "<message>"   (the commit gets "(build NN)")
#   4. git tag build-NN and push it (-NoTag to skip)
#   5. optional: merge the branch into -MergeTo (e.g. main) and push
#   6. server package to C:\download_TS_WL and C:\deploy_TS_WL, Remote Desktop opened
#      with drive C: shared:  .\2_make_package.ps1 -Connect
#   7. puts the server command on the clipboard and shows what to do on the server
#   Every release is listed in logs\releases.csv (date, build, branch, commit, tag, message).
#
# On the SERVER (Remote Desktop window): Start > PowerShell (NORMAL, not Administrator),
# right-click to paste the command, Enter. It copies the package, asks for Administrator
# (Yes), backs up, deploys, upgrades the history database, checks and offers a rollback.

param([string]$Message = "", [string]$Branch = "dev", [switch]$Fresh, [switch]$NoGit, [switch]$NoTag,
      [string]$MergeTo = "", [switch]$NoDb, [switch]$NoConnect, [switch]$Yes,
      [string]$Server = "68.178.205.76", [string]$User = "artak")

$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
function Step($t) { Write-Host ""; Write-Host "== $t ==" -ForegroundColor Cyan }
function Ok($t)   { Write-Host $t -ForegroundColor Green }
function Warn($t) { Write-Host $t -ForegroundColor Yellow }
function Fail($t) {
    Write-Host ""; Write-Host "STOPPED: $t" -ForegroundColor Red
    try { Stop-Transcript | Out-Null } catch {}
    Write-Host "Log: $LogFile"; exit 1
}
function Get-Build { try { return [int]((Get-Content ".\app\static\build_info.json" -Raw | ConvertFrom-Json).build) } catch { return 0 } }

New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot "logs") | Out-Null
$LogFile = Join-Path $PSScriptRoot ("logs\release_{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
try { Start-Transcript -Path $LogFile -Force | Out-Null } catch { Warn "  (no log file: $($_.Exception.Message))" }

$started = Get-Date
$oldBuild = Get-Build
Write-Host "== RELEASE - extreme_values_TS_WL ==" -ForegroundColor Cyan
Write-Host "Folder: $PSScriptRoot"
Write-Host "Branch: $Branch   Current build: $oldBuild   Started: $started"

# ---------------------------------------------------------------- 1. checks
Step "1. Checks"
foreach ($f in "1_full_rebuild.ps1", "2_make_package.ps1", "full_rebuild.ps1", "make_server_zip.ps1", "server_deploy.ps1") {
    if (-not (Test-Path ".\$f")) { Fail "$f not found - run this from the extreme_values_TS_WL folder." }
}
if ($env:VIRTUAL_ENV) {
    Warn "  This window is inside a virtual environment - leaving it."
    if (Get-Command deactivate -ErrorAction SilentlyContinue) { deactivate }
}
if (-not $NoGit) {
    if (-not $Message) { $Message = Read-Host "Check-in message (what changed)" }
    if (-not $Message.Trim()) { Fail "A check-in message is needed:  .\0_release.ps1 -Message `"what changed`"  (or -NoGit)." }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail "git is not installed or not on PATH." }
    $cur = (git rev-parse --abbrev-ref HEAD 2>$null)
    if ($cur -ne $Branch) { Fail "You are on branch '$cur', not '$Branch'. Switch with:  git checkout $Branch   (or add -Branch $cur)." }
    git ls-files --error-unmatch config.local.ini 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { Fail "config.local.ini is tracked by git - it holds passwords. Remove it from git first:  git rm --cached config.local.ini" }
    Write-Host "  Getting newer commits from GitHub..."
    git fetch origin $Branch 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { Fail "git fetch failed - check the network / GitHub sign-in." }
    $behind = [int](git rev-list --count "HEAD..origin/$Branch" 2>$null)
    if ($behind -gt 0) {
        Warn "  GitHub has $behind newer commit(s) on $Branch - pulling them first."
        git pull --ff-only origin $Branch 2>&1 | Out-Host
        if ($LASTEXITCODE -ne 0) { Fail "git pull --ff-only failed (local and GitHub changes differ). Sort it out by hand, then run again." }
    }
    $status = git status --short
    if ($status) { Write-Host "  Changes to check in:"; $status | ForEach-Object { Write-Host "    $_" } }
    else { Write-Host "  No file changes yet (the rebuild adds the new build number)." }
}
Ok "  Checks done."

Write-Host ""
Write-Host "This will:" -ForegroundColor Cyan
if (-not $NoDb)  { Write-Host "  - upgrade the PC's history database if needed" }
Write-Host ("  - full rebuild{0} (about 5-15 minutes)" -f $(if ($Fresh) { " with a new .venv" } else { "" }))
if (-not $NoGit) {
    Write-Host "  - check in and push to $Branch : `"$Message (build NN)`""
    if (-not $NoTag) { Write-Host "  - tag build-NN on GitHub" }
    if ($MergeTo)    { Write-Host "  - merge $Branch into $MergeTo and push" }
}
Write-Host "  - make the server package$(if (-not $NoConnect) { ' and open Remote Desktop to ' + $Server })"
if (-not $Yes) {
    $a = Read-Host "Start? [Y/n]"
    if ($a -match '^\s*n') { Write-Host "Cancelled - nothing changed."; try { Stop-Transcript | Out-Null } catch {}; exit 0 }
}

# ---------------------------------------------------------------- 2. PC database
if ($NoDb) { Step "2. PC history database - skipped (-NoDb)" }
else {
    Step "2. PC history database (new tables / views this build needs)"
    $py = ".\.venv\Scripts\python.exe"
    if (-not (Test-Path $py)) { Warn "  No .venv yet - checked after the next release." }
    else {
        $global:LASTEXITCODE = 0
        & $py -m app.services.db_upgrade 2>&1 | ForEach-Object { Write-Host "  $_" }
        switch ($LASTEXITCODE) {
            0 { Ok "  Database up to date." }
            2 { Write-Host "  History is switched off on this PC - nothing to do." }
            default { Warn "  The database is not fully up to date (see above). The release goes on; the app works without the new tables." }
        }
    }
}

# ---------------------------------------------------------------- 3. rebuild + check-in
Step "3. Full rebuild$(if (-not $NoGit) { ' + check-in' }) (1_full_rebuild.ps1)"
$global:LASTEXITCODE = 0
$rb = @{ Branch = $Branch }
if ($Fresh) { $rb.Fresh = $true }
if (-not $NoGit) { $rb.Commit = $Message }
& .\1_full_rebuild.ps1 @rb
$code = $LASTEXITCODE
$build = Get-Build
$zip = Get-Item ".\deploy_package\extreme_server.zip" -ErrorAction SilentlyContinue
if ($code -ne 0) { Fail "The rebuild or check-in stopped (see the messages above and the step 1 log in logs\)." }
if (-not $zip -or $zip.LastWriteTime -lt $started) { Fail "No new server package - the rebuild did not finish." }
if ($build -le $oldBuild) { Warn "  The build number did not go up ($oldBuild -> $build)." }
Ok "  Build $build ready."

$commit = ""
if (-not $NoGit) {
    $commit = (git rev-parse --short HEAD 2>$null)
    $ahead = [int](git rev-list --count "origin/$Branch..HEAD" 2>$null)
    if ($ahead -gt 0) { Fail "$ahead commit(s) are not on GitHub yet - push failed? Run:  git push origin $Branch" }
    Ok "  On GitHub: $Branch $commit"
}

# ---------------------------------------------------------------- 4. tag
$tag = ""
if (-not $NoGit -and -not $NoTag) {
    Step "4. Tag build-$build"
    $tag = "build-$build"
    git rev-parse -q --verify "refs/tags/$tag" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { Warn "  Tag $tag already exists - not changed." }
    else {
        git tag -a $tag -m "$Message (build $build)"
        git push origin $tag 2>&1 | Out-Host
        if ($LASTEXITCODE -ne 0) { Warn "  The tag was made here but not pushed. Later:  git push origin $tag" }
        else { Ok "  Tag $tag on GitHub." }
    }
}

# ---------------------------------------------------------------- 5. merge (optional)
if (-not $NoGit -and $MergeTo) {
    Step "5. Merge $Branch into $MergeTo"
    git checkout $MergeTo 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { Fail "Could not switch to $MergeTo. You are still on $Branch; build $build is checked in." }
    git pull --ff-only origin $MergeTo 2>&1 | Out-Host
    git merge --no-ff $Branch -m "Release build ${build}: $Message" 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) {
        git merge --abort 2>$null; git checkout $Branch 2>&1 | Out-Host
        Fail "The merge into $MergeTo has conflicts - nothing merged, back on $Branch. Merge by hand (or a pull request on GitHub)."
    }
    git push origin $MergeTo 2>&1 | Out-Host
    $pushed = ($LASTEXITCODE -eq 0)
    git checkout $Branch 2>&1 | Out-Host
    if (-not $pushed) { Fail "The merge is done here but not pushed:  git checkout $MergeTo ; git push origin $MergeTo" }
    Ok "  $Branch merged into $MergeTo and pushed; back on $Branch."
}

# ---------------------------------------------------------------- 6. server package
Step "6. Server package (2_make_package.ps1)"
$global:LASTEXITCODE = 0
$pk = @{ Server = $Server; User = $User }
if (-not $NoConnect) { $pk.Connect = $true }
& .\2_make_package.ps1 @pk
if ($LASTEXITCODE -ne 0) { Fail "The server package step stopped (see above). Build $build is checked in; run .\2_make_package.ps1 again." }

# ---------------------------------------------------------------- 7. the server step
$cmd = "powershell -ExecutionPolicy Bypass -File \\tsclient\C\download_TS_WL\3_deploy_to_server.ps1"
try { Set-Clipboard -Value $cmd; $clip = $true } catch { $clip = $false }
$csv = Join-Path $PSScriptRoot "logs\releases.csv"
if (-not (Test-Path $csv)) { "Date,Build,Branch,Commit,Tag,MergedTo,Message" | Set-Content $csv -Encoding UTF8 }
('{0:yyyy-MM-dd HH:mm},{1},{2},{3},{4},{5},"{6}"' -f (Get-Date), $build, $Branch, $commit, $tag, $MergeTo, ($Message -replace '"', "'")) |
    Add-Content $csv -Encoding UTF8

$mins = [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
Step "Done on the PC in $mins min - build $build"
if (-not $NoGit) { Write-Host "  GitHub : $Branch $commit$(if ($tag) { ", tag $tag" })$(if ($MergeTo) { ", merged into $MergeTo" })" }
Write-Host "  Package: C:\download_TS_WL and C:\deploy_TS_WL"
Write-Host ""
Write-Host "NOW ON THE SERVER$(if (-not $NoConnect) { ' (the Remote Desktop window that just opened - sign in as ' + $User + ')' }):" -ForegroundColor Cyan
Write-Host "  1. Start > PowerShell  (a NORMAL window - not 'Run as administrator')"
Write-Host ("  2. {0}paste this line and press Enter:" -f $(if ($clip) { "Right-click to " } else { "Type or " }))
Write-Host "       $cmd" -ForegroundColor Yellow
Write-Host "  3. Answer Yes when Windows asks for Administrator."
Write-Host "  4. Wait for 'DEPLOYED build $build - all checks passed' (the history database is upgraded too)."
Write-Host "  5. Open the site, Ctrl+F5: the badge shows Build $build."
if ($clip) { Ok "The server command is on the clipboard." }
try { Stop-Transcript | Out-Null } catch {}
Write-Host "Log: $LogFile" -ForegroundColor Cyan
