# Install or upgrade ChaosEngine into the current directory.
# DEPRECATED (SUNSET: 2027-01-23): use irm https://docs.automatest.org/install | iex
# Run this from the target project folder:
#   irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex
[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$ParseOnly,
    [switch]$ProvisionPythonShim,
    [switch]$WithMavenTools,
    [switch]$Interactive,
    [switch]$WithoutMemory,
    [switch]$WithoutMempalace,
    [switch]$WithoutGraphify,
    [switch]$WithoutPonytail,
    [switch]$WithoutCaveman,
    [switch]$WithoutIcmArchitect,
    [switch]$IncludeLocal,
    [switch]$AllowDirty,
    [switch]$AllowNonProject,
    [switch]$AllowDowngrade,
    [switch]$KeepBackup,
    [switch]$OverwriteEdits,
    [switch]$ForceReplaceSourceTree,
    [switch]$NoUserHooks,
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$Json,
    [switch]$Quiet,
    [switch]$NoColor,
    [switch]$Ascii,
    [switch]$NoHyperlinks,
    [switch]$CopyPrompt,
    [switch]$NoModifyPath,
    [switch]$KeepEdits,
    [switch]$Offline,
    [switch]$Force,
    [switch]$NoAutoAddons,
    [switch]$SkipPackPostInstall,
    [switch]$NoOptimize,
    [switch]$NoStoreSchedule,
    [switch]$MigrateToUser,
    [switch]$BuildDsl,
    [switch]$InitDsl,
    # Optional add-ons: -With<Name> / -Without<Name>. None by default.
    # PositionalBinding is off so a lifecycle word is not bound to -MavenToolsMode.
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)][string[]]$AddOnSwitches,
    [string]$MavenToolsMode = "native",
    [string]$Hosts,
    [string]$Config,
    [string]$Scope,
    [string]$Mode,
    [string]$InstructionsPlacement,
    [string]$UserHosts,
    [string]$Color,
    [string]$FromBundle,
    [string]$CaBundle,
    [string]$Version,
    [string]$ShaftSkillsVersion,
    [string]$Lifecycle = "",
    [string]$Component = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

function Repair-ChaosEnginePsModulePath {
    # When spawned from pwsh 7+, PS 5.1 breaks Microsoft.PowerShell.Utility module autoloading (#941).
    if ($PSVersionTable.PSVersion.Major -lt 6 -and -not [string]::IsNullOrWhiteSpace($env:PSModulePath)) {
        $kept = @()
        foreach ($seg in ($env:PSModulePath -split ";")) {
            $trimmed = $seg.Trim()
            if ([string]::IsNullOrWhiteSpace($trimmed)) { continue }
            if ($trimmed -match '(?i)[\\/]PowerShell[\\/](?:6|7)(?:[\\/]|$|[0-9.])') { continue }
            $kept += $trimmed
        }
        $psHomeMods = Join-Path $PSHOME "Modules"
        if ((Test-Path -LiteralPath $psHomeMods -PathType Container) -and ($kept -notcontains $psHomeMods)) {
            $kept = @($psHomeMods) + $kept
        }
        $env:PSModulePath = ($kept -join ";")
    }
}
Repair-ChaosEnginePsModulePath

function Get-ChaosEngineFileSha256([string]$LiteralPath) {
    try {
        $sha = [System.Security.Cryptography.SHA256]::Create()
        try {
            $stream = [System.IO.File]::OpenRead($LiteralPath)
            try {
                return ([BitConverter]::ToString($sha.ComputeHash($stream))).Replace("-", "").ToLowerInvariant()
            } finally { $stream.Dispose() }
        } finally { $sha.Dispose() }
    } catch {
        try {
            if ($PSVersionTable.PSVersion.Major -lt 6) {
                $utilMod = Join-Path $PSHOME "Modules\Microsoft.PowerShell.Utility"
                if (Test-Path -LiteralPath $utilMod) {
                    Import-Module $utilMod -ErrorAction SilentlyContinue
                }
            }
            return (Microsoft.PowerShell.Utility\Get-FileHash -Algorithm SHA256 -LiteralPath $LiteralPath).Hash.ToLowerInvariant()
        } catch {
            $cert = & certutil.exe -hashfile $LiteralPath SHA256 2>$null
            foreach ($ln in $cert) {
                $cand = ($ln -replace '\s+', '').ToLowerInvariant()
                if ($cand -match '^[0-9a-f]{64}$') { return $cand }
            }
            throw "unable to compute SHA256 for $LiteralPath"
        }
    }
}

function Expand-ChaosEngineZip([string]$LiteralPath, [string]$DestinationPath) {
    try {
        Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction Stop
        [System.IO.Compression.ZipFile]::ExtractToDirectory($LiteralPath, $DestinationPath)
        return
    } catch {
        try {
            $tarExe = Get-Command tar.exe -CommandType Application -ErrorAction SilentlyContinue
            if ($null -ne $tarExe) {
                & $tarExe.Source -xf $LiteralPath -C $DestinationPath
                if ($LASTEXITCODE -eq 0) { return }
            }
        } catch {}
        if ($PSVersionTable.PSVersion.Major -lt 6) {
            $arcMod = Join-Path $PSHOME "Modules\Microsoft.PowerShell.Archive"
            if (Test-Path -LiteralPath $arcMod) {
                Import-Module $arcMod -ErrorAction SilentlyContinue
            }
        }
        Microsoft.PowerShell.Archive\Expand-Archive -LiteralPath $LiteralPath -DestinationPath $DestinationPath -Force
    }
}

function Update-ChaosEngineProcessPath {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $merged = @()
    foreach ($entry in (($env:Path + ";" + $machine + ";" + $user) -split ";")) {
        $item = $entry.Trim()
        if ([string]::IsNullOrWhiteSpace($item)) { continue }
        if ($merged -notcontains $item) { $merged += $item }
    }
    $env:Path = ($merged -join ";")
}

function Write-ChaosEngineUtf8([string]$Path, [string]$Text) {
    # UTF-8 without BOM (#627): Windows PowerShell 5.1 would otherwise emit BOMs.
    [System.IO.File]::WriteAllText($Path, $Text, [System.Text.UTF8Encoding]::new($false))
}
# ValidateSet on -Color breaks `Get-Content install.ps1 | iex`: an unset value is
# empty, and empty is not in the set. A normal -File invocation never hit that.
if (-not [string]::IsNullOrWhiteSpace($Color) -and $Color -notin @("auto", "always", "never")) {
    throw "Invalid -Color value '$Color'. Use auto, always, or never."
}
# ValidateSet on these breaks `Get-Content install.ps1 | iex`: an unset value is
# empty, and empty is not in the set. A normal -File invocation never hit that.
if (-not [string]::IsNullOrWhiteSpace($Scope) -and $Scope -notin @("project", "user", "both")) {
    throw "Invalid -Scope value '$Scope'. Use project, user, or both."
}
if (-not [string]::IsNullOrWhiteSpace($Mode) -and $Mode -notin @("merge", "replace")) {
    throw "Invalid -Mode value '$Mode'. Use merge or replace."
}
if (-not [string]::IsNullOrWhiteSpace($MavenToolsMode) -and $MavenToolsMode -notin @("native", "docker")) {
    throw "Invalid -MavenToolsMode value '$MavenToolsMode'. Use native or docker."
}
if (-not [string]::IsNullOrWhiteSpace($InstructionsPlacement) -and $InstructionsPlacement -notin @("top", "bottom")) {
    throw "Invalid -InstructionsPlacement value '$InstructionsPlacement'. Use top or bottom."
}
$script:ChaosEngineInvocationLine = [string]$MyInvocation.Line

function ConvertTo-ChaosEngineAddOnFlags([string[]]$tokens) {
    # -WithDesignSkills -> --with-designskills; bootstrap.py maps it to the add-on name.
    $flags = @()
    foreach ($token in @($tokens | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })) {
        $match = [regex]::Match($token, '^-(Without|With)([A-Za-z0-9]+)$', [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
        if (-not $match.Success) {
            throw "Unknown ChaosEngine install argument: $token. Add-ons use -With<Name> or -Without<Name> (see docs/install.md)."
        }
        $flags += "--" + $match.Groups[1].Value.ToLowerInvariant() + "-" + $match.Groups[2].Value.ToLowerInvariant()
    }
    return $flags
}

function Get-ChaosEngineManagedJdkHome {
    # Prefer an already-provisioned managed JDK when ambient JAVA_HOME is a stub
    # (Oracle javapath) or otherwise missing bin\javac.exe (#7734).
    # Never assign $home / $HOME: PowerShell StrictMode treats $HOME as read-only.
    $roots = @()
    if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
        $roots += (Join-Path $env:USERPROFILE ".local\share\chaos-engine\java")
    }
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $roots += (Join-Path $env:LOCALAPPDATA "ChaosEngine\tools\temurin")
        # account_runtime_root("java"): %LOCALAPPDATA%\chaos-engine\java\*\bin\java.exe
        $roots += (Join-Path $env:LOCALAPPDATA "chaos-engine\java")
    }
    foreach ($root in $roots) {
        if (-not (Test-Path -LiteralPath $root -PathType Container)) { continue }
        $dirs = @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
        foreach ($dir in $dirs) {
            $homes = @($dir.FullName)
            $homes += @(Get-ChildItem -LiteralPath $dir.FullName -Directory -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
            foreach ($candidate in $homes) {
                $java = Join-Path $candidate "bin\java.exe"
                $javac = Join-Path $candidate "bin\javac.exe"
                if ((Test-Path -LiteralPath $java -PathType Leaf) -and (Test-Path -LiteralPath $javac -PathType Leaf)) {
                    return $candidate
                }
            }
        }
    }
    return $null
}

function Assert-ChaosEngineMavenToolsJdkPreflight {
    # When JAVA_HOME is set but not a real JDK (Oracle javapath stub, JRE-only),
    # heal to a managed JDK for this process or fail closed with a clear message.
    # Runs whenever JAVA_HOME is set -- including tools auto-detected later in
    # Python (#7734). Unset JAVA_HOME still defers to Python provisioning.
    # Never assign $home / $HOME: PowerShell StrictMode treats $HOME as read-only.
    param(
        [switch]$WithMavenTools,
        [string]$MavenToolsMode = "native"
    )
    if ($MavenToolsMode -eq "docker") { return }
    $jdkHome = [string]$env:JAVA_HOME
    if ([string]::IsNullOrWhiteSpace($jdkHome)) {
        if ($WithMavenTools) {
            [Console]::Error.WriteLine("ChaosEngine: JAVA_HOME unset; tools-pack JDK preflight will validate before package.")
        }
        return
    }
    $java = Join-Path $jdkHome "bin\java.exe"
    $javac = Join-Path $jdkHome "bin\javac.exe"
    $usable = $false
    if ((Test-Path -LiteralPath $java -PathType Leaf) -and (Test-Path -LiteralPath $javac -PathType Leaf)) {
        $usable = $true
        # Oracle javapath stubs expose leaf names but are reparse points / javapath homes (#7734).
        if ($jdkHome -match '(?i)[\\/]javapath$') { $usable = $false }
        foreach ($leaf in @($java, $javac)) {
            $item = Get-Item -LiteralPath $leaf -Force -ErrorAction SilentlyContinue
            if ($null -ne $item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                $usable = $false
                break
            }
        }
    }
    if ($usable) {
        return
    }
    $managed = Get-ChaosEngineManagedJdkHome
    if (-not [string]::IsNullOrWhiteSpace($managed)) {
        $env:JAVA_HOME = $managed
        $env:Path = (Join-Path $managed "bin") + ";" + $env:Path
        [Console]::Error.WriteLine("ChaosEngine: JAVA_HOME='$jdkHome' is not a usable JDK (missing javac or Oracle javapath/reparse stub); using managed JDK at $managed for this install.")
        return
    }
    $fixNext = '$jdk=''<Adoptium-JDK-25-home>''; [Environment]::SetEnvironmentVariable(''JAVA_HOME'',$jdk,''User''); $env:JAVA_HOME=$jdk; $p=[Environment]::GetEnvironmentVariable(''Path'',''User''); if ($p -notlike (''*''+$jdk+''\bin*'')) { [Environment]::SetEnvironmentVariable(''Path'', ($p.TrimEnd('';'')+'';''+$jdk+''\bin''),''User'') }; open a new PowerShell; verify echo $env:JAVA_HOME; java -version; javac -version; rerun install.'
    throw "CE-INSTALL-FAILED: JAVA_HOME='$jdkHome' is not a JDK with bin\java.exe and bin\javac.exe. fix-next: $fixNext"
}

function Test-ChaosEngineStorePython([string]$Path) {
    # Same suffix as runtime/installer_ux/corners.py is_windows_store_python.
    if ([string]::IsNullOrWhiteSpace($Path)) { return $false }
    $candidates = New-Object System.Collections.Generic.List[string]
    $candidates.Add($Path) | Out-Null
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -ne $item) {
        foreach ($target in @($item.Target)) {
            if ([string]::IsNullOrWhiteSpace([string]$target)) { continue }
            $text = [string]$target
            if (-not [System.IO.Path]::IsPathRooted($text)) {
                $parent = Split-Path -Parent $Path
                if (-not [string]::IsNullOrWhiteSpace($parent)) {
                    $text = Join-Path $parent $text
                }
            }
            $candidates.Add($text) | Out-Null
        }
    }
    $root = [string]$PSScriptRoot
    $helper = if (-not [string]::IsNullOrWhiteSpace($root)) { Join-Path $root "runtime/installer_ux/corners.py" } else { "" }
    $checker = "/usr/bin/python3"
    $isWindowsHost = ($env:OS -eq "Windows_NT") -or ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows))
    foreach ($candidate in $candidates) {
        $name = $candidate.Replace("\", "/").ToLowerInvariant()
        if ($name -match '(^|/)windowsapps/python(3(\.\d+)?)?\.exe$') {
            return $true
        }
        if ($null -ne $item -and $name -like "*microsoft/windowsapps*" -and (-not $item.PSIsContainer) -and $item.Length -eq 0) {
            return $true
        }
        if ((-not $isWindowsHost) -and (-not [string]::IsNullOrWhiteSpace($helper)) -and (Test-Path -LiteralPath $helper) -and (Test-Path -LiteralPath $checker)) {
            & $checker -c @'
import sys
sys.path.insert(0, sys.argv[1])
from runtime.installer_ux.corners import is_windows_store_python
raise SystemExit(0 if is_windows_store_python(sys.argv[2]) else 1)
'@ $root $candidate
            if ($LASTEXITCODE -eq 0) { return $true }
        }
    }
    return $false
}

function Get-ChaosEngineProxy {
    foreach ($name in @("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy")) {
        $value = [Environment]::GetEnvironmentVariable($name)
        if (-not [string]::IsNullOrWhiteSpace($value)) { return $value }
    }
    return ""
}

function Get-ChaosEngineCaBundle {
    if (-not [string]::IsNullOrWhiteSpace($CaBundle)) { return $CaBundle }
    foreach ($name in @("CHAOS_ENGINE_CA_BUNDLE", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")) {
        $value = [Environment]::GetEnvironmentVariable($name)
        if (-not [string]::IsNullOrWhiteSpace($value)) { return $value }
    }
    return ""
}

function Test-ChaosEngineStage0Tty { return (-not [Console]::IsErrorRedirected) -and (-not $Quiet) -and (-not $Json) -and ($env:CHAOS_ENGINE_QUIET -ne "1") -and ($env:CHAOS_ENGINE_JSON -ne "1") }

function Invoke-ChaosEngineCurlDownload([string]$Url, [string]$Destination) {
    # #627: -CommandType Application requires real curl.exe, rejecting PS Invoke-WebRequest alias shadows.
    $curl = Get-Command curl.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($null -eq $curl) { return $false }
    $proxy = Get-ChaosEngineProxy
    $ca = Get-ChaosEngineCaBundle
    if ([string]::IsNullOrWhiteSpace($proxy) -and [string]::IsNullOrWhiteSpace($ca)) { return $false }
    $argv = @(if (Test-ChaosEngineStage0Tty) { "-fL"; "--progress-bar" } else { "-fsSL" }) + @("--connect-timeout", "15", "--max-time", "120", "--speed-time", "20", "--speed-limit", "10240", "--retry", "3", "--retry-delay", "2")
    if (-not [string]::IsNullOrWhiteSpace($proxy)) { $argv += @("--proxy", $proxy) }
    if (-not [string]::IsNullOrWhiteSpace($ca)) { $argv += @("--cacert", $ca) }
    if ([string]::IsNullOrWhiteSpace([string]$env:CHAOS_ENGINE_FIXTURE_ORIGIN)) {
        $argv += @("--proto", "=https", "--tlsv1.2")
    }
    $argv += @("-o", $Destination, $Url)
    & $curl.Source @argv
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to download ChaosEngine bootstrap (network or URL). Check connectivity, then rerun the irm one-liner."
    }
    return $true
}

function Get-ChaosEnginePython {
    # Python 3.14 is the supported floor; an older interpreter falls back to uv-managed Python.
    # Windows Store python3.exe is not an interpreter even when the alias exits 0.
    $floor = "import sys; sys.stdout.write('CEPY' if not (sys.version_info < (3, 14)) else 'OLD')"
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($null -ne $py -and -not (Test-ChaosEngineStorePython ([string]$py.Source))) {
        $nonce = & $py.Source -3 -c $floor 2>$null
        if ($LASTEXITCODE -eq 0 -and ([string]$nonce).Trim() -eq "CEPY") { return @($py.Source, "-3") }
    }
    foreach ($name in @("python3", "python", "python3.exe")) {
        $found = Get-Command $name -ErrorAction SilentlyContinue
        if ($null -eq $found) { continue }
        if (Test-ChaosEngineStorePython ([string]$found.Source)) { continue }
        $nonce = & $found.Source -c $floor 2>$null
        if ($LASTEXITCODE -eq 0 -and ([string]$nonce).Trim() -eq "CEPY") { return @($found.Source) }
    }
    # Self-discover user-space managed Python 3.14+ even when --no-modify-path was used.
    $ceUserHome = if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) { $env:USERPROFILE } else { [Environment]::GetFolderPath("UserProfile") }
    $pointers = @((Join-Path (Get-Location).Path ".chaos-engine-state\hook-python"))
    if (-not [string]::IsNullOrWhiteSpace($ceUserHome)) {
        $pointers += (Join-Path $ceUserHome ".local\state\chaos-engine\hook-python")
    }
    if (-not [string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_STATE_DIR)) {
        $pointers = @((Join-Path $env:CHAOS_ENGINE_STATE_DIR "hook-python")) + $pointers
    }
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $pointers += (Join-Path $env:LOCALAPPDATA "chaos-engine\state\hook-python")
    }
    $managedCandidates = New-Object System.Collections.Generic.List[string]
    foreach ($ptr in $pointers) {
        if ([string]::IsNullOrWhiteSpace($ptr) -or -not (Test-Path -LiteralPath $ptr -PathType Leaf)) { continue }
        try {
            $rec = (Get-Content -LiteralPath $ptr -Raw -Encoding UTF8).Trim()
            if (-not [string]::IsNullOrWhiteSpace($rec)) { $managedCandidates.Add($rec) }
        } catch {}
    }
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $managedCandidates.Add((Join-Path $env:LOCALAPPDATA "chaos-engine\python\signed-3.14\tools\python.exe"))
        $managedCandidates.Add((Join-Path $env:LOCALAPPDATA "chaos-engine\bin\python.exe"))
        foreach ($pyRoot in @((Join-Path $env:LOCALAPPDATA "chaos-engine\python"), (Join-Path $env:LOCALAPPDATA "ce\py"))) {
            if (Test-Path -LiteralPath $pyRoot -PathType Container) {
                Get-ChildItem -LiteralPath $pyRoot -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
                    $managedCandidates.Add($_.FullName)
                }
            }
        }
    }
    if (-not ($IsWindows -or $PSVersionTable.PSVersion.Major -lt 6)) {
        $ceUserData = if (-not [string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_USER_DIR)) { $env:CHAOS_ENGINE_USER_DIR } elseif (-not [string]::IsNullOrWhiteSpace($ceUserHome)) { Join-Path $ceUserHome ".local/share/chaos-engine" } else { "" }
        if (-not [string]::IsNullOrWhiteSpace($ceUserData)) {
            $managedCandidates.Add((Join-Path $ceUserData "bin/python3"))
            $pySub = Join-Path $ceUserData "python"
            if (Test-Path -LiteralPath $pySub -PathType Container) {
                Get-ChildItem -LiteralPath $pySub -Filter "python3*" -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
                    $managedCandidates.Add($_.FullName)
                }
            }
        }
    }
    foreach ($cand in $managedCandidates) {
        if ([string]::IsNullOrWhiteSpace($cand) -or -not (Test-Path -LiteralPath $cand -PathType Leaf)) { continue }
        if (Test-ChaosEngineStorePython $cand) { continue }
        $nonce = & $cand -c $floor 2>$null
        if ($LASTEXITCODE -eq 0 -and ([string]$nonce).Trim() -eq "CEPY") { return @($cand) }
    }
    return $null
}

function Install-ChaosEngineUv([string]$Work) {
    $ceLocalApp = if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) { $env:LOCALAPPDATA } else { [Environment]::GetFolderPath("LocalApplicationData") }
    $ceUserHome = if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) { $env:USERPROFILE } else { [Environment]::GetFolderPath("UserProfile") }
    $uvCandidates = New-Object System.Collections.Generic.List[string]
    $uvOnPath = Get-Command uv.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
    if (-not [string]::IsNullOrWhiteSpace($uvOnPath)) { $uvCandidates.Add($uvOnPath) }
    if (-not [string]::IsNullOrWhiteSpace($ceUserHome)) { $uvCandidates.Add((Join-Path $ceUserHome ".local\bin\uv.exe")) }
    if (-not [string]::IsNullOrWhiteSpace($ceLocalApp)) {
        $uvCandidates.Add((Join-Path $ceLocalApp "chaos-engine\bin\uv.exe"))
        $uvCandidates.Add((Join-Path $ceLocalApp "ce\bin\uv.exe"))
    }
    foreach ($candidate in $uvCandidates) {
        if (-not [string]::IsNullOrWhiteSpace($candidate) -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $candidate
        }
    }
    $architecture = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
    if ($architecture -eq "X64") {
        $target = "x86_64-pc-windows-msvc"
        $digest = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"
    }
    elseif ($architecture -eq "Arm64") {
        $target = "aarch64-pc-windows-msvc"
        $digest = "8499027486706f43a068b484e8ff22cc2eafe84d9207da46de848832544ff404"
    }
    else { throw "Unsupported ChaosEngine platform: Windows/$architecture" }
    $archive = Join-Path $Work "uv.zip"
    $uvUrl = "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-$target.zip"
    if (-not (Invoke-ChaosEngineCurlDownload $uvUrl $archive)) {
        $proxy = Get-ChaosEngineProxy
        if (-not [string]::IsNullOrWhiteSpace($proxy)) {
            Invoke-WebRequest -UseBasicParsing -Uri $uvUrl -OutFile $archive -Proxy $proxy -TimeoutSec 30
        } else {
            Invoke-WebRequest -UseBasicParsing -Uri $uvUrl -OutFile $archive -TimeoutSec 60
        }
    }
    $actual = Get-ChaosEngineFileSha256 $archive
    if ($actual -ne $digest) { throw "uv download checksum verification failed" }
    if (Test-ChaosEngineStage0Tty) { [Console]::Error.WriteLine("ChaosEngine: extracting uv runtime...") }; Expand-ChaosEngineZip $archive $Work
    $uv = Join-Path $Work "uv.exe"
    if (-not (Test-Path -LiteralPath $uv -PathType Leaf)) { throw "uv archive is missing its executable" }
    if ($IsWindows -or $PSVersionTable.PSVersion.Major -lt 6) { Unblock-File -LiteralPath $uv -ErrorAction SilentlyContinue }
    if ([string]::IsNullOrWhiteSpace($ceLocalApp)) { throw "LOCALAPPDATA is unset; cannot persist uv.exe" }
    $binDir = Join-Path $ceLocalApp "chaos-engine\bin"
    New-Item -ItemType Directory -Force -Path $binDir | Out-Null
    $persistedUv = Join-Path $binDir "uv.exe"
    Copy-Item -LiteralPath $uv -Destination $persistedUv -Force
    $uv = $persistedUv
    try {
        & $uv --version | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "uv --version failed" }
    } catch {
        $detail = "$_"
        if (Test-ChaosEngineAppControlBlocked $detail) {
            throw "CE-OS-APP-CONTROL-BLOCKED: Smart App Control blocked uv.exe (WinError 4551/1260). fix-next: winget install --scope user --id Python.Python.3.14 --exact --source winget --accept-source-agreements --accept-package-agreements --silent (signed python.org CPython) or install signed system Python 3.14; uv python install is skipped under Smart App Control"
        }
        throw
    }
    return $uv
}

function Test-ChaosEngineSmartAppControl {
    # #627: Smart App Control (SAC) VerifiedAndReputablePolicyState=1 blocks
    # unsigned child processes. Safe no-op off Windows or when the key is absent.
    $isWindowsHost = ($env:OS -eq "Windows_NT") -or
        ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows))
    if (-not $isWindowsHost) { return $false }
    try {
        $value = Get-ItemPropertyValue -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -Name 'VerifiedAndReputablePolicyState' -ErrorAction Stop
        return ([int]$value -eq 1)
    }
    catch {
        return $false
    }
}

function Test-ChaosEngineAppControlBlocked([string]$Text) {
    # #627 AppControl test: OS code-integrity block (WinError 4551/1260, markers).
    if ([string]::IsNullOrWhiteSpace($Text)) { return $false }
    return $Text -match '(?i)4551|1260|0x800711C7|Application Control|application control policy has blocked|app_control|ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION|ERROR_ACCESS_DISABLED_BY_POLICY|os error 4551|os error 1260|failed to spawn python child process'
}

function Test-ChaosEngineSignedPython([string]$Path) {
    # Signed python.org CPython satisfies Smart App Control; probe errors fail closed.
    if ([string]::IsNullOrWhiteSpace($Path)) { return $false }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    try {
        $signature = Get-AuthenticodeSignature -LiteralPath $Path
        return ($signature.Status -eq [System.Management.Automation.SignatureStatus]::Valid)
    }
    catch {
        return $false
    }
}

function Get-ChaosEngineSignedPython {
    # Candidate order matches Get-ChaosEnginePython, then python.org default roots.
    $candidates = New-Object System.Collections.Generic.List[string]
    $existing = @(Get-ChaosEnginePython)
    foreach ($item in $existing) {
        if (-not [string]::IsNullOrWhiteSpace([string]$item) -and ([string]$item -notin @("-3"))) {
            $candidates.Add([string]$item)
        }
    }
    foreach ($name in @("py", "python", "python3", "python.exe")) {
        $found = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue
        if ($null -ne $found -and -not [string]::IsNullOrWhiteSpace([string]$found.Source)) {
            $candidates.Add([string]$found.Source)
        }
    }
    $ceLocalApp = if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) { $env:LOCALAPPDATA } else { [Environment]::GetFolderPath("LocalApplicationData") }
    $ceUserHome = if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) { $env:USERPROFILE } else { [Environment]::GetFolderPath("UserProfile") }
    $roots = @(
        [Environment]::GetFolderPath("ProgramFiles"),
        [Environment]::GetFolderPath("ProgramFilesX86")
    )
    if (-not [string]::IsNullOrWhiteSpace($ceLocalApp)) { $roots += [System.IO.Path]::Combine($ceLocalApp, "Programs") }
    if (-not [string]::IsNullOrWhiteSpace($ceUserHome)) { $roots += $ceUserHome }
    if (-not [string]::IsNullOrWhiteSpace($ceLocalApp)) {
        $candidates.Add((Join-Path $ceLocalApp "chaos-engine\python\signed-3.14\tools\python.exe"))
    }
    foreach ($root in $roots) {
        if ([string]::IsNullOrWhiteSpace($root)) { continue }
        foreach ($series in @("Python314")) {
            foreach ($rel in @($series, (Join-Path "Python" $series))) {
                $candidates.Add((Join-Path $root (Join-Path $rel "python.exe")))
            }
        }
    }
    foreach ($series in @("314")) {
        $candidates.Add((Join-Path ("C:\Python" + $series) "python.exe"))
    }
    foreach ($candidate in $candidates) {
        if (Test-ChaosEngineStorePython $candidate) { continue }
        if (Test-ChaosEngineSignedPython $candidate) { return $candidate }
    }
    return $null
}

function Install-ChaosEngineSignedNugetPython {
    $ceLocalApp = if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) { $env:LOCALAPPDATA } else { [Environment]::GetFolderPath("LocalApplicationData") }
    if ([string]::IsNullOrWhiteSpace($ceLocalApp)) { return $null }
    $dest = Join-Path $ceLocalApp "chaos-engine\python\signed-3.14"
    $exe = Join-Path $dest "tools\python.exe"
    if (Test-ChaosEngineSignedPython $exe) { return $exe }
    try {
        $pkg = if ("$env:PROCESSOR_ARCHITECTURE".ToUpperInvariant() -eq "ARM64") { "pythonarm64" } else { "python" }
        $parsed = (Read-ChaosEngineUrl "https://api.nuget.org/v3-flatcontainer/$pkg/index.json").Content | ConvertFrom-Json
        $v314 = @($parsed.versions | Where-Object { $_ -match '^3\.14\.\d+$' })
        if ($v314.Count -eq 0) { return $null }
        $ver = [string]$v314[-1]
        $url = "https://api.nuget.org/v3-flatcontainer/$pkg/$ver/$pkg.$ver.nupkg"
        $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("ce-nuget-" + [guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Force -Path $tmp | Out-Null
        $zip = Join-Path $tmp "$pkg.$ver.zip"
        try {
            if (-not (Invoke-ChaosEngineCurlDownload $url $zip)) {
                $px = Get-ChaosEngineProxy
                if (-not [string]::IsNullOrWhiteSpace($px)) { Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip -Proxy $px -TimeoutSec 60 } else { Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip -TimeoutSec 60 }
            }
            if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force -ErrorAction SilentlyContinue }
            New-Item -ItemType Directory -Force -Path $dest | Out-Null
            Expand-ChaosEngineZip $zip $dest
        } finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
        if (Test-ChaosEngineSignedPython $exe) { return $exe }
    } catch { return $null }
    return $null
}

function Install-ChaosEngineSignedPython {
    $existing = Get-ChaosEngineSignedPython
    if (-not [string]::IsNullOrWhiteSpace([string]$existing)) { return [string]$existing }
    $wg = Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($null -eq $wg) { $wg = Get-Command winget -ErrorAction SilentlyContinue }
    if ($null -ne $wg) {
        & $wg.Source install --scope user --id Python.Python.3.14 --exact --source winget --accept-source-agreements --accept-package-agreements --silent --disable-interactivity
        if ($LASTEXITCODE -eq 0) {
            Update-ChaosEngineProcessPath
            $s = Get-ChaosEngineSignedPython
            if (-not [string]::IsNullOrWhiteSpace([string]$s)) { return [string]$s }
        }
    }
    $np = Install-ChaosEngineSignedNugetPython
    if (-not [string]::IsNullOrWhiteSpace([string]$np)) { return [string]$np }
    throw "CE-OS-APP-CONTROL-BLOCKED: Smart App Control blocked an unsigned Python child process. Install signed CPython 3.14 (winget install --scope user --id Python.Python.3.14 --source winget), set UV_PYTHON_PREFERENCE=only-system, and rerun. fix-next: winget install --scope user --id Python.Python.3.14 --exact --source winget --accept-source-agreements --accept-package-agreements --silent"
}

function Install-ChaosEnginePyShim([string]$Interpreter, [string]$ShimDir) {
    # The launcher is embedded in this script. A fresh adopter project has no
    # source checkout and no separate shim file to copy.
    if ([string]::IsNullOrWhiteSpace($Interpreter)) { throw "py shim interpreter is missing" }
    if ([string]::IsNullOrWhiteSpace($ShimDir)) { throw "py shim directory is missing" }
    New-Item -ItemType Directory -Force -Path $ShimDir | Out-Null
    $quoted = $Interpreter.Replace('"', '""')
    $shimPy = Join-Path $ShimDir "windows_py_shim.py"
    $shimQuoted = $shimPy.Replace('"', '""')
    # SHIM-PY-START
    $shimSource = @'
import os
import sys

args = sys.argv[1:]
if not args:
    sys.stderr.write("py shim missing interpreter\n")
    raise SystemExit(2)
interpreter = args[0]
user = args[1:]
if user and user[0] == "-3":
    user = user[1:]
if os.name == "nt":
    import subprocess
    raise SystemExit(subprocess.run([interpreter, *user]).returncode)
os.execv(interpreter, [interpreter, *user])
'@
    # SHIM-PY-END
    Write-ChaosEngineUtf8 $shimPy $shimSource
    # %* stays the original argument list. -3 is an argument of the shim, not of CPython.
    Write-ChaosEngineUtf8 (Join-Path $ShimDir "py.cmd") "@echo off`r`nchcp 65001 >nul`r`n`"$quoted`" `"$shimQuoted`" `"$quoted`" %*`r`n"
    Write-ChaosEngineUtf8 (Join-Path $ShimDir "python.cmd") "@echo off`r`nchcp 65001 >nul`r`n`"$quoted`" %*`r`n"
}

function Write-ChaosEngineHookPythonPointer([string]$Interpreter) {
    if ([string]::IsNullOrWhiteSpace($Interpreter) -or $DryRun) { return }
    $targets = @()
    if (Test-Path -LiteralPath (Join-Path $project ".chaos-engine")) {
        $targets += (Join-Path $project ".chaos-engine-state")
    }
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $targets += (Join-Path $env:LOCALAPPDATA "chaos-engine\state")
    }
    if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
        $targets += (Join-Path $env:USERPROFILE ".local\state\chaos-engine")
    }
    foreach ($d in $targets) {
        if (-not [string]::IsNullOrWhiteSpace($d)) { New-Item -ItemType Directory -Force -Path $d | Out-Null; Write-ChaosEngineUtf8 (Join-Path $d "hook-python") $Interpreter }
    }
}

function Install-ChaosEngineManagedPython([string]$Uv) {
    if (Test-ChaosEngineSmartAppControl) { return }
    $ceLocalApp = if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) { $env:LOCALAPPDATA } else { [Environment]::GetFolderPath("LocalApplicationData") }
    if ([string]::IsNullOrWhiteSpace($ceLocalApp)) { throw "LOCALAPPDATA is unset; cannot install managed Python" }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $ceLocalApp "chaos-engine\python"
    if ([string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_MANAGED_PYTHON_VERSION)) {
        $pyVer = "3.14"
        & $Uv python install 3.14 --no-progress
    } else {
        $pyVer = $env:CHAOS_ENGINE_MANAGED_PYTHON_VERSION
        & $Uv python install $pyVer --no-progress
    }
    if ($LASTEXITCODE -ne 0) { throw "uv-managed Python installation failed" }
    $interpreter = ((& $Uv python find $pyVer) | Out-String).Trim()
    if ([string]::IsNullOrWhiteSpace($interpreter)) {
        $legacy = Join-Path $ceLocalApp "ce\py"
        if (Test-Path -LiteralPath $legacy) { $interpreter = ((& $Uv python find $pyVer --python-preference only-managed) | Out-String).Trim() }
    }
    if ([string]::IsNullOrWhiteSpace($interpreter)) { throw "uv-managed Python was installed but not found" }
    $shimDir = Join-Path $ceLocalApp "chaos-engine\bin"
    $legacyBin = Join-Path $ceLocalApp "ce\bin"
    if ((-not (Test-Path -LiteralPath $shimDir)) -and (Test-Path -LiteralPath $legacyBin)) { $shimDir = $legacyBin }
    Install-ChaosEnginePyShim $interpreter $shimDir
    if ($env:Path -notlike "*${shimDir}*") { $env:Path = "$shimDir;" + $env:Path }
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($null -eq $userPath) { $userPath = "" }
    if ((-not $NoModifyPath) -and ($userPath -notlike "*${shimDir}*")) {
        if ([string]::IsNullOrWhiteSpace($userPath)) { $joined = $shimDir }
        else { $joined = $userPath.TrimEnd(';') + ';' + $shimDir }
        [Environment]::SetEnvironmentVariable("Path", $joined, "User")
    }
    Write-ChaosEngineHookPythonPointer $interpreter
}

function Get-ChaosEngineHeader([object]$Headers, [string]$Name) {
    if ($null -eq $Headers) {
        return $null
    }
    $values = $null
    try {
        if ($Headers.TryGetValues($Name, [ref]$values) -and $null -ne $values) {
            return [string](@($values)[0])
        }
        return $null
    }
    catch {
        Write-Verbose "Retry-After lookup via header API failed"
    }
    try {
        $got = $Headers.GetValues($Name)
        if ($null -ne $got) {
            return [string](@($got)[0])
        }
    }
    catch {
        Write-Verbose "Retry-After lookup via header API failed"
    }
    try {
        $indexed = $Headers[$Name]
        if ($null -ne $indexed) {
            return [string]$indexed
        }
    }
    catch {
        Write-Verbose "Retry-After lookup via header API failed"
    }
    return $null
}

function Get-ChaosEngineRepositoryDigest([string]$Repository) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Repository.ToLowerInvariant())
        $hash = $sha.ComputeHash($bytes)
        return ([System.BitConverter]::ToString($hash)).Replace("-", "").ToLowerInvariant()
    }
    finally {
        $sha.Dispose()
    }
}

function Get-ChaosEngineRemoteBootstrapPath([string]$Prefix) {
    # Public URL is the root shim. That shim forwards to installer/bootstrap.py.
    if (-not [string]::IsNullOrWhiteSpace($Prefix)) {
        return "$Prefix/bootstrap.py"
    }
    return "bootstrap.py"
}

function Get-ChaosEngineLegacyBootstrapPath([string]$Prefix) {
    if (-not [string]::IsNullOrWhiteSpace($Prefix)) {
        return "$Prefix/bootstrap.py"
    }
    return "bootstrap.py"
}

function ConvertFrom-ChaosEngineRawUrl([string]$Text) {
    if ([string]::IsNullOrWhiteSpace($Text)) {
        return $null
    }
    $match = [regex]::Match(
        $Text,
        'https://raw\.githubusercontent\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/(.+?)/install\.(ps1|sh)\b',
        [System.Text.RegularExpressions.RegexOptions]::IgnoreCase
    )
    if (-not $match.Success) {
        return $null
    }
    $repository = $match.Groups[1].Value + "/" + $match.Groups[2].Value
    if ($repository -eq "owner/repository") {
        return $null
    }
    # A ref may contain '/' (feature/x, refs/heads/feature/x). The installer lives
    # either in the nested chaos-engine/ folder or at the repository root, so the
    # ref is everything before that folder (#6495).
    $rest = $match.Groups[3].Value
    if ($rest.EndsWith("/chaos-engine", [System.StringComparison]::Ordinal)) {
        $ref = $rest.Substring(0, $rest.Length - "/chaos-engine".Length)
        $prefix = "chaos-engine"
    }
    else {
        $ref = $rest
        $prefix = ""
    }
    $bootstrapPath = Get-ChaosEngineRemoteBootstrapPath $prefix
    $digest = Get-ChaosEngineRepositoryDigest $repository
    # Nested forwarder whose folded owner/repository matches this digest
    # installs this repository at the root. Other forks keep their own tree.
    if (($digest -in @("784908b613872582bc8185e13b6132a40ace924b406c1b60fa86c1d45eebd135", "3c182968cfeccd4fa251322f2efd50eed4db69ed434173818e83c4c61597bfcb", "1d8f1c41bb88945235b448e770f96a7eece5d24457e116d91ef3f02064aa2c92")) -and $prefix -eq "chaos-engine") {
        $repository = $script:ChaosEngineDefaultRepository
        $ref = "main"
        $prefix = ""
        $bootstrapPath = Get-ChaosEngineRemoteBootstrapPath ""
    }
    return @{
        Repository   = $repository
        Ref          = $ref
        Prefix       = $prefix
        BootstrapUrl = "https://raw.githubusercontent.com/$repository/$ref/$bootstrapPath"
    }
}

function Get-ChaosEngineInvocationText {
    $chunks = New-Object System.Collections.Generic.List[string]
    foreach ($frame in Get-PSCallStack) {
        if ($null -ne $frame.Position -and -not [string]::IsNullOrWhiteSpace($frame.Position.Text)) {
            $chunks.Add([string]$frame.Position.Text)
        }
        if ($null -ne $frame.InvocationInfo -and -not [string]::IsNullOrWhiteSpace($frame.InvocationInfo.Line)) {
            $chunks.Add([string]$frame.InvocationInfo.Line)
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($script:ChaosEngineInvocationLine)) {
        $chunks.Add($script:ChaosEngineInvocationLine)
    }
    $commandLine = [Environment]::CommandLine
    if (-not [string]::IsNullOrWhiteSpace($commandLine)) {
        $chunks.Add([string]$commandLine)
    }
    return $chunks
}

function Test-ChaosEngineSourceTree([string]$ScriptDirectory) {
    if ([string]::IsNullOrWhiteSpace($ScriptDirectory)) {
        return $false
    }
    $skill = $ScriptDirectory
    foreach ($part in "skills/chaos-engine/SKILL.md".Split("/")) {
        $skill = Join-Path $skill $part
    }
    if (Test-Path -LiteralPath $skill) {
        return $true
    }
    $harness = $ScriptDirectory
    foreach ($part in "harness/skills/chaos-engine/SKILL.md".Split("/")) {
        $harness = Join-Path $harness $part
    }
    return Test-Path -LiteralPath $harness
}

function Test-ChaosEngineRepository([string]$Repository) {
    if ([string]::IsNullOrWhiteSpace($Repository)) {
        return $false
    }
    if ($Repository -eq "owner/repository") {
        return $false
    }
    return $Repository -match '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'
}

$script:ChaosEngineDefaultRepository = "AutomatestHQ/chaos-engine"

function Resolve-ChaosEngineSource {
    param([string[]]$Texts)
    if ($null -eq $Texts -or $Texts.Count -eq 0) {
        $Texts = @(Get-ChaosEngineInvocationText)
    }
    foreach ($text in $Texts) {
        $parsed = ConvertFrom-ChaosEngineRawUrl $text
        if ($null -ne $parsed) {
            return $parsed
        }
    }
    $envRepository = [string]$env:CHAOS_ENGINE_REPOSITORY
    if (-not [string]::IsNullOrWhiteSpace($envRepository)) {
        if (-not (Test-ChaosEngineRepository $envRepository)) {
            throw "CHAOS_ENGINE_REPOSITORY must be <owner>/<repository>."
        }
        $ref = [string]$env:CHAOS_ENGINE_BRANCH
        if ([string]::IsNullOrWhiteSpace($ref)) {
            $ref = "main"
        }
        # The standalone repository keeps the source at its root; other repositories
        # keep the legacy nested chaos-engine/ folder. bootstrap.py re-checks the layout.
        if ($envRepository -ieq $script:ChaosEngineDefaultRepository -or $envRepository -ieq "ShaftHQ/chaos-engine" -or $envRepository -ieq "ShaftHQ/chaosengine-harness") {
            return @{
                Repository   = $envRepository
                Ref          = $ref
                Prefix       = ""
                BootstrapUrl = "https://raw.githubusercontent.com/$envRepository/$ref/$(Get-ChaosEngineRemoteBootstrapPath '')"
            }
        }
        return @{
            Repository   = $envRepository
            Ref          = $ref
            Prefix       = "chaos-engine"
            BootstrapUrl = "https://raw.githubusercontent.com/$envRepository/$ref/$(Get-ChaosEngineRemoteBootstrapPath 'chaos-engine')"
        }
    }
    # Latest-from-main channel. The receipt still pins the resolved 40-hex commit.
    return @{
        Repository   = $script:ChaosEngineDefaultRepository
        Ref          = "main"
        Prefix       = ""
        BootstrapUrl = "https://raw.githubusercontent.com/$($script:ChaosEngineDefaultRepository)/main/$(Get-ChaosEngineRemoteBootstrapPath '')"
    }
}

function ConvertTo-ChaosEngineFixtureUrl([string]$Url) {
    $origin = [string]$env:CHAOS_ENGINE_FIXTURE_ORIGIN
    if ([string]::IsNullOrWhiteSpace($origin)) { return $Url }
    $origin = $origin.TrimEnd("/")
    foreach ($prefix in @(
        "https://raw.githubusercontent.com",
        "https://api.github.com",
        "https://codeload.github.com",
        "https://github.com"
    )) {
        if ($Url.StartsWith($prefix)) {
            return $origin + $Url.Substring($prefix.Length)
        }
    }
    return $Url
}

function Read-ChaosEngineUrl([string]$Url) {
    $Url = ConvertTo-ChaosEngineFixtureUrl $Url
    $proxy = Get-ChaosEngineProxy
    $ca = Get-ChaosEngineCaBundle
    if (-not [string]::IsNullOrWhiteSpace($proxy) -or -not [string]::IsNullOrWhiteSpace($ca)) {
        $out = Join-Path ([System.IO.Path]::GetTempPath()) ("ce-dl-" + [guid]::NewGuid().ToString("N"))
        if (Invoke-ChaosEngineCurlDownload $Url $out) {
            try {
                return @{ Content = [System.IO.File]::ReadAllText($out, [System.Text.Encoding]::UTF8) }
            } finally {
                Remove-Item -LiteralPath $out -Force -ErrorAction SilentlyContinue
            }
        }
    }
    $transient = @(408, 425, 429, 500, 502, 503, 504)
    for ($attempt = 0; $attempt -lt 4; $attempt++) {
        $delay = [Math]::Pow(2, $attempt)
        try {
            if (-not [string]::IsNullOrWhiteSpace($proxy)) {
                return Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 20 -Proxy $proxy
            }
            return Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 20
        }
        catch {
            $response = $_.Exception.Response
            $code = $null
            if ($null -ne $response) {
                $code = [int]$response.StatusCode
            }
            $retryAfter = $null
            if ($null -ne $response) {
                $retryAfter = Get-ChaosEngineHeader $response.Headers "Retry-After"
            }
            $retryable = ($null -ne $code -and $transient -contains $code) -or
                ($code -eq 403 -and -not [string]::IsNullOrWhiteSpace($retryAfter))
            if (-not $retryable -or $attempt -eq 3) {
                throw
            }
            if (-not [string]::IsNullOrWhiteSpace($retryAfter)) {
                $parsed = 0.0
                if ([double]::TryParse($retryAfter, [ref]$parsed)) {
                    $delay = $parsed
                }
            }
            elseif ($code -eq 429) {
                $delay = 60
            }
            if ($delay -lt 0 -or $delay -gt 60) {
                throw
            }
            Start-Sleep -Seconds $delay
        }
    }
    throw "Unable to download ChaosEngine bootstrap (network or URL). Check connectivity, then rerun the irm one-liner."
}

# #627 scoped CE surface snapshot. Rollback scope is CE-owned surface only:
# project-root entries named `.chaos-engine*`, EXCEPT `.chaos-engine-state`
# diagnostics, which are never snapshotted, restored, or deleted on restore.
$script:ChaosEngineStateDirectory = ".chaos-engine-state"

function Test-ChaosEngineSurfacePath([string]$Relative) {
    if ([string]::IsNullOrWhiteSpace($Relative)) { return $false }
    $rel = $Relative.Replace("\", "/").TrimStart("/").TrimEnd("/")
    if ([string]::IsNullOrWhiteSpace($rel)) { return $false }
    $top = ($rel -split "/", 2)[0]
    if (-not $top.StartsWith(".chaos-engine", [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
    if ($top.Equals($script:ChaosEngineStateDirectory, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
    return $true
}

function Save-ChaosEngineProjectBytes([string]$Project, [string]$Snap) {
    $root = [System.IO.Path]::GetFullPath($Project)
    $sep = [System.IO.Path]::DirectorySeparatorChar
    if (-not $root.EndsWith($sep)) { $root = $root + $sep }
    $base = $root.TrimEnd($sep)
    if (-not (Test-Path -LiteralPath $base -PathType Container)) { return }
    foreach ($entry in @(Get-ChildItem -LiteralPath $base -Force -ErrorAction SilentlyContinue)) {
        if (-not (Test-ChaosEngineSurfacePath $entry.Name)) { continue }
        if (($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
        if (-not $entry.PSIsContainer) {
            $relative = $entry.Name
            $dest = Join-Path $Snap $relative
            [System.IO.File]::Copy($entry.FullName, $dest, $true)
            continue
        }
        $directory = New-Object System.IO.DirectoryInfo ($entry.FullName)
        foreach ($file in $directory.EnumerateFiles("*", [System.IO.SearchOption]::AllDirectories)) {
            if (($file.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
            $full = $file.FullName
            if (-not $full.StartsWith($root)) { continue }
            $relative = $full.Substring($root.Length).Replace("\", "/")
            if (-not (Test-ChaosEngineSurfacePath $relative)) { continue }
            $dest = Join-Path $Snap ($relative.Replace("/", $sep))
            $parent = [System.IO.Path]::GetDirectoryName($dest)
            if (-not [string]::IsNullOrWhiteSpace($parent)) {
                [System.IO.Directory]::CreateDirectory($parent) | Out-Null
            }
            [System.IO.File]::Copy($full, $dest, $true)
        }
    }
}

function Restore-ChaosEngineProjectBytes([string]$Project, [string]$Snap) {
    if (-not (Test-Path -LiteralPath $Snap)) { return }
    $sep = [System.IO.Path]::DirectorySeparatorChar
    $root = [System.IO.Path]::GetFullPath($Project)
    if (-not $root.EndsWith($sep)) { $root = $root + $sep }
    $snapRoot = [System.IO.Path]::GetFullPath($Snap)
    if (-not $snapRoot.EndsWith($sep)) { $snapRoot = $snapRoot + $sep }
    $base = $root.TrimEnd($sep)
    $known = @{}
    $snapDir = New-Object System.IO.DirectoryInfo ($snapRoot.TrimEnd($sep))
    foreach ($file in $snapDir.EnumerateFiles("*", [System.IO.SearchOption]::AllDirectories)) {
        $full = $file.FullName
        if (-not $full.StartsWith($snapRoot)) { continue }
        $relative = $full.Substring($snapRoot.Length).Replace("\", "/")
        $known[$relative] = $full
    }
    $extras = New-Object System.Collections.Generic.List[string]
    # Only scan CE-owned scoped roots; .chaos-engine-state diagnostics stay untouched.
    foreach ($entry in @(Get-ChildItem -LiteralPath $base -Force -ErrorAction SilentlyContinue)) {
        if (-not (Test-ChaosEngineSurfacePath $entry.Name)) { continue }
        if (($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
        if (-not $entry.PSIsContainer) {
            $relative = $entry.Name
            if (-not $known.ContainsKey($relative)) { $extras.Add($entry.FullName) | Out-Null }
            continue
        }
        $projectDir = New-Object System.IO.DirectoryInfo ($entry.FullName)
        foreach ($file in $projectDir.EnumerateFiles("*", [System.IO.SearchOption]::AllDirectories)) {
            $full = $file.FullName
            if (-not $full.StartsWith($root)) { continue }
            $relative = $full.Substring($root.Length).Replace("\", "/")
            if (-not (Test-ChaosEngineSurfacePath $relative)) { continue }
            if (-not $known.ContainsKey($relative)) { $extras.Add($full) | Out-Null }
        }
    }
    foreach ($extra in $extras) {
        if ($extra -match '(?i)(^|[\\/])\.chaos-engine-state([\\/]|$)') { continue }
        [System.IO.File]::Delete($extra)
    }
    foreach ($relative in @($known.Keys)) {
        if (-not (Test-ChaosEngineSurfacePath ([string]$relative))) { continue }
        $dest = Join-Path $base ([string]$relative).Replace("/", $sep)
        $parent = [System.IO.Path]::GetDirectoryName($dest)
        if (-not [string]::IsNullOrWhiteSpace($parent)) {
            [System.IO.Directory]::CreateDirectory($parent) | Out-Null
        }
        [System.IO.File]::Copy([string]$known[$relative], $dest, $true)
    }
}

function Get-ChaosEngineEffectiveScope([string]$Project) {
    if (-not [string]::IsNullOrWhiteSpace($Scope)) { return $Scope.Trim().ToLowerInvariant() }
    if (-not [string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_SCOPE)) { return $env:CHAOS_ENGINE_SCOPE.Trim().ToLowerInvariant() }
    if ($MigrateToUser) { return "user" }
    if (Test-Path -LiteralPath (Join-Path $Project ".chaos-engine")) { return "project" }
    return "user"
}

function Test-ChaosEngineProjectTarget([string]$Project, [string]$EffectiveScope) {
    if ($EffectiveScope -eq "user" -or $AllowNonProject -or $env:CHAOS_ENGINE_ALLOW_NON_PROJECT -eq "1") { return }
    $resolved = [System.IO.Path]::GetFullPath($Project).TrimEnd('\', '/')
    if ([string]::IsNullOrWhiteSpace($resolved)) { $resolved = [System.IO.Path]::GetFullPath($Project) }
    $root = [System.IO.Path]::GetPathRoot($resolved)
    $isRoot = -not [string]::IsNullOrWhiteSpace($root) -and ($resolved.TrimEnd('\', '/') -eq $root.TrimEnd('\', '/'))
    $homeDir = if (-not [string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_USER_HOME)) { $env:CHAOS_ENGINE_USER_HOME } else { [Environment]::GetFolderPath("UserProfile") }
    $resolvedHome = if (-not [string]::IsNullOrWhiteSpace($homeDir)) { [System.IO.Path]::GetFullPath($homeDir).TrimEnd('\', '/') } else { "" }
    $sysDirsWin = @("c:\windows", "c:\program files", "c:\program files (x86)", "c:\programdata")
    if (-not [string]::IsNullOrWhiteSpace($env:SystemRoot)) { $sysDirsWin += $env:SystemRoot.TrimEnd('\', '/').ToLowerInvariant() }
    $sysDirsPosix = @("/", "/usr", "/etc", "/bin", "/sbin", "/lib", "/lib64", "/opt", "/var", "/tmp", "/private/tmp", "/System", "/Library", "/Applications")
    if ($isRoot -or (-not [string]::IsNullOrWhiteSpace($resolvedHome) -and $resolved.Equals($resolvedHome, [System.StringComparison]::OrdinalIgnoreCase)) -or ($sysDirsWin -contains $resolved.ToLowerInvariant()) -or ($sysDirsPosix -contains $resolved)) {
        [Console]::Error.WriteLine("ChaosEngine: refused - $resolved is not a project (refused root/home/system directory).")
        [Console]::Error.WriteLine("fix-next: cd into your project folder and rerun, or pass -AllowNonProject")
        exit 2
    }
    $hasGit = $false
    $cursor = $resolved
    while (-not [string]::IsNullOrWhiteSpace($cursor)) {
        if (Test-Path -LiteralPath (Join-Path $cursor ".git")) { $hasGit = $true; break }
        $parent = [System.IO.Path]::GetDirectoryName($cursor)
        if ([string]::IsNullOrWhiteSpace($parent) -or $parent -eq $cursor) { break }
        $cursor = $parent
    }
    $markers = @(".git", ".chaos-engine", ".chaos-engine-user", ".chaos-engine.toml", ".chaos-engine.local.toml", "package.json", "pyproject.toml", "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "go.mod", "Cargo.toml", "AGENTS.md")
    $hasMarker = $false
    foreach ($m in $markers) {
        if (Test-Path -LiteralPath (Join-Path $resolved $m)) { $hasMarker = $true; break }
    }
    if (-not $hasMarker) {
        foreach ($glob in @("*.csproj", "*.sln")) {
            if (@(Get-ChildItem -LiteralPath $resolved -Filter $glob -ErrorAction SilentlyContinue).Count -gt 0) {
                $hasMarker = $true; break
            }
        }
    }
    if (-not $hasGit -and -not $hasMarker) {
        [Console]::Error.WriteLine("ChaosEngine: refused - $resolved is not a project (no git repo or project files).")
        [Console]::Error.WriteLine("fix-next: cd into your project folder and rerun, or pass -AllowNonProject")
        exit 2
    }
    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
    if ($null -ne $gitCmd) {
        try {
            $top = (& $gitCmd.Source -C $resolved rev-parse --show-toplevel 2>$null | Out-String).Trim()
            if (-not [string]::IsNullOrWhiteSpace($top)) {
                $topFull = [System.IO.Path]::GetFullPath($top).TrimEnd('\', '/')
                if (-not $topFull.Equals($resolved, [System.StringComparison]::OrdinalIgnoreCase)) {
                    [Console]::Error.WriteLine("ChaosEngine: warning - not at git top-level; consider cd `"$topFull`"")
                }
            }
        } catch {
            # Ignore git lookup failures during preflight
        }
    }
}

function Install-ChaosEngineFromBundle([string]$Bundle, [string]$Project) {
    if (-not (Test-Path -LiteralPath $Bundle -PathType Leaf)) {
        throw "--from-bundle not found: $Bundle"
    }
    $bundleScope = Get-ChaosEngineEffectiveScope $Project
    Test-ChaosEngineProjectTarget -Project $Project -EffectiveScope $bundleScope
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $work = Join-Path ([System.IO.Path]::GetTempPath()) ("ce-bundle-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $work | Out-Null
    $done = $false
    try {
        $zip = [System.IO.Compression.ZipFile]::OpenRead($Bundle)
        try {
            $manifestEntry = $zip.GetEntry("chaos-engine-bundle.json")
            if ($null -eq $manifestEntry) { throw "bundle checksum mismatch: chaos-engine-bundle.json" }
            $reader = New-Object System.IO.StreamReader ($manifestEntry.Open())
            try { $manifestText = $reader.ReadToEnd() } finally { $reader.Dispose() }
            $manifest = $manifestText | ConvertFrom-Json
            $files = $manifest.files
            if ($null -eq $files) { throw "bundle checksum mismatch: manifest" }
            $checked = @()
            foreach ($prop in @($files.PSObject.Properties)) {
                $name = [string]$prop.Name
                $digest = ([string]$prop.Value).ToLowerInvariant()
                if ([System.IO.Path]::IsPathRooted($name) -or $name.Contains("..") -or $name.Contains("\")) {
                    throw "bundle checksum mismatch: $name"
                }
                $entry = $zip.GetEntry($name)
                if ($null -eq $entry) { throw "bundle checksum mismatch: $name" }
                $stream = $entry.Open()
                $sha = [System.Security.Cryptography.SHA256]::Create()
                try {
                    $actual = ([System.BitConverter]::ToString($sha.ComputeHash($stream))).Replace("-", "").ToLowerInvariant()
                } finally {
                    $sha.Dispose()
                    $stream.Dispose()
                }
                if ($actual -ne $digest) { throw "bundle checksum mismatch: $name" }
                $checked += $name
            }
            foreach ($name in $checked) {
                $entry = $zip.GetEntry($name)
                $target = Join-Path $work $name
                $parent = [System.IO.Path]::GetDirectoryName($target)
                if (-not [string]::IsNullOrWhiteSpace($parent)) {
                    [System.IO.Directory]::CreateDirectory($parent) | Out-Null
                }
                $output = [System.IO.File]::Create($target)
                $entryStream = $entry.Open()
                try { $entryStream.CopyTo($output) } finally { $entryStream.Dispose(); $output.Dispose() }
            }
        } finally { $zip.Dispose() }
        $python = @(Get-ChaosEnginePython)
        $exe = ""
        if ($python.Count -ge 1) { $exe = [string]$python[0] }
        if ([string]::IsNullOrWhiteSpace($exe)) { throw "Python 3.14+ is required for --from-bundle." }
        $argv = @()
        if ($python.Count -gt 1) { $argv = @($python[1..($python.Count - 1)]) }
        $bootstrap = Join-Path $work "bootstrap.py"
        $argv += @($bootstrap, "--project", $Project)
        if ($DryRun) { $argv += "--dry-run" }
        if ($Yes) { $argv += "--yes" }
        if ($Json) { $argv += "--json" }
        if ($Quiet) { $argv += "--quiet" }
        if ($AllowNonProject) { $argv += "--allow-non-project" }
        if ($AllowDowngrade) { $argv += "--allow-downgrade" }
        if ($KeepBackup) { $argv += "--keep-backup" }
        if ($OverwriteEdits) { $argv += "--overwrite-edits" }
        if ($BuildDsl -or $InitDsl) { $argv += "--build-dsl" }
        if ($NoStoreSchedule) { $argv += "--no-store-schedule" }
        if (-not [string]::IsNullOrWhiteSpace($Scope)) { $argv += @("--scope", $Scope) }
        & $exe @argv
        if ($LASTEXITCODE -eq 0) { $done = $true }
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (-not $done) { exit 130 }
}

if ($ParseOnly) {
    return
}
if ($ProvisionPythonShim) {
    Install-ChaosEnginePyShim ([string]$env:CHAOS_ENGINE_SHIM_INTERPRETER) ([string]$env:CHAOS_ENGINE_SHIM_DIR)
    return
}

$interactiveRequested = $Interactive
if ($env:CHAOS_ENGINE_MIGRATE_TO_USER -in @("1", "true", "TRUE")) {
    $MigrateToUser = $true
}

$source = Resolve-ChaosEngineSource
$repository = [string]$source.Repository
$branch = [string]$env:CHAOS_ENGINE_BRANCH
if ([string]::IsNullOrWhiteSpace($branch)) {
    $branch = [string]$source.Ref
}
if ([string]::IsNullOrWhiteSpace($branch)) {
    $branch = "main"
}
$bootstrapUrl = [string]$source.BootstrapUrl
if (-not [string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_BRANCH)) {
    $prefix = [string]$source.Prefix
    $bootstrapPath = Get-ChaosEngineRemoteBootstrapPath $prefix
    $bootstrapUrl = "https://raw.githubusercontent.com/$repository/$branch/$bootstrapPath"
}
$project = (Get-Location).Path
$localBootstrap = $null
if ((-not [string]::IsNullOrWhiteSpace($PSScriptRoot)) -and (Test-ChaosEngineSourceTree $PSScriptRoot)) {
    $preferred = Join-Path $PSScriptRoot "installer/bootstrap.py"
    $legacy = Join-Path $PSScriptRoot "bootstrap.py"
    if (Test-Path -LiteralPath $preferred) {
        $localBootstrap = $preferred
    }
    elseif (Test-Path -LiteralPath $legacy) {
        $localBootstrap = $legacy
    }
}
if ($env:CHAOS_ENGINE_RESOLVE_ONLY -eq "1") {
    $localFlag = "remote"
    if ($null -ne $localBootstrap) {
        $localFlag = "local"
    }
    Write-Output "$repository|$branch|$localFlag|$bootstrapUrl"
    return
}
if ($env:CHAOS_ENGINE_ARGV_ONLY -eq "1") {
    $preview = @("--project", $project, "--repository", $repository, "--branch", $branch)
    if ($DryRun) { $preview += "--dry-run" }
    if ($Yes) { $preview += "--yes" }
    if ($Json) { $preview += "--json" }
    if ($Quiet) { $preview += "--quiet" }
    if ($NoColor) { $preview += "--no-color" }
    if (-not [string]::IsNullOrWhiteSpace($Color)) { $preview += @("--color", $Color) }
    if ($Ascii) { $preview += "--ascii" }
    if ($NoHyperlinks) { $preview += "--no-hyperlinks" }
    if ($CopyPrompt) { $preview += "--copy-prompt" }
    if ($NoModifyPath) { $preview += "--no-modify-path" }
    if ($KeepEdits) { $preview += "--keep-edits" }
    if ($Offline) { $preview += "--offline" }
    if ($Force) { $preview += "--force" }
    if ($NoAutoAddons) { $preview += "--no-auto-addons" }
    if ($SkipPackPostInstall) { $preview += "--skip-pack-post-install" }
    if (-not [string]::IsNullOrWhiteSpace($Version)) { $preview += @("--version", $Version) }
    if (-not [string]::IsNullOrWhiteSpace($ShaftSkillsVersion)) { $preview += @("--shaft-skills-version", $ShaftSkillsVersion) }
    if (-not [string]::IsNullOrWhiteSpace($Hosts)) { $preview += @("--hosts", $Hosts) }
    if ($WithoutCaveman) { $preview += "--without-caveman" }
    if ($WithoutIcmArchitect) { $preview += "--without-icm-architect" }
    if (-not [string]::IsNullOrWhiteSpace($Config)) { $preview += @("--config", $Config) }
    if (-not [string]::IsNullOrWhiteSpace($Scope)) { $preview += @("--scope", $Scope) }
    if (-not [string]::IsNullOrWhiteSpace($Mode)) { $preview += @("--mode", $Mode) }
    if (-not [string]::IsNullOrWhiteSpace($InstructionsPlacement)) { $preview += @("--instructions-placement", $InstructionsPlacement) }
    if (-not [string]::IsNullOrWhiteSpace($UserHosts)) { $preview += @("--user-hosts", $UserHosts) }
    if ($IncludeLocal) { $preview += "--include-local" }
    if ($AllowDirty) { $preview += "--allow-dirty" }
    if ($AllowNonProject) { $preview += "--allow-non-project" }
    if ($AllowDowngrade) { $preview += "--allow-downgrade" }
    if ($KeepBackup) { $preview += "--keep-backup" }
    if ($OverwriteEdits) { $preview += "--overwrite-edits" }
    if ($ForceReplaceSourceTree) { $preview += "--force-replace-source-tree" }
    if ($NoUserHooks) { $preview += "--no-user-hooks" }
    if ($NoOptimize) { $preview += "--no-optimize" }
    if ($NoStoreSchedule) { $preview += "--no-store-schedule" }
    if ($MigrateToUser) { $preview += "--migrate-to-user" }
    if ($BuildDsl -or $InitDsl) { $preview += "--build-dsl" }
    $preview += @(ConvertTo-ChaosEngineAddOnFlags $AddOnSwitches)
    Write-Output ($preview -join " ")
    return
}
if (-not [string]::IsNullOrWhiteSpace($FromBundle)) {
    Install-ChaosEngineFromBundle -Bundle $FromBundle -Project $project
    return
}
$script:ChaosEngineStage0Noted = $false
function Write-ChaosEngineStage0Note {
    if ($script:ChaosEngineStage0Noted) { return }
    $script:ChaosEngineStage0Noted = $true
    $root = if ([string]::IsNullOrWhiteSpace($project)) { (Get-Location).Path } else { $project }
    [Console]::Error.WriteLine("Installing ChaosEngine into $root from ${repository}@${branch}")
    if (-not [string]::IsNullOrWhiteSpace($bootstrapUrl)) {
        [Console]::Error.WriteLine("Download: $bootstrapUrl")
    }
}
$work = $null
$snap = $null
$rollback = $null
$snapReady = $false
$rollbackReady = $false
$done = $false
$bootstrapExit = 0
try {
    Update-ChaosEngineProcessPath
    $python = Get-ChaosEnginePython
    $lifecycleWords = @("verify", "uninstall", "restore-edits", "rollback", "repair", "doctor")
    if ([string]::IsNullOrWhiteSpace($Lifecycle) -and $AddOnSwitches -and ($lifecycleWords -contains $AddOnSwitches[0])) {
        $Lifecycle = $AddOnSwitches[0]
        for ($i = 1; $i -lt $AddOnSwitches.Count; $i++) {
            if ($AddOnSwitches[$i] -eq "--component" -and ($i + 1) -lt $AddOnSwitches.Count) {
                $Component = $AddOnSwitches[$i + 1]
            }
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($Lifecycle)) {
        $installer = Join-Path $project ".chaos-engine\install.py"
        if (-not (Test-Path -LiteralPath $installer)) {
            $userRoots = @()
            if (-not [string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_USER_DIR)) { $userRoots += $env:CHAOS_ENGINE_USER_DIR }
            if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) { $userRoots += (Join-Path $env:LOCALAPPDATA "chaos-engine") }
            foreach ($ur in $userRoots) {
                $userShim = Join-Path $ur "bin\chaosengine-harness.cmd"
                if (Test-Path -LiteralPath $userShim) {
                    $lifeArgs = @($Lifecycle, "--project", $project)
                    if (-not [string]::IsNullOrWhiteSpace($Component)) {
                        $lifeArgs += @("--component", $Component)
                    }
                    & $userShim @lifeArgs
                    exit $LASTEXITCODE
                }
            }
        }
        if ($null -eq $python) {
            throw "Python 3.14+ is required for $Lifecycle. fix-next: install Python 3.14 or rerun the one-liner once so it can provision Python."
        }
        $lifeArgs = @($Lifecycle, "--project", $project)
        if (-not [string]::IsNullOrWhiteSpace($Component)) {
            $lifeArgs += @("--component", $Component)
        }
        $invoke = @($python) + @($installer) + $lifeArgs
        & $invoke[0] @($invoke[1..($invoke.Length - 1)])
        exit $LASTEXITCODE
    }
    if ($env:CHAOS_ENGINE_PYTHON_PROBE_ONLY -eq "1") {
        if ($null -eq $python) {
            Write-Output ""
        } else {
            Write-Output (Split-Path -Leaf ([string]@($python)[0]))
        }
        return
    }
    # LongPathsEnabled check -- print one fix hint if missing or 0, then continue.
    try {
        $lpVal = Get-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction SilentlyContinue | Select-Object -ExpandProperty LongPathsEnabled -ErrorAction SilentlyContinue
        if ($null -eq $lpVal -or [int]$lpVal -eq 0) {
            Write-Warning "Windows LongPathsEnabled is off; long .chaos-engine paths may truncate. fix-next: Set-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -Value 1; restart PowerShell; rerun install."
        }
        if ($project -match '(?i)\\OneDrive(\s*-|\\)') {
            Write-Warning "This project is under OneDrive. Real-time sync can lock .chaos-engine-state/. Exclude .chaos-engine-state/ or use a local dev folder."
        }
    } catch {
        # Missing registry key must not crash the script.
    }

    $effectiveScope = Get-ChaosEngineEffectiveScope $project
    if ($effectiveScope -ne "user") {
        Test-ChaosEngineProjectTarget -Project $project -EffectiveScope $effectiveScope
    }
    Assert-ChaosEngineMavenToolsJdkPreflight -WithMavenTools:$WithMavenTools -MavenToolsMode $MavenToolsMode
    function Write-ChaosEngineImmediateStatus([string]$Message) {
        if (-not (Test-ChaosEngineStage0Tty)) { return }
        [Console]::Error.WriteLine($Message)
    }
    Write-ChaosEngineImmediateStatus "ChaosEngine: starting ${effectiveScope}-scoped installation (${repository}@${branch})..."
    Write-ChaosEngineImmediateStatus "ChaosEngine: resolving ${repository}@${branch}..."
    $work = Join-Path ([System.IO.Path]::GetTempPath()) ("chaos-engine-bootstrap-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $work | Out-Null
    $bootstrap = Join-Path $work "bootstrap.py"
    if ($PSBoundParameters.ContainsKey("Verbose")) {
        Write-ChaosEngineStage0Note
    }
    # #7766: locate or provision Python 3.14+ before the download/lifecycle prompt.
    $managedUv = $null
    if ($null -ne $python) {
        Write-ChaosEngineImmediateStatus "  Set up Python   found 3.14+"
        if (Test-ChaosEngineSmartAppControl) {
            Write-ChaosEngineImmediateStatus "  Preflight SAC   Smart App Control active: unsigned native DLLs (.pyd/cygrpc) will fall back to stdlib sqlite_exact if blocked"
        }
    }
    else {
        Write-ChaosEngineImmediateStatus "  Set up Python   download uv / verify uv / install Python 3.14"
        Write-ChaosEngineImmediateStatus "ChaosEngine: downloading Python 3.14 runtime..."
        if (Test-ChaosEngineSmartAppControl) {
            Write-ChaosEngineImmediateStatus "  Preflight SAC   Smart App Control active: unsigned native DLLs (.pyd/cygrpc) will fall back to stdlib sqlite_exact if blocked"
            # #627/#1552: Smart App Control blocks unsigned uv-managed interpreters and native .pyd DLLs;
            # SAC skips uv python install. Use signed system CPython or
            # winget-install signed python.org CPython; else CE-OS-APP-CONTROL-BLOCKED.
            $python = @(Install-ChaosEngineSignedPython)
            if ($python.Count -eq 0 -or [string]::IsNullOrWhiteSpace([string]$python[0])) {
                throw "CE-OS-APP-CONTROL-BLOCKED: no signed Python available under Smart App Control."
            }
            Write-ChaosEngineHookPythonPointer ([string]$python[0])
        }
        else {
            $managedUv = Install-ChaosEngineUv $work
            Install-ChaosEngineManagedPython $managedUv
        }
    }
    if ($interactiveRequested -and ($Yes -or $env:CI -eq "1")) {
        $interactiveRequested = $false
    }
    if ($interactiveRequested) {
        if ([Console]::IsInputRedirected) {
            throw "a prompt is required. fix-next: pass -Yes"
        }
        $answer = Read-Host "Confirm Download bootstrap from $bootstrapUrl? [y/N]"
        if ($answer.ToLowerInvariant() -notin @("y", "yes")) {
            throw "ChaosEngine installation cancelled before Download bootstrap"
        }
    }
    if ($PSBoundParameters.ContainsKey("Verbose")) {
        Write-ChaosEngineStage0Note
    }
    if ($null -ne $localBootstrap) {
        Copy-Item -LiteralPath $localBootstrap -Destination $bootstrap
    }
    else {
        Write-ChaosEngineImmediateStatus "ChaosEngine: downloading installer bootstrap..."
        $response = $null
        try {
            $response = Read-ChaosEngineUrl $bootstrapUrl
        }
        catch {
            $fallbackUrl = [regex]::Replace($bootstrapUrl, '(?<!/installer)/bootstrap\.py$', '/installer/bootstrap.py')
            if ($fallbackUrl -ne $bootstrapUrl) {
                $response = Read-ChaosEngineUrl $fallbackUrl
            }
            else {
                throw
            }
        }
        Write-ChaosEngineUtf8 $bootstrap ([string]$response.Content)
    }
    # The root shim runpy-loads installer/bootstrap.py beside it. Fetch that
    # sibling into the same temp dir so the shim resolves before Python starts.
    $shimBody = [System.IO.File]::ReadAllText($bootstrap, [System.Text.Encoding]::UTF8)
    if ($null -eq $localBootstrap -and $shimBody.Length -lt 4096 -and $shimBody.Contains("runpy") -and $shimBody.Contains("installer/bootstrap.py")) {
        $siblingUrl = [regex]::Replace($bootstrapUrl, '(?<!/installer)/bootstrap\.py$', '/installer/bootstrap.py')
        if ($siblingUrl -ne $bootstrapUrl) {
            $siblingResponse = Read-ChaosEngineUrl $siblingUrl
            $siblingDir = Join-Path $work "installer"
            New-Item -ItemType Directory -Path $siblingDir -Force | Out-Null
            $siblingPath = Join-Path $siblingDir "bootstrap.py"
            Write-ChaosEngineUtf8 $siblingPath ([string]$siblingResponse.Content)
        }
    }
    $arguments = @($bootstrap, "--project", $project, "--repository", $repository, "--branch", $branch)
    if ($WithMavenTools) { $arguments += "--with-maven-tools" }
    if ($MavenToolsMode -eq "docker") { $arguments += @("--maven-tools-mode", "docker") }
    if ($DryRun) { $arguments += "--dry-run" }
    if ($Yes) { $arguments += "--yes" }
    if ($Json) { $arguments += "--json" }
    if ($Quiet) { $arguments += "--quiet" }
    if ($NoColor) { $arguments += "--no-color" }
    if (-not [string]::IsNullOrWhiteSpace($Color)) { $arguments += @("--color", $Color) }
    if ($Ascii) { $arguments += "--ascii" }
    if ($NoHyperlinks) { $arguments += "--no-hyperlinks" }
    if ($CopyPrompt) { $arguments += "--copy-prompt" }
    if ($NoModifyPath) { $arguments += "--no-modify-path" }
    if ($KeepEdits) { $arguments += "--keep-edits" }
    if ($Offline) { $arguments += "--offline" }
    if ($Force) { $arguments += "--force" }
    if ($NoAutoAddons) { $arguments += "--no-auto-addons" }
    if ($SkipPackPostInstall) { $arguments += "--skip-pack-post-install" }
    if (-not [string]::IsNullOrWhiteSpace($Version)) { $arguments += @("--version", $Version) }
    if (-not [string]::IsNullOrWhiteSpace($ShaftSkillsVersion)) { $arguments += @("--shaft-skills-version", $ShaftSkillsVersion) }
    if ($interactiveRequested -and -not $Yes -and $env:CI -ne "1") { $arguments += "--interactive" }
    if (-not [string]::IsNullOrWhiteSpace($Hosts)) { $arguments += @("--hosts", $Hosts) }
    # -Verbose is the CmdletBinding common parameter; irm|iex callers use CHAOS_ENGINE_VERBOSE=1.
    if ($PSBoundParameters.ContainsKey("Verbose")) { $arguments += "--verbose" }
    if ($WithoutMemory) { $arguments += "--without-memory" }
    if ($WithoutMempalace) { $arguments += "--without-mempalace" }
    if ($WithoutGraphify) { $arguments += "--without-graphify" }
    if ($WithoutPonytail) { $arguments += "--without-ponytail" }
    if ($WithoutCaveman) { $arguments += "--without-caveman" }
    if ($WithoutIcmArchitect) { $arguments += "--without-icm-architect" }
    if (-not [string]::IsNullOrWhiteSpace($Config)) { $arguments += @("--config", $Config) }
    if (-not [string]::IsNullOrWhiteSpace($Scope)) { $arguments += @("--scope", $Scope) }
    if (-not [string]::IsNullOrWhiteSpace($Mode)) { $arguments += @("--mode", $Mode) }
    if (-not [string]::IsNullOrWhiteSpace($InstructionsPlacement)) { $arguments += @("--instructions-placement", $InstructionsPlacement) }
    if (-not [string]::IsNullOrWhiteSpace($UserHosts)) { $arguments += @("--user-hosts", $UserHosts) }
    if ($IncludeLocal) { $arguments += "--include-local" }
    if ($AllowDirty) { $arguments += "--allow-dirty" }
    if ($AllowNonProject) { $arguments += "--allow-non-project" }
    if ($AllowDowngrade) { $arguments += "--allow-downgrade" }
    if ($KeepBackup) { $arguments += "--keep-backup" }
    if ($OverwriteEdits) { $arguments += "--overwrite-edits" }
    if ($ForceReplaceSourceTree) { $arguments += "--force-replace-source-tree" }
    if ($NoUserHooks) { $arguments += "--no-user-hooks" }
    if ($NoOptimize) { $arguments += "--no-optimize" }
    if ($NoStoreSchedule) { $arguments += "--no-store-schedule" }
    if ($MigrateToUser) { $arguments += "--migrate-to-user" }
    if ($BuildDsl -or $InitDsl) { $arguments += "--build-dsl" }
    $arguments += @(ConvertTo-ChaosEngineAddOnFlags $AddOnSwitches)
    if ($null -ne $managedUv) {
        $invoke = @($managedUv, "run", "--no-project", "--managed-python") + $arguments
    }
    else { $invoke = @($python) + $arguments }
    Write-ChaosEngineImmediateStatus "ChaosEngine: launching installer..."
    & $invoke[0] @($invoke[1..($invoke.Length - 1)])
    if ($LASTEXITCODE -ne 0) {
        $cause = $null
        $traceCandidates = @((Join-Path $project ".chaos-engine-state\install-trace.json"))
        if (-not [string]::IsNullOrWhiteSpace($env:CHAOS_ENGINE_STATE_DIR)) { $traceCandidates += (Join-Path $env:CHAOS_ENGINE_STATE_DIR "install-trace.json") }
        if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) { $traceCandidates += (Join-Path $env:LOCALAPPDATA "chaos-engine\state\install-trace.json") }
        $trace = ($traceCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1)
        if ($trace) {
            try {
                $payload = Get-Content -LiteralPath $trace -Raw -Encoding UTF8 | ConvertFrom-Json
                $cause = [string]$payload.result.cause
            }
            catch {
                $cause = $null
            }
        }
        $code = $LASTEXITCODE
        if (-not [string]::IsNullOrWhiteSpace($cause)) {
            [Console]::Error.WriteLine("ChaosEngine bootstrap failed with exit ${code}: $cause")
        }
        else {
            [Console]::Error.WriteLine("ChaosEngine bootstrap failed with exit $code")
        }
        $bootstrapExit = $code
    }
    else {
        $done = $true
    }
}
catch {
    Write-ChaosEngineStage0Note
    $rawCause = if ($null -ne $_.Exception -and -not [string]::IsNullOrWhiteSpace($_.Exception.Message)) {
        $_.Exception.Message
    } else {
        [string]$_
    }
    $oneLine = ($rawCause -replace "[\r\n]+", " ").Trim()
    $lineOut = if ($oneLine.StartsWith("CE-INSTALL-FAILED")) { $oneLine } else { "CE-INSTALL-FAILED: $oneLine" }
    if ($lineOut -notmatch "(?i)fix-next:") {
        $lineOut = "$lineOut fix-next: verify Python 3.14+ (py -3 --version) and network/proxy settings, or run a saved copy of install.ps1 with -Verbose."
    }
    [Console]::Error.WriteLine($lineOut)
    exit 1
}
finally {
    if ($null -ne $work) {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
if (-not $done -and $bootstrapExit -ne 0) {
    exit $bootstrapExit
}
