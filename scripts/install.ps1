<#
.SYNOPSIS
  Mewlith installer for Windows 10/11 (PowerShell 5.1 or 7+).

.DESCRIPTION
  Installs Mewlith into its own virtualenv under %LOCALAPPDATA%\mewlith, adds an `mewlith`
  command to your user PATH and creates %USERPROFILE%\.mewlith\.env for your keys.
  Safe by design: the release wheel is checked against a pinned SHA-256, nothing is piped into a shell,
  no admin rights are needed, and optional tools are installed with winget only after you agree.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -FromSource -Full
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -SystemDeps
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -AutoStart
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Uninstall
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -CheckPythonDownload
  (downloads the pinned python.org installer and checks its SHA-256 and signature, without installing)
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -UpdateDesktop -Yes
  (download the latest Mewlith Windows app installer from GitHub, check it against SHA256SUMS.txt, then run it silently)
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'interactive installer: coloured console output')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', 'Yes', Justification = 'used inside Confirm-Step')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', 'Channel', Justification = 'used inside Update-DesktopApp via Get-DesktopChannel')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', 'Msi', Justification = 'used inside Update-DesktopApp')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseShouldProcessForStateChangingFunctions', '', Justification = 'only edits the user PATH during -Uninstall')]
[CmdletBinding()]
param(
    [string]$Version = "5.7.4",
    [string]$Sha256 = "",
    [string]$Wheel = "",
    [switch]$FromSource,
    [string]$SourceDir = "",
    [string]$FromGit = "",
    [string]$Extras = "office",
    [switch]$Full,
    [switch]$SystemDeps,
    [switch]$AutoStart,
    [switch]$Yes,
    [switch]$Headless,
    [switch]$Uninstall,
    [switch]$Purge,
    [switch]$CheckPythonDownload,
    [switch]$UpdateDesktop,
    [ValidateSet("", "stable", "beta")]
    [string]$Channel = "",
    [switch]$Msi
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # much faster Invoke-WebRequest on Windows PowerShell 5.1

$Repo = "ymmiah/AutoMotoAI"
$Pinned = @{
    "5.5.0"   = "755bc31b8f8b6f1ed5330c5356b05e9509f94f0eafc3b6e9aa7eab443f223107"
    "5.6.0b1" = "0c9529605b3d18e9739f408da745074a48dd77408fdc4526e241938955a13b22"   # beta (tag v5.6.0-beta.1)
    "5.6.0b2" = "f4c1ab42003f2cf8964dfec783e005fa847a38831d5f22385b119d27922f68c5"   # beta (tag v5.6.0-beta.2)
    "5.6.0b3" = "48dbf3a3f08c95781221fef287b8377f80a7caecba79e9b07a15a04a6f488216"   # beta (tag v5.6.0-beta.3)
    "5.6.0"   = "f95bad6d29346839382a4e770e539e800109bc3ab28d91b9c99b48f7f7dc633e"   # stable (tag v5.6.0)
    "5.6.1"   = "05c912fb57f3499d7a62c566e4c29f9937f93e09e09d2e47979b2b73d3301be3"   # stable (tag v5.6.1)
    "5.7.0"   = "35c23116a50ae827921f24588163fce4c1e11602e621763bbb9dd735f4420566"   # stable (tag v5.7.0)
    "5.7.1"   = "062356730af7154c0931075902420d4a4a782aed0b132d9df8ff4f3f2dd1f0fa"   # stable (tag v5.7.1)
    "5.7.3"   = "800d745ac039fb43413f92e5694e545a1942d1b5cbc081ccac1bd691277f9006"   # stable (tag v5.7.3)
    "5.7.4"   = "c012abff389f288e83b83a9d8a956a0d58d2ed2e5a3ac4bec4b8295d3dfbec8f"   # stable (tag v5.7.4)
    "5.7.2"   = "78230ae41886a99ff5bdca94591f1c61994e05402fbe08b1b83d17e07db59fad"   # stable (tag v5.7.2)
}
# When no Python 3.11+ is found, Mewlith can install this exact python.org build for the current user
# (no admin rights, PATH left alone). SHA-256 from python.org's release file list; the Authenticode
# signature must also be valid and from the Python Software Foundation.
$PythonInstaller = @{
    Version = "3.13.17"
    Url     = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe"
    Sha256  = "5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190"
}
$AppDir = Join-Path $env:LOCALAPPDATA "mewlith"
$Venv = Join-Path $AppDir "venv"
$BinDir = Join-Path $AppDir "bin"
$DataDir = if ($env:MEWLITH_DATA_DIR) { $env:MEWLITH_DATA_DIR } elseif ($env:AUTOMOTO_DATA_DIR) { $env:AUTOMOTO_DATA_DIR } else { Join-Path $env:USERPROFILE ".mewlith" }
$OldAppDir = Join-Path $env:LOCALAPPDATA "automoto-ai"   # where the engine lived before the Mewlith rename
$OldDataDir = Join-Path $env:USERPROFILE ".automoto"
if ($Full) { $Extras = "office,data" }
if (-not $SourceDir) { $SourceDir = Split-Path -Parent $PSScriptRoot }

function Say([string]$m) {
    if ($Headless) { Write-Output "MEWLITH_LOG|$m" }
    else { Write-Host "==> $m" -ForegroundColor Green }
}
function Step([int]$pct, [string]$m) {
    if ($Headless) { Write-Output "MEWLITH_STEP|$pct|$m" }
    else { Say $m }
}
function Warn([string]$m) {
    if ($Headless) { Write-Output "MEWLITH_WARN|$m" }
    else { Write-Host "!!  $m" -ForegroundColor Yellow }
}
function Confirm-Step([string]$q) {
    if ($Yes -or $Headless) { return $true }
    $a = Read-Host "$q [y/N]"
    return ($a -match '^(y|yes)$')
}

function Remove-FromUserPath([string]$dir) {
    $p = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($p) {
        $parts = $p.Split(";") | Where-Object { $_ -and ($_.TrimEnd("\") -ne $dir.TrimEnd("\")) }
        [Environment]::SetEnvironmentVariable("Path", ($parts -join ";"), "User")
    }
}

function Get-DesktopChannel([string]$Requested) {
    if ($Requested) { return $Requested }
    if ($Version -match '-' -or $Version -match '\d+b\d+') { return "beta" }
    return "stable"
}

function Update-DesktopApp {
    # Download the GitHub Windows installer for this channel, check SHA256SUMS.txt
    # (and Authenticode when a signature is present), then run it silently.
    # Never used by the Microsoft Store build (that edition is updated by the Store).
    $ch = Get-DesktopChannel $Channel
    Say "Looking up the latest $ch release of the Mewlith Windows app on GitHub"
    $headers = @{ "User-Agent" = "Mewlith-Updater"; "Accept" = "application/vnd.github+json" }
    $releases = Invoke-RestMethod -UseBasicParsing -Headers $headers -Uri "https://api.github.com/repos/$Repo/releases?per_page=20"
    $rel = $null
    foreach ($r in $releases) {
        $tag = ([string]$r.tag_name).TrimStart("v")
        $isPre = [bool]$r.prerelease -or $tag.Contains("-")
        if ($ch -eq "beta") {
            if ($isPre -and -not $r.draft) { $rel = $r; break }
        } elseif (-not $isPre -and -not $r.draft) { $rel = $r; break }
    }
    if (-not $rel) { throw "No $ch GitHub release was found for $Repo." }
    $tag = [string]$rel.tag_name
    $ver = $tag.TrimStart("v")
    $assetName = if ($Msi) { "Mewlith-$ver-Windows-x64.msi" } else { "Mewlith-Setup-$ver-Windows-x64.exe" }
    $sumsName = "SHA256SUMS.txt"
    $base = "https://github.com/$Repo/releases/download/$tag"
    $tmp = Join-Path $env:TEMP ("mewlith-update-" + [guid]::NewGuid().ToString("n"))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $sumsFile = Join-Path $tmp $sumsName
        Say "Downloading $sumsName from $tag"
        Invoke-WebRequest -UseBasicParsing -Headers $headers -Uri "$base/$sumsName" -OutFile $sumsFile
        $want = $null
        foreach ($line in Get-Content $sumsFile) {
            if ($line -match '^([0-9a-fA-F]{64}) [ *](.+?)\s*$') {
                $name = $Matches[2].Trim().TrimStart("*")
                if ($name -eq $assetName) { $want = $Matches[1].ToLowerInvariant(); break }
            }
        }
        if (-not $want) { throw "$sumsName on $tag has no checksum for $assetName." }
        $file = Join-Path $tmp $assetName
        Say "Downloading $assetName"
        Invoke-WebRequest -UseBasicParsing -Headers $headers -Uri "$base/$assetName" -OutFile $file
        $got = (Get-FileHash -Algorithm SHA256 -Path $file).Hash.ToLowerInvariant()
        if ($got -ne $want) { throw "SHA-256 mismatch for $assetName. Expected $want, got $got. The file was left in $tmp." }
        Say "SHA-256 matches SHA256SUMS.txt"
        $sig = Get-AuthenticodeSignature -FilePath $file
        if ($sig.Status -eq "Valid") {
            Say "Authenticode signature is valid ($($sig.SignerCertificate.Subject))"
        } elseif ($sig.Status -eq "NotSigned") {
            Warn "This installer is not Authenticode-signed; the SHA-256 check against SHA256SUMS.txt still passed."
        } else {
            throw "Authenticode signature is $($sig.Status). The file was left in $tmp."
        }
        if ($Msi -or $assetName -like "*.msi") {
            Say "Running the MSI silently"
            $p = Start-Process -FilePath "msiexec.exe" -ArgumentList @("/i", $file, "/passive", "/norestart") -Wait -PassThru
            if ($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010) { throw "msiexec exited $($p.ExitCode)" }
        } else {
            Say "Running the installer silently"
            $p = Start-Process -FilePath $file -ArgumentList @("/S") -Wait -PassThru
            if ($p.ExitCode -ne 0) { throw "Installer exited $($p.ExitCode)" }
        }
        Say "The Windows app was updated to $ver. Start Mewlith from the Start menu if it did not reopen."
    } finally {
        if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
    }
}

$TaskName = "Mewlith"
if ($UpdateDesktop) { Update-DesktopApp; return }

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Say "Removed the '$TaskName' log-on task"
    }
    Say "Removing $AppDir"
    if (Test-Path $AppDir) { Remove-Item -Recurse -Force $AppDir }
    Remove-FromUserPath $BinDir
    if ($Purge) {
        if (Confirm-Step "Also delete $DataDir (chats, memory, workspace files, keys)?") {
            if (Test-Path $DataDir) { Remove-Item -Recurse -Force $DataDir }
            Say "Deleted $DataDir"
        }
    } else {
        Say "Kept your data in $DataDir (delete it yourself, or run with -Uninstall -Purge)"
    }
    return
}

# ---- 1. Python 3.11+ ---------------------------------------------------------------------------------
$UserPython = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"
function Find-Python {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in "3.13", "3.12", "3.11") { $candidates += , @("py", "-$v") }
    }
    $candidates += , @("python")
    $candidates += , @("python3")
    if (Test-Path $UserPython) { $candidates += , @($UserPython) }
    foreach ($c in $candidates) {
        $exe = $c[0]; $pre = @($c | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            # the Microsoft Store "python" alias opens the Store instead of running - this check skips it
            $out = & $exe @pre -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { return ($out | Select-Object -Last 1).Trim() }
        } catch { continue }
    }
    return $null
}
# Download the pinned python.org installer and check it. Returns the file path; throws if anything is off.
function Get-VerifiedPythonInstaller {
    $dir = Join-Path ([IO.Path]::GetTempPath()) ("mewlith-python-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $dir | Out-Null
    $file = Join-Path $dir ([IO.Path]::GetFileName($PythonInstaller.Url))
    Say "Downloading Python $($PythonInstaller.Version) from python.org"
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $PythonInstaller.Url -OutFile $file -UseBasicParsing -ErrorAction Stop
    $got = (Get-FileHash -Algorithm SHA256 -Path $file).Hash.ToLowerInvariant()
    if ($got -ne $PythonInstaller.Sha256) {
        Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
        throw "Checksum mismatch for the Python installer (got $got, expected $($PythonInstaller.Sha256)) - not running it"
    }
    $sig = Get-AuthenticodeSignature -FilePath $file
    if ($sig.Status -ne "Valid" -or -not $sig.SignerCertificate -or $sig.SignerCertificate.Subject -notmatch "Python Software Foundation") {
        Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
        throw "The Python installer's signature isn't a valid Python Software Foundation signature ($($sig.Status)) - not running it"
    }
    Say "Python installer verified: SHA-256 and Python Software Foundation signature"
    return $file
}

if ($CheckPythonDownload) {
    $f = Get-VerifiedPythonInstaller
    Remove-Item -Recurse -Force (Split-Path -Parent $f) -ErrorAction SilentlyContinue
    return
}

$SharedInstalled = New-Object System.Collections.ArrayList
$SharedPreexisting = New-Object System.Collections.ArrayList
$Py = Find-Python
if ($Py) { [void]$SharedPreexisting.Add("python") }
if (-not $Py) {
    Warn "Mewlith's local engine needs Python 3.11 or newer, and this PC doesn't have it yet."
    Write-Host "  Mewlith can install Python $($PythonInstaller.Version) from python.org for you: just for your user,"
    Write-Host "  no admin rights, and your PATH is left alone. The download is checked (SHA-256 and signature)."
    if (Confirm-Step "Install Python $($PythonInstaller.Version) now?") {
        $file = Get-VerifiedPythonInstaller
        try {
            Say "Installing Python $($PythonInstaller.Version) for this user (about a minute)"
            $argList = @("/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_launcher=0", "Include_test=0",
                         "Include_doc=0", "Include_tcltk=0", "Shortcuts=0", "AssociateFiles=0")
            $proc = Start-Process -FilePath $file -ArgumentList $argList -Wait -PassThru
            if ($proc.ExitCode -ne 0) { throw "The Python installer stopped with code $($proc.ExitCode)" }
            [void]$SharedInstalled.Add(@{ id = "python-$($PythonInstaller.Version)"; name = "Python $($PythonInstaller.Version)"; manager = "python.org"; uninstall_hint = "Uninstall Python $($PythonInstaller.Version) from Installed Apps" })
        } finally {
            Remove-Item -Recurse -Force (Split-Path -Parent $file) -ErrorAction SilentlyContinue
        }
        $Py = Find-Python
    }
}
if (-not $Py) {
    Warn "Python 3.11 or newer is needed. Install it, open a NEW PowerShell window, and run this again:"
    Write-Host "  winget install -e --id Python.Python.3.13 --scope user"
    Write-Host "  (or https://www.python.org/downloads/ - tick 'Add python.exe to PATH')"
    exit 1
}
Say "Using $(& $Py -V) at $Py"

# ---- 2. optional tools via winget -------------------------------------------------------------------
if ($SystemDeps) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Warn "winget not found (install 'App Installer' from the Microsoft Store). Skipping optional tools."
    } else {
        $ids = "TheDocumentFoundation.LibreOffice", "7zip.7zip", "oschwartz10612.Poppler", "PHP.PHP.8.4"
        Write-Host ("  winget install -e --id " + ($ids -join ", "))
        if (Confirm-Step "Install these optional Office/PDF/archive/PHP tools with winget?") {
            foreach ($id in $ids) {
                $hadTool = $false
                try {
                    $chk = winget list -e --id $id 2>$null
                    if ($LASTEXITCODE -eq 0 -and ($chk -join "`n") -match [regex]::Escape($id)) { $hadTool = $true }
                } catch { $hadTool = $false }
                if ($hadTool) {
                    [void]$SharedPreexisting.Add($id)
                    continue
                }
                winget install -e --id $id --accept-package-agreements --accept-source-agreements
                if ($LASTEXITCODE -eq 0) {
                    [void]$SharedInstalled.Add(@{ id = $id; name = $id; manager = "winget"; uninstall_cmd = "winget uninstall -e --id $id" })
                } else { Warn "winget couldn't install $id (maybe already installed) - continuing" }
            }
        } else { Warn "Skipped optional tools." }
    }
}

# ---- 3. virtualenv -------------------------------------------------------------------------------------
$VPy = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VPy)) {
    Say "Creating a private virtualenv in $Venv"
    New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
    & $Py -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "Couldn't create the virtualenv" }
}
& $VPy -m pip install --quiet --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }

# ---- 4. get and install Mewlith ---------------------------------------------------------------------
$ExtraSpec = if ($Extras) { "[$Extras]" } else { "" }
if ($FromSource) {
    if (-not (Test-Path (Join-Path $SourceDir "pyproject.toml"))) { throw "$SourceDir is not a Mewlith source folder" }
    Say "Installing from source: $SourceDir"
    & $VPy -m pip install --quiet --upgrade "$SourceDir$ExtraSpec"
} elseif ($FromGit) {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "git is needed for -FromGit (winget install -e --id Git.Git)" }
    Say "Installing from https://github.com/$Repo @ $FromGit"
    & $VPy -m pip install --quiet --upgrade "mewlith$ExtraSpec @ git+https://github.com/$Repo.git@$FromGit"
} else {
    # Releases through 5.6.0 shipped as automoto_ai-*.whl; 5.6.1 and later ship as mewlith-*.whl.
    $PreRename = @("5.5.0", "5.6.0b1", "5.6.0b2", "5.6.0b3", "5.6.0") -contains $Version
    if (-not $Sha256) { $Sha256 = $Pinned[$Version] }
    if (-not $Sha256) { throw "No pinned checksum for $Version - pass -Sha256 <hash from the release page> or use -FromSource" }
    # pip needs the wheel's own file name (automoto_ai-* before the rename, mewlith-* from 5.6.1).
    $Name = if ($Wheel) { Split-Path -Leaf $Wheel } elseif ($PreRename) { "automoto_ai-$Version-py3-none-any.whl" } else { "mewlith-$Version-py3-none-any.whl" }
    $Tmp = Join-Path ([IO.Path]::GetTempPath()) ("mewlith-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $Tmp | Out-Null
    $File = Join-Path $Tmp $Name
    try {
        if ($Wheel) { Copy-Item $Wheel $File }
        else {
            # beta wheels (5.6.0b1) live under the tag v5.6.0-beta.1
            $Tag = if ($Version -match '^(\d+\.\d+\.\d+)b(\d+)$') { "v$($Matches[1])-beta.$($Matches[2])" } else { "v$Version" }
            $Url = "https://github.com/$Repo/releases/download/$Tag/$Name"
            Say "Downloading $Url"
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            # Release asset downloads can briefly return 429/5xx from GitHub's CDN.
            # Retry only transient HTTP failures; preserve the pinned SHA-256 check below.
            for ($Attempt = 1; $Attempt -le 3; $Attempt++) {
                try {
                    Invoke-WebRequest -Uri $Url -OutFile $File -UseBasicParsing -ErrorAction Stop
                    break
                } catch {
                    $StatusCode = 0
                    if ($_.Exception.Response -and $_.Exception.Response.StatusCode) {
                        $StatusCode = [int]$_.Exception.Response.StatusCode
                    }
                    if ($StatusCode -notin @(408, 429, 500, 502, 503, 504) -or $Attempt -eq 3) {
                        throw
                    }
                    Remove-Item $File -Force -ErrorAction SilentlyContinue
                    Warn "Temporary download failure (HTTP $StatusCode), retry $($Attempt + 1) of 3."
                    Start-Sleep -Seconds (2 * $Attempt)
                }
            }
        }
        $Got = (Get-FileHash -Algorithm SHA256 -Path $File).Hash.ToLowerInvariant()
        if ($Got -ne $Sha256.ToLowerInvariant()) { throw "Checksum mismatch for $Name (got $Got, expected $Sha256) - not installing" }
        Say "SHA-256 verified: $Got"
        & $VPy -m pip install --quiet --upgrade "$File$ExtraSpec"
    } finally {
        Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
    }
}
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# ---- 4b. upgrading from AutoMoto AI (Mewlith's old name) ---------------------------------------------------
# Copy (never move) %USERPROFILE%\.automoto to .mewlith once, so chats, memory, keys and files come along, and
# point the old `automoto` command at the new one. The old engine folder is left for you to delete.
if (-not $env:MEWLITH_DATA_DIR -and -not $env:AUTOMOTO_DATA_DIR -and -not (Test-Path $DataDir) -and (Test-Path $OldDataDir -PathType Container)) {
    $Staging = "$DataDir.migrating.$PID"
    try {
        Copy-Item -Recurse -Force -Path $OldDataDir -Destination $Staging
        Rename-Item -Path $Staging -NewName (Split-Path -Leaf $DataDir)
        Set-Content -Path (Join-Path $OldDataDir "MOVED-TO-MEWLITH.txt") -Value "Mewlith (formerly AutoMoto AI) now keeps its data in $DataDir. This folder was copied there and is no longer used." -ErrorAction SilentlyContinue
        Say "Copied your AutoMoto data from $OldDataDir to $DataDir (the old folder is kept; delete it when you're happy)"
    } catch {
        Remove-Item -Recurse -Force $Staging -ErrorAction SilentlyContinue
        Warn "Couldn't copy $OldDataDir ($($_.Exception.Message)) - Mewlith will try again when it starts"
    }
}
$OldCmd = Join-Path (Join-Path $OldAppDir "bin") "automoto.cmd"
if (Test-Path $OldCmd) {
    [IO.File]::WriteAllText($OldCmd, "@echo off`r`nrem Old name: AutoMoto AI is now Mewlith.`r`n`"$(Join-Path $BinDir 'mewlith.cmd')`" %*`r`n", [Text.Encoding]::ASCII)
}
if (Get-ScheduledTask -TaskName "AutoMoto AI" -ErrorAction SilentlyContinue) {
    # Unregistering alone leaves the old engine running on port 8765, and the app would open that old window.
    Stop-ScheduledTask -TaskName "AutoMoto AI" -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName "AutoMoto AI" -Confirm:$false -ErrorAction SilentlyContinue
    $AutoStart = $true
    Say "Replaced the old AutoMoto log-on task with the Mewlith one"
}

# ---- 5. the `mewlith` command (reads %USERPROFILE%\.mewlith\.env) ----------------------------------
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$Code = "import os, sys; sys.path[:] = [p for p in sys.path if p not in ('', '.')]; from dotenv import load_dotenv; d = os.environ.get('MEWLITH_DATA_DIR') or os.environ.get('AUTOMOTO_DATA_DIR') or os.path.join(os.path.expanduser('~'), '.mewlith'); load_dotenv(os.path.join(os.path.expanduser(d), '.env'), override=False); sys.argv[0] = 'mewlith'; import importlib.util as u; m = 'mewlith' if u.find_spec('mewlith') else 'automoto'; main = __import__(m + '.cli', fromlist=['main']).main; sys.exit(main())"
$Cmd = "@echo off`r`nrem Mewlith launcher made by scripts\install.ps1 - loads keys from %USERPROFILE%\.mewlith\.env`r`n`"$VPy`" -c `"$Code`" %*`r`n"
[IO.File]::WriteAllText((Join-Path $BinDir "mewlith.cmd"), $Cmd, [Text.Encoding]::ASCII)
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
if (-not ($UserPath.Split(";") -contains $BinDir)) {
    [Environment]::SetEnvironmentVariable("Path", ($BinDir + ";" + $UserPath).TrimEnd(";"), "User")
    Say "Added $BinDir to your user PATH (open a new terminal to use 'mewlith')"
}
$env:Path = "$BinDir;$env:Path"

# ---- 6. settings file for keys ---------------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

# Record shared system dependencies installed by Mewlith vs pre-existing so uninstall asks permission before removing shared tools.
$ManifestPath = Join-Path $AppDir "install-manifest.json"
$PriorInstalled = @()
if (Test-Path $ManifestPath) {
    try {
        $OldM = Get-Content -Raw -Path $ManifestPath | ConvertFrom-Json
        if ($OldM.shared_tools_installed_by_mewlith) { $PriorInstalled = @($OldM.shared_tools_installed_by_mewlith) }
    } catch { $PriorInstalled = @() }
}
$MergedInstalled = @($PriorInstalled)
foreach ($item in $SharedInstalled) {
    if (-not ($MergedInstalled | Where-Object { $_.id -eq $item.id })) { $MergedInstalled += $item }
}
$ManifestObj = @{
    schema_version = 1
    installed_at = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    mewlith_version = $Version
    shared_tools_installed_by_mewlith = @($MergedInstalled)
    shared_tools_preexisting = @($SharedPreexisting | Select-Object -Unique)
}
try {
    New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
    $ManifestJson = $ManifestObj | ConvertTo-Json -Depth 5
    [IO.File]::WriteAllText($ManifestPath, $ManifestJson, [System.Text.UTF8Encoding]::new($false))
    [IO.File]::WriteAllText((Join-Path $DataDir "install-manifest.json"), $ManifestJson, [System.Text.UTF8Encoding]::new($false))
} catch { Write-Verbose "Could not write install-manifest.json: $($_.Exception.Message)" }

$EnvFile = Join-Path $DataDir ".env"
if (-not (Test-Path $EnvFile)) {
    $Template = @(
        "# Mewlith settings. Add at least ONE key (free: NVIDIA NIM at https://build.nvidia.com,",
        "# Gemini at https://aistudio.google.com/apikey, Groq at https://console.groq.com/keys,",
        "# OpenRouter at https://openrouter.ai/keys). Environment variables override this file.",
        "NVIDIA_API_KEY=", "GEMINI_API_KEY=", "GROQ_API_KEY=", "OPENROUTER_API_KEY=",
        "# Slow answers / timeouts? Raise this (seconds):", "AI_TIMEOUT=120")
    [IO.File]::WriteAllLines($EnvFile, $Template)
    Say "Created $EnvFile - put your key(s) there (notepad `"$EnvFile`")"
} else {
    Say "Kept your existing $EnvFile"
}

# ---- 7. check ------------------------------------------------------------------------------------------------
& (Join-Path $BinDir "mewlith.cmd") --version
if ($LASTEXITCODE -ne 0) { throw "mewlith --version failed" }
# An old AutoMoto AI engine that is still running keeps port 8765, so the app would open its old window.
try {
    $Health = Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/health" -TimeoutSec 2 -ErrorAction Stop
    if ("$($Health.app)" -like "AutoMoto*") {
        Warn "An old AutoMoto AI engine ($($Health.version)) is still running on port 8765 and would show the old look. Close it (Task Manager > python.exe or pythonw.exe), or click 'Close the old engine' in the Mewlith app."
    }
} catch { Write-Verbose "No engine answered on port 8765: $($_.Exception.Message)" }
# ---- 8. optional: start at log-on (no window, no admin rights) -------------------------------------------
if ($AutoStart) {
    $PyW = Join-Path $Venv "Scripts\pythonw.exe"
    # pythonw has no console: send output to %USERPROFILE%\.mewlith\mewlith.log
    $CodeW = "import os, sys; d = os.environ.get('MEWLITH_DATA_DIR') or os.environ.get('AUTOMOTO_DATA_DIR') or os.path.join(os.path.expanduser('~'), '.mewlith'); os.makedirs(d, exist_ok=True); sys.stdout = sys.stderr = open(os.path.join(d, 'mewlith.log'), 'a', buffering=1, encoding='utf-8'); " + $Code
    $Action = New-ScheduledTaskAction -Execute $PyW -Argument ("-c `"$CodeW`" serve --no-browser")
    $Trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
        -Description "Mewlith local web app (http://127.0.0.1:8765)" -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName
    Say "Mewlith now starts when you log on (Task Scheduler: '$TaskName'). Open it with: mewlith open"
}

if ($Headless) {
    Step 100 "Mewlith engine is ready."
} else {
    Write-Host ""
    Write-Host "Done. Next (in a NEW PowerShell window):"
    Write-Host "  1. notepad `"$EnvFile`"     # paste a key, e.g. NVIDIA_API_KEY=nvapi-..."
    Write-Host "  2. mewlith status           # shows which AIs are ready"
    Write-Host "  3. mewlith serve            # opens the web app (http://127.0.0.1:8765)"
    Write-Host "Guide: https://github.com/$Repo/blob/main/docs/INSTALL.md"
}
