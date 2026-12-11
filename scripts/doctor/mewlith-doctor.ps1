<#
.SYNOPSIS
  Mewlith Doctor for Windows: a read-only health, system and security check for an installed Mewlith.

.DESCRIPTION
  Works with the Microsoft Store app, the MSI/NSIS installer, a pip/pipx/script install or a source checkout,
  without a new Mewlith release. Needs nothing installed (Windows PowerShell 5.1 or PowerShell 7).

  Read-only: it never changes a file, setting or process, needs no admin rights and uploads nothing.
  Keys, tokens and passwords are never printed (anything that looks like one becomes [REDACTED]) and your
  home folder is shown as ~. The only network use is a bare HTTPS HEAD to provider hosts (no keys sent) and one
  GET of the public GitHub "latest release" page; -NoNetwork turns all of it off.
  Exit code: 0 = no FAIL, 1 = at least one FAIL.

.PARAMETER Json
  Also write a shareable JSON report to this file.
.PARAMETER NoNetwork
  Make no network requests.
.PARAMETER CheckUpdates
  Also ask Windows Update which updates are waiting (this contacts Microsoft).
.PARAMETER Deep
  SHA-256 every downloaded engine file, however big (slow).
.PARAMETER Only
  Run only these groups, for example -Only Security,'System settings'.
.PARAMETER Quiet
  Show only WARN and FAIL rows.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File .\mewlith-doctor.ps1 -Json "$HOME\mewlith-doctor-report.json"
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'interactive tool: coloured console report')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', '', Justification = 'parameters are read from script scope inside the check functions')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseSingularNouns', '', Justification = 'internal helper names')]
[CmdletBinding()]
param(
    [string]$Json = "",
    [switch]$NoNetwork,
    [switch]$CheckUpdates,
    [switch]$Deep,
    [string[]]$Only = @(),
    [switch]$Quiet,
    [switch]$NoColor,
    [int]$Port = 0,
    [string]$DataDir = "",
    [string]$PackageDir = "",
    [int]$LogLines = 300,
    [int]$TimeoutSec = 4,
    [switch]$AllowNonWindows
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "SilentlyContinue"
$ProgressPreference = "SilentlyContinue"

$DoctorVersion = "1.0.0"
$Repo = "ymmiah/AutoMotoAI"
$LatestUrl = "https://api.github.com/repos/$Repo/releases/latest"
$MsixName = "ymmiah.AutoMotoAI"
$MsixPfn = "ymmiah.AutoMotoAI_ydh9e0ps1rk80"
$PinnedLlama = 12360
$IsWin = ($env:OS -eq "Windows_NT")
if (-not $IsWin -and -not $AllowNonWindows) {
    Write-Output "This is the Windows version of Mewlith Doctor. On macOS or Linux run scripts/doctor/mewlith-doctor.sh instead."
    exit 2
}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072 } catch { $null = $_ }

$Sev = @("critical", "high", "medium", "low")
$SevWeight = @{ critical = 3.0; high = 2.0; medium = 1.5; low = 1.0; "" = 1.0 }
# kept in step with mewlith/providers.py (tests/test_doctor.py checks the Python copy): id, label, env keys, host, tools, vision, local
$Providers = @(
    @("nim", "NVIDIA NIM", @("NVIDIA_API_KEY", "NIM_API_KEY"), "integrate.api.nvidia.com", $true, $true, $false),
    @("gemini", "Google Gemini", @("GEMINI_API_KEY", "GOOGLE_API_KEY"), "generativelanguage.googleapis.com", $true, $true, $false),
    @("groq", "Groq", @("GROQ_API_KEY"), "api.groq.com", $true, $true, $false),
    @("openrouter", "OpenRouter", @("OPENROUTER_API_KEY"), "openrouter.ai", $false, $true, $false),
    @("openai", "OpenAI", @("OPENAI_API_KEY"), "api.openai.com", $true, $true, $false),
    @("claude", "Anthropic Claude", @("ANTHROPIC_API_KEY"), "api.anthropic.com", $true, $true, $false),
    @("zai", "Z.ai GLM", @("ZAI_API_KEY"), "api.z.ai", $true, $false, $false),
    @("kimi", "Moonshot Kimi", @("KIMI_API_KEY", "MOONSHOT_API_KEY"), "api.moonshot.ai", $true, $true, $false),
    @("ollama", "Ollama", @(), "", $true, $false, $true),
    @("local", "Built-in / local server", @(), "", $true, $false, $true)
)
$ProviderIds = @($Providers | ForEach-Object { $_[0] })
$PlaceholderPrefixes = @("your_", "replace", "changeme", "xxx", "<")

$S = @{ Install = "Install"; Runtime = "Running app"; AI = "Local AI"; Media = "Video tools"; Director = "Director engines"; Config = "Settings";
        Net = "Network"; Logs = "Recent errors"; HW = "Hardware"; Sys = "System settings"; Sec = "Security" }
$SectionOrder = @($S.Install, $S.Runtime, $S.AI, $S.Media, $S.Director, $S.Config, $S.Net, $S.Logs, $S.HW, $S.Sys, $S.Sec)

# ------------------------------------------------------------------------------------------ redaction
$SecretPatterns = @(
    '(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)',
    '\b(?:sk|pk|rk)-(?:or-v1-|ant-|proj-|live-|test-)?[A-Za-z0-9_\-]{16,}',
    '\bAIza[0-9A-Za-z_\-]{30,}',
    '\bnvapi-[A-Za-z0-9_\-]{16,}',
    '\bgsk_[A-Za-z0-9]{16,}',
    '\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}',
    '\bgithub_pat_[A-Za-z0-9_]{20,}',
    '\bglpat-[A-Za-z0-9_\-]{16,}',
    '\bhf_[A-Za-z0-9]{20,}',
    '\bxox[abprs]-[A-Za-z0-9\-]{10,}',
    '\bAKIA[0-9A-Z]{16}\b',
    '\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}',
    '(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=\-]{12,}',
    '(?<=://)[^/\s:@]+:[^/\s@]+(?=@)'
)
$KvPattern = '(?ix)(\b[\w.\-]*(?:api[_\-]?key|apikey|secret|token|passw(?:or)?d|passwd|authorization|cookie|credential|private[_\-]?key)[\w.\-]*\b["'']?\s*[:=]\s*["'']?)([^\s"'',;&]{3,})'
$LongToken = '\b(?=[A-Za-z0-9_\-]*[A-Za-z])(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{32,}\b'

function Get-Redacted([object]$Text) {
    $t = [string]$Text
    foreach ($p in $SecretPatterns) { $t = [regex]::Replace($t, $p, "[REDACTED]") }
    $t = [regex]::Replace($t, $KvPattern, '${1}[REDACTED]')
    return [regex]::Replace($t, $LongToken, "[REDACTED]")
}
$HomeDir = [Environment]::GetFolderPath("UserProfile")
if (-not $HomeDir) { $HomeDir = $HOME }
$UserName = if ($env:USERNAME) { $env:USERNAME } elseif ($env:USER) { $env:USER } else { Split-Path $HomeDir -Leaf }
function Get-Scrubbed([object]$Text) {
    $t = Get-Redacted $Text
    if ($HomeDir.Length -gt 3) {
        $t = $t.Replace($HomeDir, "~").Replace($HomeDir.Replace("\", "/"), "~")
        $t = [regex]::Replace($t, [regex]::Escape($HomeDir), "~", "IgnoreCase")
    }
    if ($UserName.Length -gt 2) { $t = [regex]::Replace($t, '(?i)([\\/](?:Users|home)[\\/])' + [regex]::Escape($UserName) + '(?=[\\/]|\b)', '${1}<user>') }
    return $t
}

function Get-ScrubbedCommand([object]$Text) {
    # for a command the person will paste: redacted, and their home folder becomes a variable that still works in quotes
    $t = Get-Redacted $Text
    if ($HomeDir.Length -gt 3) { $t = [regex]::Replace($t, [regex]::Escape($HomeDir), '$env:USERPROFILE', "IgnoreCase") }
    return $t
}

# ------------------------------------------------------------------------------------------ model
$Checks = New-Object System.Collections.Generic.List[object]
function Add-Check([string]$Id, [string]$Section, [string]$Title, [string]$Status, [string]$Detail = "", [string]$Fix = "", [string]$Command = "", [string]$Severity = "") {
    $o = [ordered]@{ id = $Id; section = $Section; title = $Title; status = $Status; detail = (Get-Scrubbed $Detail); fix = (Get-Scrubbed $Fix) }
    if ($Command) { $o["command"] = Get-ScrubbedCommand $Command }
    if ($Severity) { $o["severity"] = $Severity }
    $Checks.Add([pscustomobject]$o)
}
function Add-SecCheck([string]$Id, [string]$Title, [string]$Severity, [bool]$Ok, [string]$DetailOk, [string]$DetailBad, [string]$Fix = "", [string]$Command = "") {
    if ($Ok) { Add-Check $Id $S.Sec $Title "PASS" $DetailOk }
    else {
        $st = if ($Severity -in @("critical", "high")) { "FAIL" } else { "WARN" }
        Add-Check $Id $S.Sec $Title $st $DetailBad $Fix $Command $Severity
    }
}
function Get-Prop($Obj, [string]$Name, $Default = $null) {
    if ($null -eq $Obj) { return $Default }
    $p = $Obj.PSObject.Properties[$Name]
    if ($p -and $null -ne $p.Value) { return $p.Value }
    return $Default
}

# ------------------------------------------------------------------------------------------ helpers
function Read-Text([string]$Path, [int]$Max = 2000000) {
    try { $b = [IO.File]::ReadAllBytes($Path); if ($b.Length -gt $Max) { $b = $b[0..($Max - 1)] }; return [Text.Encoding]::UTF8.GetString($b) } catch { return "" }
}
function Read-Json([string]$Path) {
    try { $t = [IO.File]::ReadAllText($Path); return @{ value = ($t.TrimStart([char]0xFEFF) | ConvertFrom-Json); error = "" } }
    catch [System.IO.IOException] { return @{ value = $null; error = "cannot read" } }
    catch { return @{ value = $null; error = "not valid JSON" } }
}
function Get-TailLines([string]$Path, [int]$N) {
    try {
        $fs = [IO.File]::Open($Path, "Open", "Read", "ReadWrite")
        try {
            $start = [Math]::Max(0, $fs.Length - 400000); $null = $fs.Seek($start, "Begin")
            $buf = New-Object byte[] ($fs.Length - $start); $null = $fs.Read($buf, 0, $buf.Length)
        } finally { $fs.Dispose() }
        $lines = [Text.Encoding]::UTF8.GetString($buf) -split "\r?\n"
        return @($lines | Select-Object -Last $N)
    } catch { return @() }
}
function Read-DotEnv([string]$Path) {
    $h = @{}
    foreach ($line in ((Read-Text $Path) -split "\r?\n")) {
        $l = $line.Trim()
        if (-not $l -or $l.StartsWith("#") -or -not $l.Contains("=")) { continue }
        $i = $l.IndexOf("="); $k = $l.Substring(0, $i).Replace("export ", "").Trim(); $v = $l.Substring($i + 1).Trim().Trim("'", '"')
        $h[$k] = $v
    }
    return $h
}
function Test-RealValue([string]$V) {
    $v = ("" + $V).Trim()
    if (-not $v) { return $false }
    foreach ($p in $PlaceholderPrefixes) { if ($v.ToLower().StartsWith($p)) { return $false } }
    return $true
}
function ConvertTo-VersionKey([string]$S) {
    $m = [regex]::Match($S, '^\s*v?(\d+)\.(\d+)(?:\.(\d+))?')
    if (-not $m.Success) { return $null }
    $pat = if ($m.Groups[3].Success) { [int]$m.Groups[3].Value } else { 0 }
    return @([int]$m.Groups[1].Value, [int]$m.Groups[2].Value, $pat)
}
function Test-VersionLess($A, $B) {
    for ($i = 0; $i -lt 3; $i++) { if ($A[$i] -lt $B[$i]) { return $true }; if ($A[$i] -gt $B[$i]) { return $false } }
    return $false
}
function ConvertFrom-MsixVersion([string]$V) {
    $m = [regex]::Match($V.Trim(), '^(\d+)\.(\d+)\.(\d+)\.\d+$')
    if (-not $m.Success) { return $V }
    $build = [int]$m.Groups[3].Value; $z = [Math]::Floor($build / 100); $n = $build % 100
    if ($n -eq 99) { return "$($m.Groups[1].Value).$($m.Groups[2].Value).$z" }
    return "$($m.Groups[1].Value).$($m.Groups[2].Value).$z-beta.$n"
}
function Format-Bytes([double]$N) {
    $u = @("B", "KB", "MB", "GB", "TB"); $i = 0
    while ($N -ge 1024 -and $i -lt 4) { $N /= 1024; $i++ }
    if ($i -eq 0) { return "{0:N0} B" -f $N }
    return ("{0:N1} {1}" -f $N, $u[$i])
}
function Test-TcpPort([string]$HostName, [int]$PortNo, [int]$Ms = 1000) {
    $c = New-Object Net.Sockets.TcpClient
    try {
        $iar = $c.BeginConnect($HostName, $PortNo, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne($Ms, $false) -and $c.Connected) { $c.EndConnect($iar); return $true }
        return $false
    } catch { return $false } finally { $c.Close() }
}
function Invoke-Http([string]$Url, [string]$Method = "GET", [int]$Sec = 0, [switch]$NoProxy, [int]$Limit = 262144) {
    if ($Sec -le 0) { $Sec = $TimeoutSec }
    $req = [Net.HttpWebRequest]::Create($Url)
    $req.Method = $Method; $req.Timeout = $Sec * 1000; $req.ReadWriteTimeout = $Sec * 1000; $req.AllowAutoRedirect = $false
    $req.UserAgent = "mewlith-doctor/$DoctorVersion"
    if ($NoProxy) { $req.Proxy = $null }
    $resp = $null
    try { $resp = $req.GetResponse() } catch [Net.WebException] { $resp = $_.Exception.Response; if ($null -eq $resp) { throw } }
    try {
        $body = ""
        if ($Method -ne "HEAD") {
            $sr = New-Object IO.StreamReader($resp.GetResponseStream()); $buf = New-Object char[] 8192
            $sb = New-Object Text.StringBuilder
            while ($sb.Length -lt $Limit) { $n = $sr.Read($buf, 0, $buf.Length); if ($n -le 0) { break }; [void]$sb.Append($buf, 0, $n) }
            $body = $sb.ToString(); $sr.Dispose()
        }
        $hdr = @{}; foreach ($k in $resp.Headers.AllKeys) { $hdr[$k.ToLower()] = $resp.Headers[$k] }
        return [pscustomobject]@{ Status = [int]$resp.StatusCode; Headers = $hdr; Body = $body }
    } finally { $resp.Close() }
}
function Invoke-Native([string]$Exe, [string[]]$Arguments, [int]$Sec = 15) {
    try {
        $psi = New-Object Diagnostics.ProcessStartInfo
        $psi.FileName = $Exe
        $psi.Arguments = ($Arguments | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }) -join " "
        $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true; $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
        $p = [Diagnostics.Process]::Start($psi)
        $out = $p.StandardOutput.ReadToEndAsync(); $err = $p.StandardError.ReadToEndAsync()
        if (-not $p.WaitForExit($Sec * 1000)) { try { $p.Kill() } catch { $null = $_ }; return @{ rc = -1; out = "" } }
        return @{ rc = $p.ExitCode; out = ($out.Result + $err.Result) }
    } catch { return @{ rc = -1; out = "" } }
}
function Find-Exe([string]$Name, [string[]]$Extra = @()) {
    $c = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { return $c.Source }
    foreach ($e in $Extra) { $p = [Environment]::ExpandEnvironmentVariables($e); if (Test-Path -LiteralPath $p -PathType Leaf) { return $p } }
    return ""
}
function Get-RegValue([string]$Path, [string]$Name) {
    try { $v = Get-ItemProperty -Path $Path -Name $Name -ErrorAction Stop; return $v.$Name } catch { return $null }
}
function Get-LocalIps {
    $ips = @()
    try {
        $s = New-Object Net.Sockets.Socket("InterNetwork", "Dgram", "Udp"); $s.Connect("192.0.2.1", 9); $ips += $s.LocalEndPoint.Address.ToString(); $s.Close()
    } catch { $null = $_ }
    try { foreach ($a in [Net.Dns]::GetHostAddresses([Net.Dns]::GetHostName())) { if ($a.AddressFamily -eq "InterNetwork" -and $ips -notcontains $a.ToString()) { $ips += $a.ToString() } } } catch { $null = $_ }
    return @($ips | Where-Object { $_ -and -not $_.StartsWith("127.") -and -not $_.StartsWith("169.254.") -and $_ -ne "0.0.0.0" })
}
function Get-DaysSince([string]$D) {
    try { return [int](([datetime]::Now.Date - [datetime]::ParseExact($D.Substring(0, 10), "yyyy-MM-dd", $null)).TotalDays) } catch { return $null }
}
function Get-AppRoot { if ($PackageDir) { return $PackageDir }; return $null }

# ------------------------------------------------------------------------------------------ discovery
$Facts = @{
    DataDir = ""; DataSource = "default"; LegacyDir = ""; Settings = $null; SettingsError = ""; SettingsFile = ""; EnvFile = ""; EnvKeys = @{};
    EnvFileKeys = @{}; Installs = New-Object System.Collections.Generic.List[object]; EnginePython = ""; EngineVersion = ""; PackageRoot = ""; AppVersion = "";
    Health = $null; ServerUp = $false; Port = 8765; Ffmpeg = ""; Ffprobe = ""; LlamaBinary = ""; LlamaVersion = ""; Hw = @{}; Cfg = @{}; Logs = @()
}
function Initialize-Facts {
    $f = $Facts
    $f.Port = if ($Port -gt 0) { $Port } elseif ($env:MEWLITH_PORT) { [int]$env:MEWLITH_PORT } else { 8765 }
    $dd = ""
    if ($DataDir) { $dd = $DataDir; $f.DataSource = "-DataDir" }
    elseif ($env:MEWLITH_DATA_DIR) { $dd = $env:MEWLITH_DATA_DIR; $f.DataSource = "MEWLITH_DATA_DIR" }
    elseif ($env:AUTOMOTO_DATA_DIR) { $dd = $env:AUTOMOTO_DATA_DIR; $f.DataSource = "AUTOMOTO_DATA_DIR" }
    else {
        $dd = Join-Path $HomeDir ".mewlith"
        if (-not (Test-Path $dd) -and (Test-Path (Join-Path $HomeDir ".automoto"))) { $dd = Join-Path $HomeDir ".automoto"; $f.DataSource = "legacy AutoMoto folder" }
    }
    $f.DataDir = $dd
    if ((Test-Path (Join-Path $HomeDir ".automoto")) -and ($dd -ne (Join-Path $HomeDir ".automoto"))) { $f.LegacyDir = Join-Path $HomeDir ".automoto" }
    $f.SettingsFile = Join-Path $dd "settings.json"
    if (Test-Path -LiteralPath $f.SettingsFile) {
        $r = Read-Json $f.SettingsFile
        if ($r.error) { $f.SettingsError = $r.error; $f.Settings = [pscustomobject]@{} }
        elseif ($r.value -is [pscustomobject]) { $f.Settings = $r.value }
        else { $f.Settings = [pscustomobject]@{}; $f.SettingsError = "top level is not an object" }
    } else { $f.Settings = [pscustomobject]@{} }
    $envf = Join-Path $dd ".env"
    if (Test-Path -LiteralPath $envf) {
        $f.EnvFile = $envf
        $kv = Read-DotEnv $envf
        foreach ($k in $kv.Keys) { $f.EnvKeys[$k] = (Test-RealValue $kv[$k]); $f.EnvFileKeys[$k] = $f.EnvKeys[$k] }
    }
    foreach ($e in (Get-ChildItem Env: -ErrorAction SilentlyContinue)) { if ($e.Name -match '(KEY|TOKEN)$' -and (Test-RealValue $e.Value)) { $f.EnvKeys[$e.Name] = $true } }
    # installs
    $local = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HomeDir "AppData\Local" }
    if ($IsWin) {
        $pkg = Get-AppxPackage -Name $MsixName -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($pkg) { $f.Installs.Add(@{ type = "Microsoft Store (MSIX)"; version = (ConvertFrom-MsixVersion ([string]$pkg.Version)); where = "package $MsixName $($pkg.Version)" }) }
        foreach ($base in @($env:LOCALAPPDATA, $env:ProgramFiles, ${env:ProgramFiles(x86)})) {
            if (-not $base) { continue }
            foreach ($sub in @("Mewlith", "Programs\Mewlith")) {
                if (Test-Path (Join-Path $base "$sub\Mewlith.exe")) { $f.Installs.Add(@{ type = "Windows installer (MSI/NSIS)"; version = ""; where = (Join-Path $base $sub) }) }
            }
        }
    }
    $cands = @()
    if ($env:MEWLITH_VENV) { $cands += , @($env:MEWLITH_VENV, "custom (MEWLITH_VENV)") }
    foreach ($v in @("MEWLITH_PYTHON", "AUTOMOTO_PYTHON")) {
        $pv = [Environment]::GetEnvironmentVariable($v)
        if ($pv) { $cands += , @((Split-Path (Split-Path $pv -Parent) -Parent), "custom ($v)") }
    }
    foreach ($d in @("mewlith", "automoto-ai")) {
        $how = if ($d -eq "mewlith") { "install script" } else { "legacy install script" }
        $cands += , @((Join-Path $local "$d\venv"), $how)
        $cands += , @((Join-Path $local "Packages\$MsixPfn\LocalCache\Local\$d\venv"), "$how (Store-virtualised)")
    }
    $cands += , @((Join-Path $HomeDir "pipx\venvs\mewlith"), "pipx")
    $cands += , @((Join-Path $HomeDir ".local\pipx\venvs\mewlith"), "pipx")
    foreach ($c in $cands) {
        $venv = $c[0]
        $py = Join-Path $venv "Scripts\python.exe"
        if (-not (Test-Path $py)) { $py = Join-Path $venv "bin/python" }
        if (-not (Test-Path $py)) { continue }
        $ver = ""; $root = ""
        foreach ($sp in @((Join-Path $venv "Lib\site-packages")) + @(Get-ChildItem (Join-Path $venv "lib") -Directory -ErrorAction SilentlyContinue | ForEach-Object { Join-Path $_.FullName "site-packages" })) {
            if (-not (Test-Path $sp)) { continue }
            foreach ($d in (Get-ChildItem $sp -Directory -ErrorAction SilentlyContinue)) {
                $m = [regex]::Match($d.Name, '^(?:mewlith|automoto_ai)-(.+)\.dist-info$')
                if ($m.Success) { $ver = $m.Groups[1].Value }
            }
            if (-not $root -and (Test-Path (Join-Path $sp "mewlith\__init__.py"))) { $root = Join-Path $sp "mewlith" }
        }
        $f.Installs.Add(@{ type = "engine ($($c[1]))"; version = $ver; where = $venv })
        if (-not $f.EnginePython) { $f.EnginePython = $py; $f.EngineVersion = $ver }
        if (-not $f.PackageRoot -and $root) { $f.PackageRoot = $root }
    }
    $here = if ($PackageDir) { $PackageDir } else { Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) "mewlith" }
    if ($PackageDir -and -not (Test-Path (Join-Path $here "skills_bundled")) -and (Test-Path (Join-Path $here "mewlith/skills_bundled"))) { $here = Join-Path $here "mewlith" }
    if ((Test-Path (Join-Path $here "skills_bundled")) -and (-not $f.PackageRoot -or $PackageDir)) {
        $f.PackageRoot = $here
        $pp = Join-Path (Split-Path $here -Parent) "pyproject.toml"
        if (Test-Path $pp) {
            $m = [regex]::Match((Read-Text $pp 20000), '(?m)^version\s*=\s*"([^"]+)"')
            $f.Installs.Add(@{ type = "source checkout"; version = $m.Groups[1].Value; where = (Split-Path $here -Parent) })
            if (-not $f.EngineVersion) { $f.EngineVersion = $m.Groups[1].Value }
        }
    }
    $f.Ffmpeg = Find-Exe "ffmpeg" @("%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe", "C:\ffmpeg\bin\ffmpeg.exe", "C:\Program Files\ffmpeg\bin\ffmpeg.exe", "%ProgramData%\chocolatey\bin\ffmpeg.exe", "%USERPROFILE%\scoop\shims\ffmpeg.exe")
    $f.Ffprobe = Find-Exe "ffprobe" @("%LOCALAPPDATA%\Microsoft\WinGet\Links\ffprobe.exe", "C:\ffmpeg\bin\ffprobe.exe", "C:\Program Files\ffmpeg\bin\ffprobe.exe", "%ProgramData%\chocolatey\bin\ffprobe.exe", "%USERPROFILE%\scoop\shims\ffprobe.exe")
}
function Get-RegistryPath {
    if ($Facts.PackageRoot) { $p = Join-Path $Facts.PackageRoot "skills_bundled\mewlith-director\data\engine_registry.json"; if (Test-Path $p) { return $p } }
    return ""
}
function Get-SettingValue([string]$Name, $Default = $null) { return (Get-Prop $Facts.Settings $Name $Default) }
function Test-ProviderKey([string]$Id) {
    foreach ($p in $Providers) { if ($p[0] -eq $Id) { foreach ($k in $p[2]) { if ($Facts.EnvKeys.ContainsKey($k) -and $Facts.EnvKeys[$k]) { return $true } } } }
    return $false
}

# ------------------------------------------------------------------------------------------ checks: install / running app
$InstallScriptCmd = "powershell -ExecutionPolicy Bypass -File scripts\install.ps1"
function Test-Install {
    $f = $Facts; $sec = $S.Install
    if ($f.Installs.Count -gt 0) {
        $shown = ($f.Installs | Select-Object -First 6 | ForEach-Object { "$($_.type)$(if ($_.version) { ' ' + $_.version }) at $($_.where)" }) -join "; "
        Add-Check "install.type" $sec "Mewlith install found" "PASS" $shown
    } else {
        Add-Check "install.type" $sec "Mewlith install found" "FAIL" "No Mewlith app or engine was found in the usual places." "Install Mewlith first (Microsoft Store, or the install script), then run the Doctor again. If it lives somewhere unusual, set MEWLITH_PYTHON to its python and re-run."
    }
    $app = @($f.Installs | Where-Object { $_.type -match '^(Microsoft|Windows installer|macOS)' })
    $eng = @($f.Installs | Where-Object { $_.version -and $_.type -match '^(engine|pip|source)' })
    $served = if ($f.Health) { [string](Get-Prop $f.Health "version" "") } else { "" }
    $f.AppVersion = if ($served) { $served } elseif ($eng.Count) { $eng[0].version } elseif ($app.Count -and $app[0].version) { $app[0].version } else { "" }
    if ($f.AppVersion) { Add-Check "install.version" $sec "Mewlith version" "PASS" "Running/installed version: $($f.AppVersion)" }
    else { Add-Check "install.version" $sec "Mewlith version" "WARN" "Could not read a version (nothing running and no engine metadata found)." "Open Mewlith once and run the Doctor again so it can read the version from the running app." }
    $old = @($eng | Where-Object { $k = ConvertTo-VersionKey $_.version; $k -and (Test-VersionLess $k @(5, 6, 1)) })
    if ($old.Count) { Add-Check "install.rename" $sec "Engine is from before the Mewlith rename" "FAIL" "Engine $($old[0].version) still opens the old AutoMoto AI window." "Update the engine: in the Mewlith app choose Install the local engine, or re-run the install script." $InstallScriptCmd }
    if ($app.Count -and $app[0].version -and $eng.Count) {
        $ka = ConvertTo-VersionKey $app[0].version; $ke = ConvertTo-VersionKey $eng[0].version
        if ($ka -and $ke -and (Test-VersionLess $ke $ka)) { Add-Check "install.match" $sec "App and engine versions agree" "WARN" "The app is $($app[0].version) but its engine is $($eng[0].version)." "Open Mewlith and use Install the local engine (it updates the engine to match the app)." }
        elseif ($ka -and $ke) { Add-Check "install.match" $sec "App and engine versions agree" "PASS" "App $($app[0].version), engine $($eng[0].version)." }
    }
    if ($f.EnginePython) {
        $venv = Split-Path (Split-Path $f.EnginePython -Parent) -Parent
        $cfg = Read-Text (Join-Path $venv "pyvenv.cfg") 20000
        $m = [regex]::Match($cfg, '(?im)^home\s*=\s*(.+)$')
        $homeOk = (-not $m.Success) -or (Test-Path $m.Groups[1].Value.Trim())
        $n = Invoke-Native $f.EnginePython @("--version") 15
        if (-not $homeOk) { Add-Check "install.venv" $sec "Engine Python environment" "FAIL" "The environment points at a Python that is gone ($($m.Groups[1].Value.Trim()))." "Re-run the install script; it rebuilds the environment. Your data in ~/.mewlith is kept." $InstallScriptCmd }
        elseif ($n.rc -ne 0) { Add-Check "install.venv" $sec "Engine Python environment" "FAIL" "The engine's python would not start." "Re-run the install script to rebuild it." $InstallScriptCmd }
        else { $pv = $n.out.Trim().Replace("Python ", ""); $f.Hw["engine_python"] = $pv; Add-Check "install.venv" $sec "Engine Python environment" "PASS" "$venv (Python $pv)" }
    } elseif ($app.Count) {
        Add-Check "install.venv" $sec "Engine Python environment" "WARN" "No engine environment found next to the app." "Open Mewlith and choose Install the local engine."
    }
    if (Test-Path -LiteralPath $f.DataDir) {
        $w = $true
        try { $null = Get-ChildItem -LiteralPath $f.DataDir -Force -ErrorAction Stop | Select-Object -First 1 } catch { $w = $false }
        Add-Check "data.dir" $sec "Data folder" $(if ($w) { "PASS" } else { "FAIL" }) "$($f.DataDir) ($($f.DataSource))" $(if ($w) { "" } else { "Give your user access to this folder." })
    } else { Add-Check "data.dir" $sec "Data folder" "INFO" "$($f.DataDir) does not exist yet ($($f.DataSource)). It is created the first time Mewlith runs." }
    if ($f.LegacyDir) { Add-Check "data.legacy" $sec "Old AutoMoto data folder" "INFO" "$($f.LegacyDir) is left over from before the rename; Mewlith copied it once and no longer uses it." }
}

function Get-PortOwner([int]$PortNo) {
    $n = Invoke-Native "netstat.exe" @("-ano", "-p", "tcp") 10
    foreach ($line in ($n.out -split "\r?\n")) {
        if ($line -match ":$PortNo\s+\S+\s+LISTENING") {
            $procId = ($line.Trim() -split "\s+")[-1]
            $name = (Get-Process -Id $procId -ErrorAction SilentlyContinue).ProcessName
            return "$(if ($name) { $name } else { 'pid ' + $procId }) (pid $procId) listening on $((($line.Trim() -split '\s+'))[1])"
        }
    }
    return "unknown (the system would not say without admin rights)"
}
function Test-Runtime {
    $f = $Facts; $sec = $S.Runtime
    $base = "http://127.0.0.1:$($f.Port)"
    $f.ServerUp = Test-TcpPort "127.0.0.1" $f.Port 1000
    if (-not $f.ServerUp) {
        Add-Check "server.port" $sec "Local server port $($f.Port)" "WARN" "Nothing is listening on 127.0.0.1:$($f.Port), so Mewlith is not running." "Open the Mewlith app (or run ``mewlith serve``), wait 10 seconds, then run the Doctor again to check the live app." "mewlith serve"
        return
    }
    Add-Check "server.port" $sec "Local server port $($f.Port)" "PASS" "Something is listening on 127.0.0.1:$($f.Port)."
    $j = $null; $code = 0
    try { $r = Invoke-Http "$base/api/health" -NoProxy; $code = $r.Status; if ($code -eq 200) { $j = $r.Body | ConvertFrom-Json } } catch { $null = $_ }
    if ($code -ne 200 -or -not $j -or -not (Get-Prop $j "ok" $false)) {
        Add-Check "server.health" $sec "Health endpoint /api/health" "FAIL" "Port $($f.Port) answered, but not like Mewlith (HTTP $(if ($code) { $code } else { 'no reply' })). Another program may be using it." "Close the other program using this port, or start Mewlith on another port with ``mewlith serve --port 8800``."
        return
    }
    $f.Health = $j
    $brand = [string](Get-Prop $j "brand" (Get-Prop $j "app" ""))
    if ($brand -match "(?i)automoto" -and $brand -notmatch "(?i)mewlith") { Add-Check "server.health" $sec "Health endpoint /api/health" "FAIL" "Answers as the old `"$brand`" (version $(Get-Prop $j 'version' '?'))." "An engine from before the rename is still running. Quit it (Task Manager > python.exe) and start the new Mewlith." }
    else { Add-Check "server.health" $sec "Health endpoint /api/health" "PASS" "$brand $(Get-Prop $j 'version' '') on $(Get-Prop $j 'os' '')." }
    $bad = @()
    foreach ($n in @("app.js", "copy.js", "director-storyboard.js")) {
        $c = 0; $len = 0
        try { $r = Invoke-Http "$base/static/$n" -NoProxy -Limit 2000000; $c = $r.Status; $len = $r.Body.Length } catch { $null = $_ }
        if ($c -ne 200 -or $len -lt 500) { $bad += "$n ($(if ($c) { $c } else { 'no reply' }))" }
    }
    if ($bad.Count) { Add-Check "server.static" $sec "Web files load (editor, transitions)" "FAIL" ("These did not load: " + ($bad -join ", ")) "Fully quit Mewlith and reopen it. If it persists, reinstall the engine (the web files ship inside it)." }
    else { Add-Check "server.static" $sec "Web files load (editor, transitions)" "PASS" "app.js, copy.js and director-storyboard.js all load." }
    Add-Check "server.process" $sec "What owns the port" "INFO" (Get-PortOwner $f.Port)
}

# ------------------------------------------------------------------------------------------ checks: local AI / media
function Test-LocalAi {
    $f = $Facts; $sec = $S.AI
    $offline = [bool](Get-SettingValue "offline" $false) -or ($env:MEWLITH_OFFLINE -match '^(1|true|yes|on)$')
    $root = Join-Path $f.DataDir "llama"
    $bin = ""
    if (Test-Path $root) {
        $hit = Get-ChildItem $root -Recurse -Depth 5 -Filter "llama-server.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($hit) { $bin = $hit.FullName }
    }
    $f.LlamaBinary = $bin
    $gdir = Join-Path $f.DataDir "models\gguf"
    $ggufs = @(); $parts = @()
    if (Test-Path $gdir) { $ggufs = @(Get-ChildItem $gdir -Filter *.gguf -File -ErrorAction SilentlyContinue); $parts = @(Get-ChildItem $gdir -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -in ".part", ".tmp" }) }
    $gm = Get-SettingValue "gguf_model" ""; $lm = Get-SettingValue "local_model" ""
    $wantsLocal = $offline -or [bool]$gm -or [bool]$lm
    if ($bin) {
        $n = Invoke-Native $bin @("--version") 15
        $m = [regex]::Match($n.out, 'version:\s*(\d+)')
        $f.LlamaVersion = if ($m.Success) { $m.Groups[1].Value } else { "" }
        if ($n.rc -notin 0, 1 -and -not $f.LlamaVersion) { Add-Check "ai.llamacpp" $sec "Built-in engine (llama.cpp)" "FAIL" "llama-server is there but will not start." "Reinstall it: Settings > Offline AI > Download the engine. A missing Visual C++ runtime is the usual cause." "winget install Microsoft.VCRedist.2015+.x64" }
        else { $backend = if ($bin -match "vulkan") { "GPU (Vulkan)" } else { "CPU" }; Add-Check "ai.llamacpp" $sec "Built-in engine (llama.cpp)" "PASS" "llama-server build $(if ($f.LlamaVersion) { $f.LlamaVersion } else { '?' }), $backend, at $(Split-Path $bin -Parent)" }
    } elseif ($wantsLocal) { Add-Check "ai.llamacpp" $sec "Built-in engine (llama.cpp)" "FAIL" "Offline AI is on or a built-in model is chosen, but the llama.cpp engine is not downloaded." "Open Settings > Offline AI and press Download the engine (needs internet once)." }
    else { Add-Check "ai.llamacpp" $sec "Built-in engine (llama.cpp)" "INFO" "Not downloaded yet. It is fetched the first time you turn on Offline AI." }
    if ($ggufs.Count -or $parts.Count -or $wantsLocal) {
        $bad = @()
        foreach ($g in $ggufs) {
            try { $fs = [IO.File]::OpenRead($g.FullName); $b = New-Object byte[] 4; $null = $fs.Read($b, 0, 4); $fs.Dispose() } catch { $bad += "$($g.Name) (unreadable)"; continue }
            if ([Text.Encoding]::ASCII.GetString($b) -ne "GGUF") { $bad += "$($g.Name) (not a GGUF file)" } elseif ($g.Length -lt 50000000) { $bad += "$($g.Name) (suspiciously small)" }
        }
        $total = 0; foreach ($g in $ggufs) { $total += $g.Length }
        $probs = @($bad) + @($parts | ForEach-Object { "unfinished download $($_.Name)" })
        $selMissing = $false
        if ($gm -is [string] -and $gm) {
            $idx = Read-Json (Join-Path $gdir "index.json")
            $fn = ""
            if ($idx.value) { $e = Get-Prop $idx.value $gm $null; if ($e) { $fn = [string](Get-Prop $e "file" "") } }
            if ($fn -and -not (Test-Path (Join-Path $gdir $fn))) { $selMissing = $true; $probs += "the model chosen in Settings ($gm) is not on disk" }
            elseif (-not $fn -and -not $ggufs.Count) { $selMissing = $true; $probs += "the model chosen in Settings ($gm) is not on disk" }
        }
        $detail = "$($ggufs.Count) model file(s), $(Format-Bytes $total)."
        if ($probs.Count) { Add-Check "ai.models" $sec "Built-in model files" $(if ($bad.Count -or $selMissing) { "FAIL" } else { "WARN" }) "$detail Problems: $($probs -join '; ')." "Delete the broken file and download the model again in Settings > Offline AI (the app re-checks its size)." }
        elseif ($ggufs.Count) { Add-Check "ai.models" $sec "Built-in model files" "PASS" $detail }
        else { Add-Check "ai.models" $sec "Built-in model files" $(if ($wantsLocal) { "FAIL" } else { "INFO" }) "No model downloaded yet.$(if ($wantsLocal) { ' Offline AI needs one.' })" $(if ($wantsLocal) { "Open Settings > Offline AI and pick a model (Qwen3 4B or 8B is a good start)." } else { "" }) }
        $big = 0; foreach ($g in $ggufs) { if ($g.Length -gt $big) { $big = $g.Length } }
        if ($Facts.Hw["ram_total"] -and $big -gt 0.8 * $Facts.Hw["ram_total"]) { Add-Check "ai.fit" $sec "Model fits in memory" "WARN" "The biggest model ($(Format-Bytes $big)) is more than 80% of your RAM ($(Format-Bytes $Facts.Hw['ram_total'])); it will swap or crash." "Pick a smaller model (4B-8B at Q4) in Settings > Offline AI." }
    }
    # Ollama
    $olPort = 11434
    if ($env:OLLAMA_HOST -match ':(\d+)$') { $olPort = [int]$Matches[1] }
    $olBin = Find-Exe "ollama" @("%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    $olModels = @()
    if (Test-TcpPort "127.0.0.1" $olPort 1000) {
        try { $r = Invoke-Http "http://127.0.0.1:$olPort/api/tags" -NoProxy; if ($r.Status -eq 200) { $olModels = @(($r.Body | ConvertFrom-Json).models | ForEach-Object { $_.name }) } } catch { $null = $_ }
        $f.Cfg["ollama_running"] = $true
        Add-Check "ai.ollama" $sec "Ollama" $(if ($olModels.Count) { "PASS" } else { "WARN" }) "Running on port $olPort with $($olModels.Count) model(s)$(if ($olModels.Count) { ': ' + (($olModels | Select-Object -First 6) -join ', ') })." $(if ($olModels.Count) { "" } else { "Download a model, for example:" }) $(if ($olModels.Count) { "" } else { "ollama pull qwen3:4b" })
    } elseif ($olBin) { Add-Check "ai.ollama" $sec "Ollama" "INFO" "Installed ($olBin) but not running." "Start it by opening the Ollama app, or run:" "ollama serve" }
    else { Add-Check "ai.ollama" $sec "Ollama" "INFO" "Not installed (optional). It is a free alternative local engine: https://ollama.com/download" }
    $f.Hw["ollama_models"] = $olModels
    $lmModels = @()
    if (Test-TcpPort "127.0.0.1" 1234 1000) {
        try { $r = Invoke-Http "http://127.0.0.1:1234/v1/models" -NoProxy; if ($r.Status -eq 200) { $lmModels = @(($r.Body | ConvertFrom-Json).data | ForEach-Object { $_.id }) } } catch { $null = $_ }
        Add-Check "ai.lmstudio" $sec "LM Studio server" $(if ($lmModels.Count) { "PASS" } else { "WARN" }) "Running on port 1234 with $($lmModels.Count) model(s)." $(if ($lmModels.Count) { "" } else { "Load a model in LM Studio and start the local server." })
    } elseif (Test-Path (Join-Path $HomeDir ".lmstudio")) { Add-Check "ai.lmstudio" $sec "LM Studio server" "INFO" "LM Studio is installed but its local server is off (optional)." }
    $f.Cfg["lmstudio_running"] = ($lmModels.Count -gt 0)
    $url = $env:LOCAL_LLM_URL
    if (-not $url -and $f.EnvFile) { $url = (Read-DotEnv $f.EnvFile)["LOCAL_LLM_URL"] }
    if ($url -match '^https?://([^/:]+)(?::(\d+))?') {
        $h = $Matches[1]; $pt = if ($Matches[2]) { [int]$Matches[2] } else { 80 }
        $up = Test-TcpPort $h $pt 1500
        $f.Cfg["local_url"] = $up
        Add-Check "ai.localurl" $sec "LOCAL_LLM_URL server" $(if ($up) { "PASS" } else { "FAIL" }) "${h}:$pt $(if ($up) { 'answers' } else { 'does not answer' })." $(if ($up) { "" } else { "Start that server, or remove LOCAL_LLM_URL from your .env." })
    }
    $f.Cfg["builtin_ready"] = [bool]($bin -and $ggufs.Count)
}

function Test-Media {
    $f = $Facts; $sec = $S.Media
    $fix = "winget install Gyan.FFmpeg"
    foreach ($t in @(@("ffmpeg", $f.Ffmpeg), @("ffprobe", $f.Ffprobe))) {
        $name = $t[0]; $path = $t[1]
        if (-not $path) { Add-Check "media.$name" $sec $name "FAIL" "$name was not found, so Make a video cannot cut, mix or export." "Install FFmpeg (it includes ffprobe), then reopen Mewlith so it re-detects it." $fix; continue }
        $n = Invoke-Native $path @("-version") 15
        $m = [regex]::Match($n.out, 'version\s+(\S+)')
        if ($n.rc -ne 0 -or -not $m.Success) { Add-Check "media.$name" $sec $name "FAIL" "$name is at $path but did not run." "Reinstall FFmpeg." $fix; continue }
        if ($name -eq "ffmpeg") { $f.Hw["ffmpeg_version"] = $m.Groups[1].Value; $mm = [regex]::Match($m.Groups[1].Value, '^n?(\d+)\.(\d+)'); if ($mm.Success) { $f.Hw["ffmpeg_mm"] = @([int]$mm.Groups[1].Value, [int]$mm.Groups[2].Value, 0) } }
        Add-Check "media.$name" $sec $name "PASS" "$name $($m.Groups[1].Value) ($path)"
    }
    if ($f.Ffmpeg) {
        $filt = (Invoke-Native $f.Ffmpeg @("-hide_banner", "-filters") 20).out
        $enc = (Invoke-Native $f.Ffmpeg @("-hide_banner", "-encoders") 20).out
        $miss = @()
        if ($filt -notmatch '\sxfade\s') { $miss += "xfade filter (transitions: dissolve, wipe, slide, fade)" }
        if ($filt -notmatch '\sacrossfade\s') { $miss += "acrossfade filter (audio crossfades)" }
        if ($enc -notmatch 'libx264') { $miss += "libx264 encoder (MP4 export)" }
        if ($enc -notmatch '\saac\s') { $miss += "aac encoder (sound in MP4)" }
        $hard = @($miss | Where-Object { $_ -match "xfade|libx264" }).Count -gt 0
        Add-Check "media.features" $sec "FFmpeg has what Director needs" $(if ($hard) { "FAIL" } elseif ($miss.Count) { "WARN" } else { "PASS" }) $(if ($miss.Count) { "Missing: " + ($miss -join "; ") } else { "xfade, acrossfade, libx264 and aac are all present." }) $(if ($miss.Count) { "Install a full FFmpeg build (the Gyan.FFmpeg build includes everything)." } else { "" }) $(if ($miss.Count) { $fix } else { "" })
    }
    if ($f.EnginePython) {
        $n = Invoke-Native $f.EnginePython @("-c", "import importlib.util as u;print(u.find_spec('numpy') is not None)") 20
        $has = $n.out -match "True"
        Add-Check "media.numpy" $sec "numpy (colour match and LUTs)" $(if ($has) { "PASS" } else { "WARN" }) $(if ($has) { "numpy is installed in the engine." } else { "numpy is missing, so colour matching and LUTs are off (the rest of Director works)." }) $(if ($has) { "" } else { "Install it into the engine environment:" }) $(if ($has) { "" } else { "`"$($f.EnginePython)`" -m pip install numpy" })
    }
}

# ------------------------------------------------------------------------------------------ checks: Director
function Get-PinGroups {
    # engine id -> @{ groups = @(@(folder, files)); alts = @{ name = @(folder, files) }; voices = @(folder, names) }
    $out = @{}
    if (-not $Facts.PackageRoot) { return $out }
    $data = Join-Path $Facts.PackageRoot "skills_bundled\mewlith-director\data"
    $eng = (Read-Json (Join-Path $data "engines.json")).value
    $voices = (Read-Json (Join-Path $data "voices.json")).value
    $vis = (Read-Json (Join-Path $data "visual_models.json")).value
    if ($eng -and (Get-Prop $eng "kokoro")) {
        $k = $eng.kokoro
        $out["kokoro"] = @{ groups = @(, @([string]$k.id, $k.files)); alts = @{}; voices = @([string]$k.id, $k.voices) }
    }
    if ($eng -and (Get-Prop $eng "whisper")) {
        $alts = @{}
        foreach ($p in $eng.whisper.sizes.PSObject.Properties) { $alts[$p.Name] = @([string]$p.Value.id, $p.Value.files) }
        $out["whisper"] = @{ groups = @(); alts = $alts }
    }
    $ve = if ($voices) { Get-Prop $voices "engines" } else { $null }
    if ($ve) {
        if (Get-Prop $ve "canora") {
            $alts = @{}
            foreach ($p in $ve.canora.models.PSObject.Properties) { $alts[$p.Name] = @([string]$p.Value.id, $p.Value.files) }
            $out["canora"] = @{ groups = @(); alts = $alts }
        }
        if (Get-Prop $ve "piper") {
            $alts = @{}
            foreach ($p in $ve.piper.voices.PSObject.Properties) { $alts[$p.Name] = @([string]$ve.piper.id, $p.Value.files) }
            $out["piper"] = @{ groups = @(); alts = $alts }
        }
        if (Get-Prop $ve "parler") {
            $pa = $ve.parler
            $out["parler"] = @{ groups = @(@([string]$pa.id, $pa.files), @([string]$pa.tokenizer.id, $pa.tokenizer.files)); alts = @{} }
        }
    }
    foreach ($name in @("flux", "wan")) {
        if ($vis -and (Get-Prop $vis $name)) {
            $v = $vis.$name; $alts = @{}
            foreach ($p in $v.quants.PSObject.Properties) { $alts[$p.Name] = @([string]$p.Value.id, $p.Value.files) }
            $out[$name] = @{ groups = @(, @([string]$v.base.id, $v.base.files)); alts = $alts }
        }
    }
    return $out
}
function Get-GroupState([string]$Root, $Files) {
    $ok = 0; $total = 0; $wrong = @()
    foreach ($p in $Files.PSObject.Properties) {
        $total++
        $fp = Join-Path $Root ($p.Name -replace "/", "\")
        if (-not (Test-Path -LiteralPath $fp -PathType Leaf)) { continue }
        $size = (Get-Item -LiteralPath $fp).Length
        $pin = Get-Prop $p.Value "size" $null
        if ($null -ne $pin -and $size -ne [long]$pin) { $wrong += $p.Name } else { $ok++ }
    }
    return @{ ok = $ok; total = $total; wrong = $wrong }
}
function Get-EngineStates {
    $root = Join-Path $Facts.DataDir "director\models"
    $res = @{}
    $pins = Get-PinGroups
    foreach ($eid in $pins.Keys) {
        $spec = $pins[$eid]; $ok = 0; $total = 0; $wrong = @(); $ready = @(); $partial = 0
        foreach ($g in $spec.groups) { $s = Get-GroupState (Join-Path $root $g[0]) $g[1]; $ok += $s.ok; $total += $s.total; $wrong += @($s.wrong | ForEach-Object { "$($g[0])/$_" }) }
        foreach ($a in $spec.alts.Keys) {
            $g = $spec.alts[$a]; $s = Get-GroupState (Join-Path $root $g[0]) $g[1]
            $wrong += @($s.wrong | ForEach-Object { "$($g[0])/$_" })
            if ($s.total -gt 0 -and $s.ok -eq $s.total) { $ready += $a } elseif ($s.ok -gt 0) { $partial++ }
        }
        $voiceCount = 0
        if ($spec.ContainsKey("voices")) { $vr = Join-Path $root $spec.voices[0]; foreach ($vp in $spec.voices[1].PSObject.Properties) { if (Test-Path (Join-Path $vr "voices\$($vp.Name).pt")) { $voiceCount++ } } }
        $baseReady = ($total -gt 0 -and $ok -eq $total)
        $hasAlts = $spec.alts.Count -gt 0
        $isReady = if ($hasAlts -and $eid -in @("flux", "wan")) { $baseReady -and $ready.Count -gt 0 } elseif ($hasAlts) { $ready.Count -gt 0 -and ($total -eq 0 -or $baseReady) } else { $baseReady }
        $any = ($ok -gt 0) -or ($ready.Count -gt 0) -or ($partial -gt 0)
        $res[$eid] = @{ ready = $isReady; partial = ($any -and -not $isReady); ok = $ok; total = $total; ready_alts = $ready; wrong = $wrong; voices = $voiceCount }
    }
    return $res
}
$script:EngineStatesCache = $null
function Get-CachedEngineStates { if ($null -eq $script:EngineStatesCache) { $script:EngineStatesCache = Get-EngineStates }; return $script:EngineStatesCache }

function Test-Director {
    $f = $Facts; $sec = $S.Director
    $rp = Get-RegistryPath
    if (-not $rp) { Add-Check "director.registry" $sec "Engine registry (licence gate)" "WARN" "Could not find data/engine_registry.json inside the installed Mewlith package." "This is normal if no engine is installed yet. Otherwise reinstall the engine, or pass -PackageDir to the folder that holds skills_bundled."; return }
    $rr = Read-Json $rp
    if ($rr.error -or -not $rr.value -or -not (Get-Prop $rr.value "engines")) { Add-Check "director.registry" $sec "Engine registry (licence gate)" "FAIL" "engine_registry.json is $(if ($rr.error) { $rr.error } else { 'missing its engines list' })." "Reinstall the engine; do not edit this file by hand (it is the licence gate)."; return }
    $reg = $rr.value; $engines = $reg.engines.PSObject.Properties
    $cnt = @{}; foreach ($e in $engines) { $v = [string]$e.Value.verdict; $cnt[$v] = 1 + $(if ($cnt.ContainsKey($v)) { $cnt[$v] } else { 0 }) }
    Add-Check "director.registry" $sec "Engine registry (licence gate)" "PASS" "$(@($engines).Count) engines known (schema $($reg.schema), checked $($reg.checked)): $((($cnt.Keys | Sort-Object) | ForEach-Object { "$($cnt[$_]) $_" }) -join ', ')."
    if ($env:MEWLITH_ENGINE_REGISTRY -eq "legacy") { Add-Check "director.legacy" $sec "Registry dispatch mode" "INFO" "MEWLITH_ENGINE_REGISTRY=legacy is set: the built-in engine list is used (the licence gate still runs)." }
    $states = Get-CachedEngineStates
    $core = @{ kokoro = "narration"; whisper = "captions" }
    foreach ($ep in $engines) {
        $eid = $ep.Name; $e = $ep.Value
        if ($e.status -ne "active") { continue }
        $lic = "$($e.name) licence $($e.licence), verdict $($e.verdict)"
        $cond = if ($e.verdict -eq "COND") { " Needs you to accept its conditions before first use." } else { "" }
        if (-not $states.ContainsKey($eid)) { Add-Check "engine.$eid" $sec $e.name "INFO" "$lic. Could not read its file list from the package."; continue }
        $st = $states[$eid]
        if ($st.ready) {
            $extra = if ($st.voices) { " ($($st.voices) voices)" } elseif ($st.ready_alts.Count) { " ($((@($st.ready_alts) | Select-Object -First 6) -join ', '))" } else { "" }
            Add-Check "engine.$eid" $sec $e.name "PASS" "Installed$extra. $lic.$cond"
        } elseif ($st.partial) {
            Add-Check "engine.$eid" $sec $e.name "WARN" "Download incomplete or damaged ($($st.ok) of $($st.total) pinned files OK$(if ($st.wrong.Count) { ', wrong size: ' + (($st.wrong | Select-Object -First 3) -join ', ') })). $lic." "Run the download again from Make a video > Engines; it only fetches what is missing and checks the SHA-256."
        } else {
            $isCore = $core.ContainsKey($eid)
            Add-Check "engine.$eid" $sec $e.name $(if ($isCore) { "WARN" } else { "INFO" }) "Not downloaded $(if ($isCore) { '(needed for ' + $core[$eid] + ')' } else { '(optional)' }). $lic.$cond" $(if ($isCore) { "Make a video > Engines > Download $($e.name)." } else { "" })
        }
    }
    $dpy = Join-Path $f.DataDir "director\env\Scripts\python.exe"
    $vpy = Join-Path $f.DataDir "director\visual-env\Scripts\python.exe"
    $use = if (Test-Path $dpy) { $dpy } else { $f.EnginePython }
    if ($use) {
        $n = Invoke-Native $use @("-c", "import importlib.util as u,json;print(json.dumps({n:u.find_spec(n) is not None for n in ['kokoro','faster_whisper','torch','numpy']}))") 30
        $have = $null
        try { $have = ($n.out.Trim() -split "\r?\n")[-1] | ConvertFrom-Json } catch { $null = $_ }
        if ($have) {
            $miss = @("kokoro", "faster_whisper" | Where-Object { -not (Get-Prop $have $_ $false) })
            $which = if ($use -eq $dpy) { "Director environment" } else { "engine Python" }
            $modelsReady = (($states.ContainsKey("kokoro") -and $states["kokoro"].ready) -or ($states.ContainsKey("whisper") -and $states["whisper"].ready))
            if ($miss.Count -and $modelsReady) { Add-Check "director.python" $sec "Narration/caption packages" "WARN" "Models are downloaded but the $which lacks: $($miss -join ', ')." "Install them into the Director environment (Make a video > Engines shows the exact lines)." }
            else { Add-Check "director.python" $sec "Narration/caption packages" $(if ($miss.Count) { "INFO" } else { "PASS" }) "${which}: kokoro $(if (Get-Prop $have 'kokoro' $false) { 'yes' } else { 'no' }), faster-whisper $(if (Get-Prop $have 'faster_whisper' $false) { 'yes' } else { 'no' }), torch $(if (Get-Prop $have 'torch' $false) { 'yes' } else { 'no' })." }
        }
    }
    Add-Check "director.visualenv" $sec "Picture engine environment" "INFO" "visual-env $(if (Test-Path $vpy) { 'present' } else { 'not created yet (only needed for AI stills and clips on an NVIDIA GPU)' })."
    if ($f.PackageRoot) {
        $sk = Join-Path $f.PackageRoot "skills_bundled\mewlith-director"
        if (Test-Path $sk) {
            $need = @("assemble.py", "narrate.py", "transcribe.py", "validate_shotlist.py", "qc_check.py", "make_visuals.py", "mix_audio.py", "burn_captions.py", "sync_check.py", "motion_check.py", "_registry.py")
            $miss = @($need | Where-Object { -not (Test-Path (Join-Path $sk "scripts\$_")) }); $badJson = @()
            foreach ($rel in @("data\engines.json", "data\voices.json", "data\visual_models.json", "data\presets.json", "templates\example_shotlist.json", "schema\shotlist.schema.json")) {
                $p = Join-Path $sk $rel
                if (Test-Path $p) { if ((Read-Json $p).error) { $badJson += $rel } } else { $miss += $rel }
            }
            if ($miss.Count -or $badJson.Count) { Add-Check "director.assets" $sec "Director scripts, templates and data" "FAIL" "Missing: $(if ($miss.Count) { $miss -join ', ' } else { 'none' }). Damaged: $(if ($badJson.Count) { $badJson -join ', ' } else { 'none' })." "Reinstall the engine; these files ship inside it." }
            else { Add-Check "director.assets" $sec "Director scripts, templates and data" "PASS" "All $($need.Count) scripts, data files, schema and the example shot list are present and valid." }
        }
        $ov = Join-Path $f.DataDir "skills\mewlith-director"
        if (Test-Path $ov) { Add-Check "director.override" $sec "Your own Director skill overrides the built-in one" "WARN" "$ov shadows the bundled skill, so fixes shipped in updates to the Director instructions are not used." "Rename that folder to try the built-in version (the Doctor does not touch it)." "Rename-Item `"$ov`" mewlith-director.off" }
        $js = Join-Path $f.PackageRoot "web\static\director-storyboard.js"
        if (Test-Path $js) {
            $text = Read-Text $js 3000000
            $missT = @("dissolve", "fade_black", "fade_white", "wipe_left", "wipe_right", "slide_left", "slide_right" | Where-Object { -not $text.Contains($_) })
            Add-Check "director.transitions" $sec "Transitions in the clip editor" $(if ($missT.Count) { "FAIL" } else { "PASS" }) $(if ($missT.Count) { "The editor file is missing: $($missT -join ', ')" } else { "All 7 transitions (plus cut) are in the editor; exports render them with FFmpeg xfade (see the Video tools check)." }) $(if ($missT.Count) { "Reinstall the engine." } else { "" })
        } else { Add-Check "director.transitions" $sec "Transitions in the clip editor" "FAIL" "web/static/director-storyboard.js is missing from the package." "Reinstall the engine." }
    }
}

# ------------------------------------------------------------------------------------------ checks: settings / network / logs
function Test-Config {
    $f = $Facts; $sec = $S.Config; $st = $f.Settings
    if (Test-Path -LiteralPath $f.SettingsFile) {
        if ($f.SettingsError) { Add-Check "cfg.settings" $sec "settings.json" "FAIL" "$($f.SettingsFile) is $($f.SettingsError)." "Close Mewlith and rename the file (Mewlith recreates it with defaults)." "Rename-Item `"$($f.SettingsFile)`" settings.json.bad" }
        else {
            $probs = @()
            foreach ($k in @("provider_order", "allowed_roots")) { $v = Get-Prop $st $k $null; if ($null -ne $v -and $v -is [string]) { $probs += "$k should be a list" } }
            foreach ($k in @("offline", "auto_memory")) { $v = Get-Prop $st $k $null; if ($null -ne $v -and $v -isnot [bool]) { $probs += "$k should be true or false" } }
            $acc = Get-Prop $st "accent" $null
            if ($null -ne $acc -and [string]$acc -notmatch '^#[0-9A-Fa-f]{6}$') { $probs += "accent is not #rrggbb" }
            $order = Get-Prop $st "provider_order" $null
            if ($order -is [array]) { $unk = @($order | Where-Object { $ProviderIds -notcontains [string]$_ }); if ($unk.Count) { $probs += "provider_order has unknown provider(s): $(($unk | Select-Object -First 4) -join ', ')" } }
            foreach ($k in @("task_models", "ai_models", "model_picks", "tasks", "task_providers")) {
                $v = Get-Prop $st $k $null
                if ($v -is [pscustomobject]) {
                    foreach ($p in $v.PSObject.Properties) {
                        $pid2 = if ($p.Value -is [pscustomobject]) { [string](Get-Prop $p.Value "provider" "") } else { [string]$p.Value }
                        if ($pid2 -and $ProviderIds -notcontains $pid2 -and $pid2 -notin @("auto", "builtin", "built-in", "default")) { $probs += "$k.$($p.Name) names an unknown provider ($pid2)" }
                    }
                }
            }
            $cnt = @($st.PSObject.Properties).Count
            Add-Check "cfg.settings" $sec "settings.json" $(if ($probs.Count) { "WARN" } else { "PASS" }) $(if ($probs.Count) { "Readable, but: $($probs -join '; ')." } else { "Valid JSON, $cnt settings." }) $(if ($probs.Count) { "Open Settings > AI and pick the provider again; the file is rewritten for you." } else { "" })
        }
    } else { Add-Check "cfg.settings" $sec "settings.json" "INFO" "No settings file yet: this is a fresh install (it starts in Offline mode)." }
    $usable = @{}
    foreach ($p in $Providers) { if (-not $p[6]) { $usable[$p[0]] = (Test-ProviderKey $p[0]) } }
    $usable["ollama"] = [bool]($f.Cfg["ollama_running"] -and $f.Hw["ollama_models"].Count)
    $usable["local"] = [bool]($f.Cfg["builtin_ready"] -or $f.Cfg["local_url"] -or $f.Cfg["lmstudio_running"])
    foreach ($k in $usable.Keys) { $f.Cfg["p_$k"] = $usable[$k] }
    $jobs = @(@("chat", "Chat and writing", 0), @("agent", "Agent (tool use)", 4), @("vision", "Reading pictures", 5), @("director", "Video planning (shot lists, edits)", 0))
    foreach ($j in $jobs) {
        $cands = @($Providers | Where-Object { $usable[$_[0]] -and ($j[2] -eq 0 -or $_[$j[2]]) })
        $title = "AI for: $($j[1])"
        if ($cands.Count -ge 2) { Add-Check "cfg.task.$($j[0])" $sec $title "PASS" "$($cands.Count) options ready: $((@($cands | Select-Object -First 5 | ForEach-Object { $_[1] })) -join ', ') (automatic failover)." }
        elseif ($cands.Count -eq 1) { Add-Check "cfg.task.$($j[0])" $sec $title "WARN" "Only $($cands[0][1]) can do this, so there is no failover if it is busy or offline." "Add a second free provider key (Groq, Gemini and NVIDIA NIM have free tiers) or a local model in Settings > AI." }
        else {
            $fix = if ($j[0] -eq "vision") { "Pictures need a cloud vision model: add GEMINI_API_KEY, GROQ_API_KEY or NVIDIA_API_KEY (all have free tiers)." } else { "Add a free key (for example GEMINI_API_KEY or GROQ_API_KEY in ~/.mewlith/.env) or download a built-in model in Settings > Offline AI." }
            Add-Check "cfg.task.$($j[0])" $sec $title "FAIL" "Nothing is set up to do this job." $fix
        }
    }
    if ($f.EnvFile) { Add-Check "cfg.env" $sec "Keys file (.env)" "INFO" "$($f.EnvFile) holds $((Read-DotEnv $f.EnvFile).Count) setting(s); $(@($f.EnvFileKeys.Values | Where-Object { $_ }).Count) look like real keys (names only, values are never read out)." }
}
function Test-Network {
    $f = $Facts; $sec = $S.Net
    if ($NoNetwork) { Add-Check "net.skipped" $sec "Network checks" "INFO" "Skipped because of -NoNetwork."; return }
    $hosts = @(@("github.com", "GitHub (updates, downloads)", $false, ""), @("huggingface.co", "Hugging Face (model downloads)", $false, ""))
    foreach ($p in $Providers) { if (-not $p[6] -and (Test-ProviderKey $p[0])) { $hosts += , @($p[3], "$($p[1]) (your provider)", $true, $p[0]) } }
    $px = @("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY" | Where-Object { [Environment]::GetEnvironmentVariable($_) })
    if ($px.Count) { Add-Check "net.proxy" $sec "Proxy" "INFO" "A proxy is set ($($px -join ', ')); checks below go through it." }
    foreach ($h in $hosts) {
        $id = if ($h[3]) { $h[3] } else { $h[0].Split(".")[0] }
        $sw = [Diagnostics.Stopwatch]::StartNew()
        try {
            $r = Invoke-Http "https://$($h[0])/" "HEAD" ($TimeoutSec + 2)
            if ($r.Headers["date"] -and (-not $f.Hw["server_date"] -or $h[0] -eq "github.com")) { $f.Hw["server_date"] = $r.Headers["date"] }
            Add-Check "net.$id" $sec $h[1] "PASS" "https://$($h[0]) answered (HTTP $($r.Status), $($sw.ElapsedMilliseconds) ms). No key was sent."
        } catch {
            Add-Check "net.$id" $sec $h[1] $(if ($h[2]) { "FAIL" } else { "WARN" }) "Could not reach https://$($h[0]) ($((Get-Redacted $_.Exception.Message).Substring(0, [Math]::Min(80, $_.Exception.Message.Length))))." $(if ($h[2]) { "Check your internet, VPN, proxy or firewall; this provider will be skipped until it works." } else { "Needed only for updates and model downloads; Mewlith works offline without it." })
        }
    }
}
$ErrorRe = '(?i)\b(traceback|exception|fatal|panic|error|failed|unable to|out of memory|cuda error|segmentation fault|access is denied|permission denied|no such file|address already in use|ssl:|certificate)\b'
$NoiseRe = '(?i)\b(0 errors?|errors?: 0|no errors?)\b'
function Get-LogFixText([string[]]$Hits) {
    $t = ($Hits | Select-Object -Last 6) -join " "; $t = $t.ToLower()
    if ($t -match "out of memory|cuda error") { return "The GPU or RAM ran out: pick a smaller model or lower the video resolution, and close other GPU programs." }
    if ($t -match "address already in use") { return "Another program holds the port. Quit the old Mewlith (Task Manager > python.exe) and start again." }
    if ($t -match "permission denied|access is denied") { return "A folder is locked. Close programs using Mewlith's files, and make sure the data folder is writable." }
    if ($t -match "certificate|ssl") { return "A secure connection failed: check the PC clock and time zone, antivirus HTTPS scanning, or a company proxy." }
    if ($t -match "no such file") { return "A file Mewlith expected is missing. Reinstall the engine, or re-download the model named in the log." }
    return "Read the lines above in the log file; if they repeat, share the Doctor report (-Json) when you ask for help."
}
function Test-Logs {
    $f = $Facts; $sec = $S.Logs
    $local = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HomeDir "AppData\Local" }
    $cands = @()
    $ld = Join-Path $f.DataDir "logs"
    if (Test-Path $ld) { $cands += Get-ChildItem $ld -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -in ".log", ".txt" } }
    if (Test-Path (Join-Path $f.DataDir "routines.log")) { $cands += Get-Item (Join-Path $f.DataDir "routines.log") }
    foreach ($d in @((Join-Path $local "com.ymmiah.mewlith\logs"), (Join-Path $local "Packages\$MsixPfn\LocalCache\Local\com.ymmiah.mewlith\logs"))) {
        if (Test-Path $d) { $cands += Get-ChildItem $d -Filter *.log -File -ErrorAction SilentlyContinue }
    }
    $files = @($cands | Sort-Object LastWriteTime -Descending | Select-Object -First 8)
    $f.Logs = $files
    if (-not $files.Count) { Add-Check "logs.none" $sec "Log files" "INFO" "No log files yet (they appear after Mewlith has run and had something to say)."; return }
    foreach ($p in $files) {
        $lines = Get-TailLines $p.FullName $LogLines
        $hits = @($lines | Where-Object { $_ -match $ErrorRe -and $_ -notmatch $NoiseRe })
        $age = ([datetime]::Now - $p.LastWriteTime).TotalDays
        $id = "logs." + ($p.Name -replace '\W+', '_')
        if ($hits.Count -and $age -le 7) {
            $sample = (($hits | Select-Object -Last 3 | ForEach-Object { $x = (Get-Redacted $_.Trim()); $x.Substring(0, [Math]::Min(170, $x.Length)) }) -join "; ")
            Add-Check $id $sec "Log: $($p.Name)" "WARN" ("{0} error-like line(s) in the last {1} lines (file changed {2:N1} days ago). Latest: {3}" -f $hits.Count, $LogLines, $age, $sample) (Get-LogFixText $hits)
        } elseif ($p.Length -gt 500MB) { Add-Check $id $sec "Log: $($p.Name)" "WARN" "The log is $(Format-Bytes $p.Length)." "Close Mewlith and delete or archive this log file; it is only a record." }
        else { Add-Check $id $sec "Log: $($p.Name)" "PASS" "No errors in the last $([Math]::Min($LogLines, $lines.Count)) lines$(if ($hits.Count) { ' (old errors exist, last change {0:N0} days ago)' -f $age })." }
    }
}

# ------------------------------------------------------------------------------------------ checks: hardware
function Get-GpuList {
    $gpus = @()
    $smi = Find-Exe "nvidia-smi" @("C:\Windows\System32\nvidia-smi.exe", "C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe")
    if ($smi) {
        $n = Invoke-Native $smi @("--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits") 15
        if ($n.rc -eq 0) { foreach ($line in ($n.out.Trim() -split "\r?\n")) { $p = $line.Split(",") | ForEach-Object { $_.Trim() }; if ($p.Count -ge 3 -and $p[1] -match '^[\d.]+$') { $gpus += @{ vendor = "NVIDIA"; name = $p[0]; vram_mb = [int][double]$p[1]; driver = $p[2]; driver_date = ""; capped = $false } } } }
    }
    if ($IsWin) {
        foreach ($g in @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue)) {
            $name = [string]$g.Name
            $dd = ""; if ($g.DriverDate) { $dd = ([datetime]$g.DriverDate).ToString("yyyy-MM-dd") }
            $existing = @($gpus | Where-Object { $_.name -eq $name })
            if ($existing.Count) { $existing[0].driver_date = $dd; continue }
            if ($name -match "(?i)microsoft basic|remote|virtual") { continue }
            $vendor = if ($g.AdapterCompatibility) { ([string]$g.AdapterCompatibility).Split(" ")[0] } else { "unknown" }
            $mb = 0; if ($g.AdapterRAM -gt 0) { $mb = [int]($g.AdapterRAM / 1MB) }
            $gpus += @{ vendor = $vendor; name = $name; vram_mb = $mb; driver = [string]$g.DriverVersion; driver_date = $dd; capped = $true }
        }
    }
    return $gpus
}
function Test-Hardware {
    $f = $Facts; $sec = $S.HW
    $total = 0; $avail = 0
    try { $os = Get-CimInstance Win32_OperatingSystem; $total = [double]$os.TotalVisibleMemorySize * 1KB; $avail = [double]$os.FreePhysicalMemory * 1KB } catch { $null = $_ }
    $f.Hw["ram_total"] = $total
    if ($total -gt 0) {
        $gb = $total / 1GB; $st = if ($gb -ge 15) { "PASS" } elseif ($gb -ge 7.5) { "WARN" } else { "FAIL" }
        Add-Check "hw.ram" $sec "Memory (RAM)" $st ("{0:N1} GB total, {1:N1} GB free right now." -f $gb, ($avail / 1GB)) $(if ($st -eq "PASS") { "" } else { "Local AI and video editing want 16 GB. With less, use small models (4B) and close other apps." })
    } else { Add-Check "hw.ram" $sec "Memory (RAM)" "INFO" "Could not read the amount of RAM." }
    $cpu = ""; try { $cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name } catch { $null = $_ }
    Add-Check "hw.cpu" $sec "Processor" "INFO" "$($env:PROCESSOR_ARCHITECTURE), $([Environment]::ProcessorCount) logical cores, $(if ($cpu) { $cpu.Trim() } else { 'unknown model' })."
    $probe = $f.DataDir
    while ($probe -and -not (Test-Path $probe)) { $probe = Split-Path $probe -Parent }
    try {
        $drive = New-Object IO.DriveInfo ((Get-Item $probe).PSDrive.Root)
        $gb = $drive.AvailableFreeSpace / 1GB; $st = if ($gb -ge 20) { "PASS" } elseif ($gb -ge 5) { "WARN" } else { "FAIL" }
        Add-Check "hw.disk" $sec "Free disk space" $st ("{0:N1} GB free of {1:N0} GB on the drive that holds {2}." -f $gb, ($drive.TotalSize / 1GB), $probe) $(if ($st -eq "PASS") { "" } else { "Models are big (a video model is 10-25 GB). Free up space or move the data folder with MEWLITH_DATA_DIR." })
    } catch { Add-Check "hw.disk" $sec "Free disk space" "INFO" "Could not read the disk size." }
    $gpus = @(Get-GpuList)
    $f.Hw["gpus"] = $gpus
    if (-not $gpus.Count) { Add-Check "hw.gpu" $sec "Graphics card (GPU)" "WARN" "No GPU was detected (or its tools are not installed)." "Mewlith still works on the CPU: small local models and Ken Burns zoom for video. An NVIDIA GPU with 6+ GB unlocks AI video clips."; return }
    $best = $gpus | Sort-Object { $_.vram_mb } -Descending | Select-Object -First 1
    $desc = (($gpus | Select-Object -First 3 | ForEach-Object { "$($_.vendor) $($_.name), $(if ($_.vram_mb) { '{0:N1} GB VRAM' -f ($_.vram_mb / 1024) } else { 'VRAM unknown' }), driver $(if ($_.driver) { $_.driver } else { '?' })$(if ($_.driver_date) { ' (' + $_.driver_date + ')' })" }) -join "; ")
    if ($best.capped -and $best.vram_mb -ge 4000) { $desc += " (Windows reports at most 4 GB through this method; install NVIDIA drivers so nvidia-smi can show the true amount)" }
    $nv = $best.vendor.ToUpper().StartsWith("NVIDIA")
    if ($nv -and $best.vram_mb -and $best.vram_mb -lt 6000) { Add-Check "hw.gpu" $sec "Graphics card (GPU)" "WARN" "$desc. Under 6 GB: AI video clips are off; shots use a slow zoom instead." "A GPU with 8 GB or more runs Wan video clips and larger local models." }
    elseif (-not $nv) { Add-Check "hw.gpu" $sec "Graphics card (GPU)" "INFO" "$desc. Local text models can use it through Vulkan; AI video clips need NVIDIA CUDA." }
    else { Add-Check "hw.gpu" $sec "Graphics card (GPU)" "PASS" "$desc." }
}

# ------------------------------------------------------------------------------------------ checks: system settings
function Test-System {
    $f = $Facts; $sec = $S.Sys
    $ram = $f.Hw["ram_total"]
    if (-not $IsWin) { Add-Check "sys.skipped" $sec "System settings" "INFO" "System-settings checks run on Windows only in this script."; return }
    $ver = [Environment]::OSVersion.Version; $build = $ver.Build
    $name = if ($build -ge 22000) { "Windows 11" } else { "Windows 10" }
    $upd = "start ms-settings:windowsupdate"
    if ($build -lt 17763) { Add-Check "sys.os" $sec "Operating system" "FAIL" "$name build $build is older than Windows 10 1809, which Mewlith needs." "Update Windows: Settings > Windows Update." $upd }
    elseif ($name -eq "Windows 10") { Add-Check "sys.os" $sec "Operating system" "WARN" "$name build $build. Windows 10 stopped getting free security updates on 14 Oct 2025." "Upgrade to Windows 11 if your PC supports it (Settings > Windows Update), or enrol in Extended Security Updates." $upd }
    elseif ($build -lt 26100) { Add-Check "sys.os" $sec "Operating system" "WARN" "$name build $build is an older release that no longer gets security fixes." "Install the latest Windows 11 feature update: Settings > Windows Update." $upd }
    else { Add-Check "sys.os" $sec "Operating system" "PASS" "$name build $build ($($env:PROCESSOR_ARCHITECTURE))." }
    # pending updates
    $rebootReq = (Test-Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired") -or (Test-Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending")
    $hf = Get-HotFix -ErrorAction SilentlyContinue | Where-Object { $_.InstalledOn } | Sort-Object InstalledOn -Descending | Select-Object -First 1
    $age = if ($hf) { Get-DaysSince $hf.InstalledOn.ToString("yyyy-MM-dd") } else { $null }
    $notes = @()
    if ($rebootReq) { $notes += "a restart is waiting to finish an update" }
    if ($null -ne $age -and $age -gt 90) { $notes += "the last update was installed $age days ago" }
    if ($CheckUpdates) {
        try { $cnt = (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher().Search("IsInstalled=0 and IsHidden=0").Updates.Count; if ($cnt -gt 0) { $notes += "$cnt update(s) are waiting" } } catch { $null = $_ }
    }
    if ($notes.Count) { $t = ($notes -join "; ") + "."; Add-Check "sys.updates" $sec "Pending Windows updates" "WARN" ($t.Substring(0, 1).ToUpper() + $t.Substring(1)) "Restart and run Windows Update." $upd }
    else { Add-Check "sys.updates" $sec "Pending Windows updates" "PASS" "No restart pending$(if ($null -ne $age) { ", last update installed $age days ago" })$(if (-not $CheckUpdates) { ' (add -CheckUpdates to also ask Windows Update what is waiting)' })." }
    # power
    $plan = ""
    $n = Invoke-Native "powercfg.exe" @("/getactivescheme") 10
    $m = [regex]::Match($n.out.Trim(), '\(([^)]+)\)\s*$'); if ($m.Success) { $plan = $m.Groups[1].Value }
    $batt = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue
    if ($plan -match "(?i)saver") { Add-Check "sys.power" $sec "Power plan" "WARN" "Active plan: $plan. This throttles the CPU and GPU, so local AI and video renders run slowly." "Switch to Balanced or Best performance (Settings > System > Power), at least while rendering." "powercfg /setactive 381b4222-f694-41f0-9685-ff5bb260df2e" }
    else { Add-Check "sys.power" $sec "Power plan" "PASS" "Active plan: $(if ($plan) { $plan } else { 'unknown' })$(if ($batt -and @($batt)[0].BatteryStatus -eq 1) { ' (running on battery)' })." }
    # GPU driver
    $withDrv = @($f.Hw["gpus"] | Where-Object { $_.driver })
    if ($withDrv.Count) {
        $x = $withDrv | Sort-Object { $_.vram_mb } -Descending | Select-Object -First 1
        $dn = @(); $dfix = ""; $dcmd = ""
        if ($x.vendor.ToUpper().StartsWith("NVIDIA")) {
            $major = 0; if ($x.driver -match '^(\d+)') { $major = [int]$Matches[1] }
            if ($x.name -match "RTX\s*50\d\d" -and $major -gt 0 -and $major -lt 570) { $dn += "RTX 50-series needs driver 570 or newer for CUDA 12.8 (video clips will fail)" }
            elseif ($major -gt 0 -and $major -lt 535) { $dn += "driver $major is too old for current CUDA 12 builds" }
            $dfix = "Install the newest driver from the NVIDIA App or https://www.nvidia.com/drivers."; $dcmd = "winget install Nvidia.NvidiaApp"
        }
        $da = if ($x.driver_date) { Get-DaysSince $x.driver_date } else { $null }
        if ($null -ne $da -and $da -gt 730) { $dn += ("the driver is {0:N1} years old" -f ($da / 365)); if (-not $dfix) { $dfix = "Update the graphics driver from your GPU maker or Windows Update." } }
        Add-Check "sys.gpudriver" $sec "Graphics driver" $(if ($dn.Count) { "WARN" } else { "PASS" }) "$($x.vendor) $($x.name): driver $($x.driver)$(if ($x.driver_date) { ', dated ' + $x.driver_date })$(if ($dn.Count) { '; ' + ($dn -join '; ') })." $(if ($dn.Count) { $dfix } else { "" }) $(if ($dn.Count) { $dcmd } else { "" })
    }
    # pagefile
    $pf = Get-CimInstance Win32_PageFileUsage -ErrorAction SilentlyContinue
    $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue
    if ($cs) {
        $mb = 0; $cntp = 0; foreach ($p in @($pf)) { if ($p) { $cntp++; $mb += $p.AllocatedBaseSize } }
        $auto = [bool]$cs.AutomaticManagedPagefile
        if ($cntp -eq 0 -and -not $auto) { Add-Check "sys.pagefile" $sec "Virtual memory (pagefile)" "WARN" "No pagefile: big models or video renders can crash when RAM runs out." "Turn on automatic management: Advanced system settings > Performance > Advanced > Virtual memory." "SystemPropertiesPerformance.exe" }
        elseif ($mb -gt 0 -and $mb -lt 4096 -and $ram -and $ram -lt 17GB -and -not $auto) { Add-Check "sys.pagefile" $sec "Virtual memory (pagefile)" "WARN" ("Pagefile is only {0} MB with {1:N0} GB of RAM." -f $mb, ($ram / 1GB)) "Let Windows manage it automatically." "SystemPropertiesPerformance.exe" }
        else { Add-Check "sys.pagefile" $sec "Virtual memory (pagefile)" "PASS" "$(if ($auto) { 'Automatically managed' } else { 'Fixed size' })$(if ($mb) { ', ' + $mb + ' MB allocated' })." }
    }
    # long paths, WebView2, browser
    if ((Get-RegValue "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" "LongPathsEnabled") -eq 1) { Add-Check "sys.longpaths" $sec "Long file paths" "PASS" "Long path support is on." }
    else { Add-Check "sys.longpaths" $sec "Long file paths" "WARN" "Windows still limits paths to 260 characters; deep model and project folders can fail to unpack." "Turn it on once from an administrator PowerShell, then restart:" 'New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force' }
    $wv = $null
    foreach ($k in @("HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")) { $wv = Get-RegValue $k "pv"; if ($wv) { break } }
    if ($wv) { Add-Check "sys.webview2" $sec "WebView2 runtime (the Mewlith window)" "PASS" "Microsoft Edge WebView2 $wv is installed." }
    else {
        $desktop = @($f.Installs | Where-Object { $_.type -match '^(Microsoft|Windows installer)' }).Count -gt 0
        Add-Check "sys.webview2" $sec "WebView2 runtime (the Mewlith window)" $(if ($desktop) { "FAIL" } else { "WARN" }) "WebView2 was not found; the Mewlith desktop window cannot open without it (the browser version still works)." "Install the free runtime from Microsoft." "winget install Microsoft.EdgeWebView2Runtime"
    }
    $prog = Get-RegValue "HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice" "ProgId"
    $bn = @{ ChromeHTML = "Google Chrome"; MSEdgeHTM = "Microsoft Edge"; FirefoxURL = "Firefox"; BraveHTML = "Brave"; OperaStable = "Opera"; VivaldiHTM = "Vivaldi" }
    $label = if ($prog) { $prog } else { "not set" }
    foreach ($k in $bn.Keys) { if ($prog -and ([string]$prog).StartsWith($k)) { $label = $bn[$k] } }
    Add-Check "sys.browser" $sec "Default browser" $(if ($prog) { "PASS" } else { "INFO" }) "$label. Mewlith's browser version opens here; any modern browser works."
    # locale
    $loc = (Get-Culture).Name
    $utf8 = ([string](Get-RegValue "HKLM:\SYSTEM\CurrentControlSet\Control\Nls\CodePage" "ACP")) -eq "65001"
    Add-Check "sys.locale" $sec "Language and region" $(if ($loc) { "PASS" } else { "INFO" }) "Region/language: $(if ($loc) { $loc } else { 'unknown' }). Mewlith handles any language; the Windows 'Beta: UTF-8' option is $(if ($utf8) { 'on' } else { 'off (fine; only needed for old non-Unicode tools)' })."
    # time
    $tz = (Get-TimeZone).Id
    $off = [TimeZoneInfo]::Local.GetUtcOffset([datetime]::Now); $offTxt = "{0}{1:00}:{2:00}" -f $(if ($off -lt [TimeSpan]::Zero) { "-" } else { "+" }), [Math]::Abs($off.Hours), [Math]::Abs($off.Minutes)
    $tzinfo = "Time zone: $tz (UTC$offTxt)."
    $skew = $null
    if ($f.Hw["server_date"]) { try { $skew = [Math]::Abs(([datetime]::UtcNow - ([datetimeoffset]::Parse($f.Hw["server_date"])).UtcDateTime).TotalSeconds) } catch { $null = $_ } }
    if ($null -eq $skew) { Add-Check "sys.time" $sec "Time zone and clock" "INFO" "$tzinfo Clock accuracy was not checked (needs network)." }
    elseif ($skew -gt 300) { Add-Check "sys.time" $sec "Time zone and clock" "FAIL" ("$tzinfo The clock is {0:N0} minutes off real time; secure connections and sign-in will fail." -f ($skew / 60)) "Turn on automatic time and time zone (Settings > Time & language), then sync now (the command needs an administrator PowerShell)." "w32tm /resync" }
    elseif ($skew -gt 60) { Add-Check "sys.time" $sec "Time zone and clock" "WARN" ("$tzinfo The clock is {0:N0} seconds off." -f $skew) "Turn on automatic time and sync now." "w32tm /resync" }
    else { Add-Check "sys.time" $sec "Time zone and clock" "PASS" ("$tzinfo Clock is within {0:N0} s of real time." -f [Math]::Max(1, $skew)) }
    $w = Invoke-Native "w32tm.exe" @("/query", "/status") 12
    $ms = [regex]::Match($w.out, 'Source:\s*(.+)')
    if ($w.rc -eq 0 -and $ms.Success) {
        $free = $ms.Groups[1].Value -match "Local CMOS|Free-running"
        Add-Check "sys.ntp" $sec "Clock synchronisation" $(if ($free) { "WARN" } else { "PASS" }) "Time source: $($ms.Groups[1].Value.Trim())." $(if ($free) { "Sync with the internet time server." } else { "" }) $(if ($free) { "w32tm /resync" } else { "" })
    } else { Add-Check "sys.ntp" $sec "Clock synchronisation" "INFO" "The Windows Time service did not answer (not running or no admin rights to query)." }
}

# ------------------------------------------------------------------------------------------ checks: security
function Find-SecretKeys($Obj, [string]$Path = "") {
    $found = @()
    if ($Obj -is [pscustomobject]) {
        foreach ($p in $Obj.PSObject.Properties) {
            $here = if ($Path) { "$Path.$($p.Name)" } else { $p.Name }
            if ($p.Value -is [string] -and $p.Name -match '(?i)(key|token|secret|passw)' -and (Test-RealValue $p.Value) -and $p.Value.Length -ge 8) { $found += $here }
            else { $found += Find-SecretKeys $p.Value $here }
        }
    } elseif ($Obj -is [array]) { $i = 0; foreach ($v in ($Obj | Select-Object -First 50)) { $found += Find-SecretKeys $v "$Path[$i]"; $i++ } }
    return $found
}
function Get-FileExposure([string]$Path) {
    $n = Invoke-Native "icacls.exe" @($Path) 10
    $bad = @()
    foreach ($m in [regex]::Matches($n.out, '(?im)((?:Everyone|BUILTIN\\Users|NT AUTHORITY\\Authenticated Users|BUILTIN\\Guests)):\(([^)]*)\)')) { if ($m.Groups[2].Value -match "R|F|M") { $bad += $m.Groups[1].Value } }
    if ($bad.Count) { return "readable by " + (($bad | Sort-Object -Unique) -join ", ") }
    return ""
}
function Test-Security {
    $f = $Facts; $st = $f.Settings; $sec = $S.Sec
    # 1. exposure
    $ips = @(Get-LocalIps)
    $watched = @(@($f.Port, "Mewlith server", $true), @(11434, "Ollama", $false), @(1234, "LM Studio", $false), @(8080, "llama.cpp server", $false))
    $exposed = @(); $listening = @()
    foreach ($w in $watched) {
        if (-not (Test-TcpPort "127.0.0.1" $w[0] 600)) { continue }
        $listening += "$($w[1]):$($w[0])"
        foreach ($ip in $ips) { if (Test-TcpPort $ip $w[0] 800) { $exposed += , @($w[1], $w[0], $ip, $w[2]); break } }
    }
    $mew = @($exposed | Where-Object { $_[3] }); $other = @($exposed | Where-Object { -not $_[3] })
    if ($mew.Count) {
        $code = 0; try { $code = (Invoke-Http "http://$($mew[0][2]):$($mew[0][1])/api/status" -Sec 3).Status } catch { $null = $_ }
        if ($code -eq 200) { Add-SecCheck "sec.exposure" "Mewlith server visible on the network" "critical" $false "" "The Mewlith server answers other devices at $($mew[0][2]):$($mew[0][1]) and /api/status needs no sign-in." "Stop it now and restart bound to this computer only: ``mewlith serve`` (default host 127.0.0.1). Never use --host 0.0.0.0 without MEWLITH_API_TOKEN." "mewlith serve --host 127.0.0.1" }
        else { Add-SecCheck "sec.exposure" "Mewlith server visible on the network" "high" $false "" "The Mewlith server is bound to all network interfaces (reachable at $($mew[0][2]):$($mew[0][1]) from other devices; it refuses them with HTTP $(if ($code) { $code } else { '?' }) without a token)." "Restart it on this computer only unless you really share it." "mewlith serve --host 127.0.0.1" }
    } elseif ($f.ServerUp) { Add-SecCheck "sec.exposure" "Mewlith server visible on the network" "high" $true "Port $($f.Port) answers only on 127.0.0.1 (tried $(if ($ips.Count) { $ips -join ', ' } else { 'no LAN address found' }))." "" }
    else { Add-Check "sec.exposure" $sec "Mewlith server visible on the network" "INFO" "Mewlith is not running, so exposure could not be tested. Run the Doctor again while it is open." }
    foreach ($o in $other) {
        $how = switch ($o[0]) { "Ollama" { "set OLLAMA_HOST=127.0.0.1" } "LM Studio" { "turn off Serve on Local Network" } default { "start with --host 127.0.0.1" } }
        Add-SecCheck "sec.exposure.$($o[1])" "$($o[0]) visible on the network" "high" $false "" "$($o[0]) on port $($o[1]) is reachable from other devices at $($o[2]). It has no sign-in, so anyone on the network can use your models and GPU." "Bind it to localhost only ($how)." $(if ($o[0] -eq "Ollama") { "setx OLLAMA_HOST 127.0.0.1" } else { "" })
    }
    if ($IsWin) {
        $pat = (($watched | ForEach-Object { $_[0] }) -join "|")
        $rules = @()
        try {
            foreach ($r in (Get-NetFirewallRule -Enabled True -Direction Inbound -Action Allow -ErrorAction SilentlyContinue)) {
                $pf = $r | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue
                if ($pf -and "$($pf.LocalPort)" -match "^($pat)$") { $rules += "$($r.DisplayName) [$($r.Profile)] port $($pf.LocalPort)" }
            }
        } catch { $null = $_ }
        if ($rules.Count) { Add-SecCheck "sec.fwrule" "Firewall allows inbound access to a Mewlith/AI port" "medium" $false "" "Windows Firewall has allow rule(s): $((@($rules | Select-Object -First 5)) -join '; ')." "Remove the rule if you did not add it on purpose (Windows Security > Firewall > Advanced settings > Inbound Rules). The command needs an administrator PowerShell; replace <rule name> with the name shown above." 'Get-NetFirewallRule -DisplayName "<rule name>" | Remove-NetFirewallRule' }
    }
    # 2. unauthenticated endpoints
    if ($f.ServerUp) {
        $code = 0; try { $code = (Invoke-Http "http://127.0.0.1:$($f.Port)/api/status" -NoProxy).Status } catch { $null = $_ }
        Add-SecCheck "sec.noauth" "Local API refuses requests without sign-in" "critical" ($code -in 401, 403, 0) "/api/status answered HTTP $code without a token, as it should (only /api/health and static files are open)." "/api/status answered HTTP 200 with no token: any program or web page on this computer can drive Mewlith." "Update Mewlith to the latest version immediately and restart it."
    }
    $openLocal = @($listening | Where-Object { -not $_.StartsWith("Mewlith") } | ForEach-Object { $_.Split(":")[0] })
    if ($openLocal.Count) { Add-Check "sec.localai" $sec "Local AI servers have no sign-in" "WARN" "$($openLocal -join ', ') answer on localhost without any password (by design); any program running as you can use them." "Fine on a personal PC. On a shared PC, stop them when not in use." "" "low" }
    # 3. keys
    $files = @(); if ($f.EnvFile) { $files += $f.EnvFile }; $mcp = Join-Path $f.DataDir "mcp.json"; if (Test-Path $mcp) { $files += $mcp }
    $exposedFiles = @()
    foreach ($p in $files) { $w = Get-FileExposure $p; if ($w) { $exposedFiles += , @($p, $w) } }
    $hasKeys = @($f.EnvFileKeys.Values | Where-Object { $_ }).Count
    if ($exposedFiles.Count) {
        $sev = if (@($exposedFiles | Where-Object { $_[1] -match "Everyone" }).Count) { "high" } else { "medium" }
        $p0 = $exposedFiles[0][0]
        Add-SecCheck "sec.keyperms" "Key files are private to your account" $sev $false "" ((($exposedFiles | ForEach-Object { "$(Split-Path $_[0] -Leaf) is $($_[1])" }) -join "; ") + $(if ($hasKeys) { " and API keys are stored in plain text" }) + ".") "Make the file readable only by you." "icacls `"$p0`" /inheritance:r /grant:r `"`${env:USERNAME}:F`""
    } else { Add-SecCheck "sec.keyperms" "Key files are private to your account" "medium" $true $(if ($hasKeys) { "$hasKeys key(s) are stored in plain text in .env (normal for Mewlith); only your account can read the file." } else { "No API keys stored in files." }) "" }
    $leaked = @(Find-SecretKeys $st)
    if ($leaked.Count) { Add-SecCheck "sec.settingskeys" "No secrets inside settings.json" "high" $false "" "settings.json contains secret-looking value(s) under: $(($leaked | Select-Object -First 5) -join ', ') (values not shown). Mewlith never stores keys there." "Remove them from settings.json and put keys in ~/.mewlith/.env instead; rotate the key if the file was shared." }
    else { Add-SecCheck "sec.settingskeys" "No secrets inside settings.json" "high" $true "settings.json holds only preferences." "" }
    $logHits = 0
    foreach ($p in $f.Logs) { foreach ($ln in (Get-TailLines $p.FullName 300)) { if ((Get-Redacted $ln) -ne $ln -and $ln -match '(?i)(key|token|secret|bearer|passw|sk-|AIza|ghp_)') { $logHits++ } } }
    Add-SecCheck "sec.logkeys" "Logs do not contain keys" "medium" ($logHits -eq 0) "No key-like text in the recent log lines." "$logHits recent log line(s) contain something that looks like a key or token. They are redacted here, but not in the file." "Do not share the raw log files. Rotate any key that may be in them, then delete the old logs."
    # 4. outdated Mewlith
    if (-not $NoNetwork -and $f.AppVersion) {
        $tag = ""
        try { $r = Invoke-Http $LatestUrl -Sec ($TimeoutSec + 4) -Limit 1048576; if ($r.Status -eq 200) { $tag = [string](($r.Body | ConvertFrom-Json).tag_name) } } catch { $null = $_ }
        $cur = ConvertTo-VersionKey $f.AppVersion; $new = ConvertTo-VersionKey $tag
        if ($cur -and $new) {
            if (Test-VersionLess $cur $new) {
                $gap = if ($cur[0] -lt $new[0]) { "major" } elseif ($cur[1] -lt $new[1]) { "minor" } else { "patch" }
                $sev = @{ major = "high"; minor = "medium"; patch = "low" }[$gap]
                $store = @($f.Installs | Where-Object { $_.type -match '^Microsoft' }).Count -gt 0
                Add-SecCheck "sec.version" "Mewlith is up to date" $sev $false "" "You run $($f.AppVersion); the latest release is $($tag.TrimStart('v')) ($gap version behind), so you are missing security fixes." $(if ($store) { "Open Microsoft Store > Library > Get updates." } else { "Update Mewlith (Settings > Update, or re-run the installer for the new version)." }) $(if ($store) { "start ms-windows-store://downloadsandupdates" } else { "" })
            } else { Add-SecCheck "sec.version" "Mewlith is up to date" "medium" $true "$($f.AppVersion) is the latest release ($($tag.TrimStart('v')))." "" }
        } else { Add-Check "sec.version" $sec "Mewlith is up to date" "INFO" "Could not read the latest release from GitHub." }
    } elseif ($NoNetwork) { Add-Check "sec.version" $sec "Mewlith is up to date" "INFO" "Skipped (-NoNetwork)." }
    # 5. Defender / firewall
    if ($IsWin) {
        $rtp = $null; $av = $null; $sigAge = $null
        try { $m = Get-MpComputerStatus -ErrorAction Stop; $rtp = $m.RealTimeProtectionEnabled; $av = $m.AntivirusEnabled; $sigAge = $m.AntivirusSignatureAge } catch { $null = $_ }
        $other = @()
        try { $other = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop | Where-Object { $_.displayName -notmatch "Defender" } | ForEach-Object { $_.displayName }) } catch { $null = $_ }
        if ($null -ne $rtp) {
            if ($rtp -and $av) { Add-SecCheck "sec.defender" "Antivirus is on" "high" $true "Microsoft Defender real-time protection is on$(if ($null -ne $sigAge) { ', signatures ' + $sigAge + ' day(s) old' })." "" }
            elseif ($other.Count) { Add-Check "sec.defender" $sec "Antivirus is on" "INFO" "Defender is off because another antivirus is registered: $(($other | Select-Object -First 3) -join ', ')." }
            else { Add-SecCheck "sec.defender" "Antivirus is on" "high" $false "" "Microsoft Defender real-time protection is OFF and no other antivirus is registered." "Turn it on: Windows Security > Virus & threat protection > Manage settings > Real-time protection." "start windowsdefender:" }
            if ($null -ne $sigAge -and $sigAge -gt 7 -and ($rtp -or -not $other.Count)) { Add-SecCheck "sec.avsig" "Antivirus signatures are fresh" "low" $false "" "Defender signatures are $sigAge days old." "Update them: Windows Security > Virus & threat protection > Protection updates." "start windowsdefender:" }
        } else { Add-Check "sec.defender" $sec "Antivirus is on" "INFO" "Could not read Defender's state without admin rights$(if ($other.Count) { ' (another antivirus is registered: ' + (($other | Select-Object -First 2) -join ', ') + ')' })." }
        $fw = @(); try { $fw = @(Get-NetFirewallProfile -ErrorAction Stop | ForEach-Object { @{ name = $_.Name; on = [bool]$_.Enabled } }) } catch { $null = $_ }
        if ($fw.Count) {
            $off = @($fw | Where-Object { -not $_.on } | ForEach-Object { $_.name })
            Add-SecCheck "sec.firewall" "Firewall is on" $(if ($off -contains "Public") { "high" } else { "medium" }) ($off.Count -eq 0) "Windows Firewall is on for all profiles ($(($fw | ForEach-Object { $_.name }) -join ', '))." "Windows Firewall is OFF for: $($off -join ', ')." "Turn it back on: Windows Security > Firewall & network protection." "start windowsdefender://network"
        }
    }
    # 6. old tools
    $mm = $f.Hw["ffmpeg_mm"]
    if ($mm) {
        $cmdF = "winget upgrade Gyan.FFmpeg"
        if (Test-VersionLess $mm @(6, 1, 0)) { Add-SecCheck "sec.ffmpeg" "FFmpeg is recent" "medium" $false "" "FFmpeg $($f.Hw['ffmpeg_version']) is old; many decoder security fixes landed in 6.1 and later (age check, not a CVE scan)." "Update FFmpeg." $cmdF }
        elseif (Test-VersionLess $mm @(7, 1, 0)) { Add-SecCheck "sec.ffmpeg" "FFmpeg is recent" "low" $false "" "FFmpeg $($f.Hw['ffmpeg_version']) is more than two years old; newer releases have more fixes (age check)." "Update FFmpeg when convenient." $cmdF }
        else { Add-SecCheck "sec.ffmpeg" "FFmpeg is recent" "low" $true "FFmpeg $($f.Hw['ffmpeg_version']) is recent." "" }
    }
    if ($f.LlamaVersion -match '^\d+$') {
        $pinned = $PinnedLlama
        if ($f.PackageRoot) { $mt = [regex]::Match((Read-Text (Join-Path $f.PackageRoot "gguf_runtime.py") 400000), 'RUNTIME_TAG\s*=\s*"b(\d+)"'); if ($mt.Success) { $pinned = [int]$mt.Groups[1].Value } }
        $have = [int]$f.LlamaVersion
        Add-SecCheck "sec.llamacpp" "llama.cpp engine is current" $(if ($have + 1500 -lt $pinned) { "medium" } else { "low" }) ($have -ge $pinned) "llama.cpp build $have is the one this Mewlith ships (b$pinned)." "llama.cpp build $have is older than the build this Mewlith is tested with (b$pinned); it may lack security fixes for model-file parsing." "Delete the old engine folder in ~/.mewlith/llama and let Settings > Offline AI download the current one."
    }
    $pv = $f.Hw["engine_python"]
    if ($pv -match '^(\d+)\.(\d+)') {
        $eolMap = @{ "3.8" = "2024-10-07"; "3.9" = "2025-10-31"; "3.10" = "2026-10-31"; "3.11" = "2027-10-31"; "3.12" = "2028-10-31"; "3.13" = "2029-10-31"; "3.14" = "2030-10-31" }
        $key = "$($Matches[1]).$($Matches[2])"; $eol = $eolMap[$key]
        $left = if ($eol) { ([datetime]::ParseExact($eol, "yyyy-MM-dd", $null) - [datetime]::Now.Date).Days } else { $null }
        if (([int]$Matches[1] -eq 3 -and [int]$Matches[2] -lt 8) -or ($null -ne $left -and $left -lt 0)) { Add-SecCheck "sec.python" "Engine Python is supported" "medium" $false "" "Python $pv no longer gets security fixes (end of life $(if ($eol) { $eol } else { 'long ago' }))." "Re-run the install script; it creates the engine with a supported Python." }
        elseif ($null -ne $left -and $left -lt 120) { Add-SecCheck "sec.python" "Engine Python is supported" "low" $false "" "Python $pv reaches end of life on $eol." "Plan to reinstall the engine with a newer Python." }
        else { Add-SecCheck "sec.python" "Engine Python is supported" "medium" $true "Python $pv is still supported." "" }
    }
    # 7. engine files vs registry
    Test-RegistryIntegrity
    # 8. risky settings
    $risky = @()
    if ("$(Get-SettingValue 'approval_mode' '')".ToLower() -eq "auto" -or $env:MEWLITH_AUTO_APPROVE) { $risky += , @("medium", "the agent runs tools without asking first (auto-approve)") }
    if ($env:MEWLITH_ALLOW_SHELL -match '^(1|true|yes|on)$') { $risky += , @("medium", "the agent may run shell commands (MEWLITH_ALLOW_SHELL)") }
    $roots = @(Get-SettingValue "allowed_roots" @())
    $broad = @($roots | Where-Object { $_ -is [string] -and ($_.TrimEnd("\", "/") -in @("", "~", $HomeDir) -or $_ -match '^[A-Za-z]:[\\/]?$') })
    if ($broad.Count) { $risky += , @("high", "the agent may reach a whole drive or your entire home folder ($($broad[0]))") }
    $token = $env:MEWLITH_API_TOKEN; if (-not $token -and $f.EnvFile) { $token = (Read-DotEnv $f.EnvFile)["MEWLITH_API_TOKEN"] }
    if ($token -and $token.Length -lt 20) { $risky += , @("high", "MEWLITH_API_TOKEN is short ($($token.Length) characters), so it can be guessed") }
    $worst = if (@($risky | Where-Object { $_[0] -eq "high" }).Count) { "high" } else { "medium" }
    Add-SecCheck "sec.settings" "Safe agent settings" $worst ($risky.Count -eq 0) "Approval mode, shell access and folder access are at safe defaults." "Risky setting(s): $(($risky | ForEach-Object { $_[1] }) -join '; ')." "Open Settings > Safety and put approvals back to Ask, narrow the allowed folders, and use a long random MEWLITH_API_TOKEN (40+ characters)."
    if ($IsWin) {
        $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        if ($admin) { Add-SecCheck "sec.elevated" "Doctor ran as a normal user" "low" $false "" "This Doctor run has administrator rights. It never needs them." "Run it from a normal (non-admin) terminal so the results reflect what Mewlith itself sees." }
    }
}
function Test-RegistryIntegrity {
    $f = $Facts; $sec = $S.Sec
    $rp = Get-RegistryPath
    $reg = if ($rp) { (Read-Json $rp).value } else { $null }
    if (-not $reg -or -not (Get-Prop $reg "engines")) { Add-Check "sec.registry" $sec "Engine files match the registry" "INFO" "Engine registry not found, so licences and file sizes were not compared."; return }
    $problems = @()
    $nc = @($reg.licence_classes.non_commercial | ForEach-Object { $_.ToLower() })
    foreach ($ep in $reg.engines.PSObject.Properties) {
        $e = $ep.Value
        if ($e.status -eq "active" -and ($e.verdict -eq "EXCLUDE" -or ($nc -contains ([string]$e.licence).ToLower() -and $e.verdict -eq "INCLUDE"))) { $problems += , @("high", "$($ep.Name) is runnable but its licence ($($e.licence)) is not commercially usable") }
    }
    $data = Join-Path $f.PackageRoot "skills_bundled\mewlith-director\data"
    $eng = (Read-Json (Join-Path $data "engines.json")).value; $voices = (Read-Json (Join-Path $data "voices.json")).value; $vis = (Read-Json (Join-Path $data "visual_models.json")).value
    $pl = @{}
    if ($eng) { foreach ($k in @("kokoro", "whisper")) { $v = Get-Prop $eng $k; if ($v -and (Get-Prop $v "licence")) { $pl[$k] = [string]$v.licence } } }
    if ($voices -and (Get-Prop $voices "engines")) { foreach ($p in $voices.engines.PSObject.Properties) { $l = [string](Get-Prop $p.Value "licence" ""); if ($l -and -not $l.ToLower().StartsWith("per voice")) { $pl[$p.Name] = $l } } }
    if ($vis) { foreach ($k in @("flux", "wan")) { $v = Get-Prop $vis $k; if ($v -and (Get-Prop $v "licence")) { $pl[$k] = [string]$v.licence } } }
    foreach ($k in $pl.Keys) {
        $e = Get-Prop $reg.engines $k
        if ($e) { $rl = [string]$e.licence; if ($rl.Trim().ToLower() -ne $pl[$k].Trim().ToLower() -and -not $rl.StartsWith($pl[$k].Split(" ")[0])) { $problems += , @("high", "${k}: the model pin says $($pl[$k]) but the registry says $rl") } }
    }
    $states = Get-CachedEngineStates
    foreach ($k in $states.Keys) { if ($states[$k].wrong.Count) { $problems += , @("high", "$k has file(s) whose size differs from the pinned size ($((@($states[$k].wrong) | Select-Object -First 2) -join ', '))") } }
    $root = Join-Path $f.DataDir "director\models"
    $pins = Get-PinGroups
    $bad = @()
    foreach ($eid in $pins.Keys) {
        $groups = @($pins[$eid].groups) + @($pins[$eid].alts.Values)
        foreach ($g in $groups) {
            foreach ($p in $g[1].PSObject.Properties) {
                $sha = Get-Prop $p.Value "sha256" ""; $fp = Join-Path (Join-Path $root $g[0]) ($p.Name -replace "/", "\")
                if (-not $sha -or -not (Test-Path -LiteralPath $fp -PathType Leaf)) { continue }
                $len = (Get-Item -LiteralPath $fp).Length
                if ($len -ne [long]$p.Value.size -or ($len -gt 64MB -and -not $Deep)) { continue }
                if ((Get-FileHash -LiteralPath $fp -Algorithm SHA256).Hash.ToLower() -ne $sha.ToLower()) { $bad += "$($g[0])/$($p.Name)" }
            }
        }
    }
    foreach ($b in ($bad | Select-Object -First 5)) { $problems += , @("critical", "SHA-256 mismatch: $b") }
    if (Test-Path $root) {
        $known = @(); foreach ($eid in $pins.Keys) { foreach ($g in (@($pins[$eid].groups) + @($pins[$eid].alts.Values))) { $known += [string]$g[0] } }
        $excluded = @($reg.engines.PSObject.Properties | Where-Object { $_.Value.verdict -eq "EXCLUDE" } | ForEach-Object { $_.Name })
        foreach ($d in (Get-ChildItem $root -Directory -ErrorAction SilentlyContinue | Select-Object -First 200)) {
            if ($known -contains $d.Name) { continue }
            $norm = $d.Name.ToLower().Replace("-", "").Replace("_", "")
            $hit = $excluded | Where-Object { $norm.Contains($_.Replace("-", "")) } | Select-Object -First 1
            if ($hit) { $problems += , @("medium", "folder $($d.Name) looks like the $hit model, which is not licensed for commercial use") }
        }
    }
    $worst = "high"; foreach ($sv in $Sev) { if (@($problems | Where-Object { $_[0] -eq $sv }).Count) { $worst = $sv; break } }
    Add-SecCheck "sec.registry" "Engine files match the registry" $worst ($problems.Count -eq 0) "Licences in the model pins match the registry, and every downloaded engine file has the pinned size$(if ($Deep) { ' and SHA-256' } else { ' (small files also hash-checked; -Deep hashes everything)' })." "$(($problems | Select-Object -First 6 | ForEach-Object { $_[1] }) -join '; ')." "Delete the flagged model folder and download it again from Make a video > Engines (downloads are checked against the pinned SHA-256). Do not use non-commercial models for paid work."
}

# ------------------------------------------------------------------------------------------ run + output
$sw = [Diagnostics.Stopwatch]::StartNew()
Initialize-Facts
$groups = @(
    @($S.HW, { Test-Hardware }), @($S.Runtime, { Test-Runtime }), @($S.Install, { Test-Install }), @($S.AI, { Test-LocalAi }), @($S.Media, { Test-Media }),
    @($S.Director, { Test-Director }), @($S.Config, { Test-Config }), @($S.Net, { Test-Network }), @($S.Logs, { Test-Logs }),
    @($S.Sys, { Test-System }), @($S.Sec, { Test-Security })
)
$Only = @($Only | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
foreach ($g in $groups) {
    if ($Only.Count -gt 0 -and ($Only -notcontains $g[0])) { continue }
    try { & $g[1] } catch {
        Add-Check ("doctor." + ($g[0] -replace '\W+', '_').ToLower()) $g[0] "$($g[0]) checks" "WARN" "This group of checks stopped early ($($_.Exception.GetType().Name): $($_.Exception.Message.Substring(0, [Math]::Min(100, $_.Exception.Message.Length)))). Everything else still ran." "Re-run with the latest Doctor; if it repeats, share the -Json report so it can be fixed."
    }
}
# stable sort by section (Sort-Object alone is not stable in Windows PowerShell 5.1)
$sorted = @(
    foreach ($sn in ($SectionOrder + @($Checks | ForEach-Object { $_.section } | Where-Object { $SectionOrder -notcontains $_ } | Select-Object -Unique))) {
        foreach ($c in $Checks) { if ($c.section -eq $sn) { $c } }
    }
)

$earned = 0.0; $totalW = 0.0; $cnt = @{ PASS = 0; WARN = 0; FAIL = 0; INFO = 0 }; $secIssues = @{ critical = 0; high = 0; medium = 0; low = 0 }
foreach ($c in $sorted) {
    $cnt[$c.status]++
    if ($c.status -eq "INFO") { continue }
    $sv = Get-Prop $c "severity" ""
    $w = $SevWeight[$sv]; $totalW += $w
    $earned += $w * @{ PASS = 1.0; WARN = 0.5; FAIL = 0.0 }[$c.status]
    if ($sv -and $c.status -ne "PASS") { $secIssues[$sv]++ }
}
$score = if ($totalW) { [int][Math]::Round(100.0 * $earned / $totalW, [MidpointRounding]::AwayFromZero) } else { 100 }
$grade = if ($score -ge 90 -and $cnt.FAIL -eq 0) { "Healthy" } elseif ($score -ge 70 -and $secIssues.critical -eq 0) { "Needs attention" } else { "Unhealthy" }
if ($secIssues.critical) { $grade = "Unhealthy" }

$useColor = (-not $NoColor) -and (-not $env:NO_COLOR) -and ($Host.Name -ne "Default Host")
function Write-Part([string]$Text, [string]$Color = "") {
    if ($useColor -and $Color) { Write-Host $Text -ForegroundColor $Color -NoNewline } else { Write-Host $Text -NoNewline }
}
function Write-Wrapped([string]$Text, [string]$Prefix) {
    $width = 100; $line = $Prefix
    foreach ($word in ($Text -split "\s+")) {
        if ($line.Length + $word.Length + 1 -gt $width -and $line.Trim()) { Write-Host $line; $line = $Prefix + $word } else { $line = if ($line.Trim()) { "$line $word" } else { "$Prefix$word" } }
    }
    if ($line.Trim()) { Write-Host $line }
}
$colors = @{ PASS = "Green"; WARN = "Yellow"; FAIL = "Red"; INFO = "Cyan" }
Write-Host "Mewlith Doctor $DoctorVersion  -  read-only health, system and security check"
Write-Host "Windows $([Environment]::OSVersion.Version) $($env:PROCESSOR_ARCHITECTURE)  |  Mewlith $(if ($Facts.AppVersion) { $Facts.AppVersion } else { 'version unknown' })  |  $((Get-Date).ToString('yyyy-MM-dd HH:mm'))"
$cur = ""
foreach ($c in $sorted) {
    if ($Quiet -and $c.status -in "PASS", "INFO") { continue }
    if ($c.section -ne $cur) { $cur = $c.section; Write-Host ""; Write-Host ("== $cur " + ("=" * [Math]::Max(3, 96 - $cur.Length))) }
    $sv = Get-Prop $c "severity" ""
    Write-Part ("{0,-4} " -f $c.status) $colors[$c.status]
    Write-Host "$(if ($sv -and $c.status -ne 'PASS') { '[' + $sv.ToUpper() + '] ' })$($c.title)"
    if ($c.detail) { Write-Wrapped $c.detail "       " }
    if ($c.fix -and $c.status -in "WARN", "FAIL") { Write-Wrapped ("Fix: " + $c.fix) "       " }
    $cmd = Get-Prop $c "command" ""
    if ($cmd -and $c.status -in "WARN", "FAIL") { Write-Host "       `$ $cmd" }
}
$secN = $secIssues.critical + $secIssues.high + $secIssues.medium + $secIssues.low
Write-Host ""; Write-Host ("=" * 100)
Write-Host "Health score: $score/100 ($grade)   PASS $($cnt.PASS)   WARN $($cnt.WARN)   FAIL $($cnt.FAIL)   INFO $($cnt.INFO)"
if ($secN) { Write-Part "Security: $secN issue(s) - $($secIssues.critical) critical, $($secIssues.high) high, $($secIssues.medium) medium, $($secIssues.low) low`n" $(if ($secIssues.critical -or $secIssues.high) { "Red" } else { "Yellow" }) }
else { Write-Part "Security: no issues found`n" "Green" }
Write-Host "Nothing was changed, nothing was uploaded, and keys were never printed. Share a report with -Json FILE."

if ($Json) {
    $report = [ordered]@{
        tool = "mewlith-doctor"; doctor_version = $DoctorVersion; generated = [datetime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ"); seconds = [Math]::Round($sw.Elapsed.TotalSeconds, 1)
        platform = [ordered]@{ os = "windows"; release = (Get-Scrubbed ([Environment]::OSVersion.VersionString)); machine = $env:PROCESSOR_ARCHITECTURE; powershell = $PSVersionTable.PSVersion.ToString() }
        mewlith_version = $(if ($Facts.AppVersion) { $Facts.AppVersion } else { $null })
        installs = @($Facts.Installs | ForEach-Object { [ordered]@{ type = (Get-Scrubbed $_.type); version = $_.version; where = (Get-Scrubbed $_.where) } })
        summary = [ordered]@{ score = $score; grade = $grade; pass = $cnt.PASS; warn = $cnt.WARN; fail = $cnt.FAIL; info = $cnt.INFO; security_issues = $secIssues }
        checks = @($sorted)
        privacy = "Keys, tokens and passwords are redacted; home folders are shown as ~. Nothing was uploaded."
    }
    try {
        $path = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Json)
        [IO.File]::WriteAllText($path, (Get-Scrubbed ($report | ConvertTo-Json -Depth 8)), (New-Object Text.UTF8Encoding $false))
        Write-Host "Report saved to $(Get-Scrubbed $path) (safe to share: keys are redacted)."
    } catch { Write-Host "Could not save the report: $($_.Exception.GetType().Name)" }
}
if ($cnt.FAIL) { exit 1 } else { exit 0 }
