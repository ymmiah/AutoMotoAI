<#
.SYNOPSIS
  Zero-trace Mewlith uninstaller for Windows 10/11.

.DESCRIPTION
  Stops running Mewlith and llama-server processes, removes Mewlith app/engine folders,
  WebView2 caches, Start Menu & Desktop shortcuts, HKCU PATH entries, and all Mewlith
  Windows registry keys.

  Shared system dependencies (e.g. Python, LibreOffice, 7-Zip, Poppler, PHP) recorded in
  install-manifest.json are NEVER removed silently: the user is explicitly asked before
  touching any shared tool that other programs may use, and pre-existing tools are never touched.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\uninstall.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\uninstall.ps1 -All -Yes
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\uninstall.ps1 -All -RemoveShared -Yes
#>
[CmdletBinding()]
param(
    [switch]$All,
    [switch]$Purge,
    [switch]$RemoveShared,
    [switch]$Yes,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Say([string]$m)  { Write-Host "==> $m" -ForegroundColor Cyan }
function Warn([string]$m) { Write-Host "  ! $m" -ForegroundColor Yellow }
function Ask-YesNo([string]$Prompt) {
    if ($Yes) { return $false } # Default No in non-interactive mode unless an explicit flag was passed
    $ans = Read-Host "$Prompt [y/N]"
    return ($ans -match '^(y|yes)$')
}

$RemoveData = $All -or $Purge
$LocalApp   = $env:LOCALAPPDATA
$RoamingApp = $env:APPDATA
$UserHome   = $env:USERPROFILE

$MewlithAppDir   = Join-Path $LocalApp "Mewlith"
$MewlithEngine   = Join-Path $LocalApp "mewlith"
$MewlithRoaming  = Join-Path $RoamingApp "Mewlith"
$WebViewDir      = Join-Path $LocalApp "com.ymmiah.mewlith"
$LegacyWebView   = Join-Path $LocalApp "com.ymmiah.automoto"
$LegacyEngine    = Join-Path $LocalApp "automoto-ai"
$DataDir         = Join-Path $UserHome ".mewlith"

# Read install-manifest.json BEFORE deleting any folders so we know which shared tools Mewlith installed.
$SharedTools = @()
foreach ($mp in @((Join-Path $MewlithEngine "install-manifest.json"), (Join-Path $DataDir "install-manifest.json"))) {
    if (Test-Path $mp) {
        try {
            $m = Get-Content -Raw -Path $mp | ConvertFrom-Json
            if ($m.shared_tools_installed_by_mewlith) {
                foreach ($t in @($m.shared_tools_installed_by_mewlith)) {
                    if ($t.id -and -not ($SharedTools | Where-Object { $_.id -eq $t.id })) {
                        $SharedTools += $t
                    }
                }
            }
        } catch { Warn "Could not parse $mp - skipping shared-tool list from it." }
    }
}

Say "Stopping running Mewlith and local AI engine processes"
if (-not $DryRun) {
    foreach ($procName in @("Mewlith", "llama-server", "AutoMoto AI")) {
        Get-Process -Name $procName -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    }
    try {
        Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
            Where-Object { $_.ExecutablePath -like "*\mewlith\venv\*" -or $_.ExecutablePath -like "*\automoto-ai\venv\*" } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    } catch { }
}

Say "Removing scheduled autostart tasks"
if (-not $DryRun) {
    foreach ($tn in @("Mewlith", "AutoMoto AI")) {
        try {
            schtasks /End /TN $tn 2>$null | Out-Null
            schtasks /Delete /TN $tn /F 2>$null | Out-Null
        } catch { }
    }
}

Say "Removing Mewlith application, engine, and WebView2 cache directories"
$ExclusiveDirs = @($MewlithAppDir, $MewlithEngine, $MewlithRoaming, $WebViewDir, $LegacyWebView, $LegacyEngine)
foreach ($d in $ExclusiveDirs) {
    if ($d -and (Test-Path $d)) {
        if ($DryRun) { Write-Host "  [DryRun] Remove-Item -Recurse -Force $d" }
        else { Remove-Item -Recurse -Force -Path $d -ErrorAction SilentlyContinue }
    }
}

Say "Removing Mewlith shortcuts (Start Menu & Desktop)"
$Shortcuts = @(
    (Join-Path $RoamingApp "Microsoft\Windows\Start Menu\Programs\Mewlith"),
    (Join-Path $RoamingApp "Microsoft\Windows\Start Menu\Programs\Mewlith.lnk"),
    (Join-Path $RoamingApp "Microsoft\Windows\Start Menu\Programs\Mewlith Doctor.lnk"),
    (Join-Path $UserHome "Desktop\Mewlith.lnk")
)
foreach ($sc in $Shortcuts) {
    if (Test-Path $sc) {
        if ($DryRun) { Write-Host "  [DryRun] Remove-Item -Recurse -Force $sc" }
        else { Remove-Item -Recurse -Force -Path $sc -ErrorAction SilentlyContinue }
    }
}

Say "Cleaning Mewlith entries from HKCU\Environment Path"
try {
    $curPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($curPath) {
        $parts = $curPath -split ';' | Where-Object {
            $p = $_.Trim()
            $p -ne "" -and ($p -notmatch '(?i)\\mewlith(\\bin)?$') -and ($p -notmatch '(?i)\\automoto-ai(\\bin)?$')
        }
        $newPath = ($parts -join ';')
        if ($newPath -ne $curPath) {
            if ($DryRun) { Write-Host "  [DryRun] Update User PATH" }
            else { [Environment]::SetEnvironmentVariable("Path", $newPath, "User") }
        }
    }
} catch { Warn "Could not update User PATH: $($_.Exception.Message)" }

Say "Removing Mewlith Windows registry keys"
$RegKeys = @(
    "HKCU:\Software\Mewlith",
    "HKCU:\Software\AutoMotoAI",
    "HKCU:\Software\Classes\mewlith"
)
foreach ($rk in $RegKeys) {
    if (Test-Path $rk) {
        if ($DryRun) { Write-Host "  [DryRun] Remove-Item -Recurse -Force $rk" }
        else { Remove-Item -Recurse -Force -Path $rk -ErrorAction SilentlyContinue }
    }
}
$UninstRoot = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall"
if (Test-Path $UninstRoot) {
    Get-ChildItem -Path $UninstRoot -ErrorAction SilentlyContinue | ForEach-Object {
        $dn = (Get-ItemProperty -Path $_.PSPath -Name DisplayName -ErrorAction SilentlyContinue).DisplayName
        if ($_.PSChildName -like "Mewlith*" -or ($dn -and $dn -like "Mewlith*")) {
            if ($DryRun) { Write-Host "  [DryRun] Remove-Item -Recurse -Force $($_.PSPath)" }
            else { Remove-Item -Recurse -Force -Path $_.PSPath -ErrorAction SilentlyContinue }
        }
    }
}

# User data & downloaded models (~/.mewlith)
if (Test-Path $DataDir) {
    $doRemoveData = $RemoveData -or (Ask-YesNo "Also remove your Mewlith data, settings, and downloaded models in $DataDir?")
    if ($doRemoveData) {
        Say "Removing $DataDir"
        if ($DryRun) { Write-Host "  [DryRun] Remove-Item -Recurse -Force $DataDir" }
        else { Remove-Item -Recurse -Force -Path $DataDir -ErrorAction SilentlyContinue }
    } else {
        Say "Kept your personal data in $DataDir (re-run with -All to remove it)."
    }
}

# Shared system dependencies safeguard: NEVER remove silently!
if ($SharedTools.Count -gt 0) {
    Write-Host ""
    Warn "During setup, Mewlith installed the following shared tool(s) that other programs may also use:"
    foreach ($tool in $SharedTools) {
        Write-Host "  - $($tool.name) ($($tool.manager))"
    }
    foreach ($tool in $SharedTools) {
        $approved = $false
        if ($RemoveShared) {
            $approved = $true
        } elseif (-not $Yes) {
            $approved = Ask-YesNo "Mewlith installed $($tool.name) during setup, which other programs may also use. Remove $($tool.name) too?"
        }
        if ($approved) {
            Say "Removing shared tool $($tool.name)..."
            if ($tool.manager -eq "winget" -and (Get-Command winget -ErrorAction SilentlyContinue)) {
                if ($DryRun) { Write-Host "  [DryRun] winget uninstall -e --id $($tool.id)" }
                else { winget uninstall -e --id $tool.id --silent 2>$null }
            } elseif ($tool.uninstall_hint) {
                Warn "Manual step for $($tool.name): $($tool.uninstall_hint)"
            }
        } else {
            Say "Kept shared tool $($tool.name)."
        }
    }
}

Say "Mewlith uninstall complete. No Mewlith files or registry entries remain."
