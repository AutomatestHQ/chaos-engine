# Static ChaosEngine PowerShell hook locator/launcher (#1211, #7667).
# Preserves Cursor pipeline $input forwarding (#511), parent walk (#7874),
# linked-worktree adopt, consumer Stop, hook-python, and Windows Store-stub skip (#742).
$z = @($input)
$hArgs = @($args)
$hostName = if ($hArgs.Count -gt 0) { [string]$hArgs[0] } else { '' }
$eventName = if ($hArgs.Count -gt 1) { [string]$hArgs[1] } else { '' }
$isStop = $eventName -ieq 'stop'
$k = '{"decision":"block","reason":"no Python 3.14+; reinstall"}'
$rel = '.chaos-engine/hooks/launch.py'
$r = @{}
function u($p, $withStdin = $true) {
    foreach ($i in 'python3', 'py', 'python') {
        $c = Get-Command $i -ErrorAction SilentlyContinue
        if ($c -and $c.Source -notlike '*WindowsApps*') {
            if ($i -eq 'py') {
                if ($withStdin -and $z.Count -gt 0) { $z | & $c -3 @p } else { & $c -3 @p }
            } else {
                if ($withStdin -and $z.Count -gt 0) { $z | & $c @p } else { & $c @p }
            }
            if ($LASTEXITCODE -ne 9009) {
                $r.v = 1
                return
            }
        }
    }
}
$d = $PWD.Path
while ($d -and -not (Test-Path -LiteralPath (Join-Path $d $rel))) {
    $n = Split-Path $d
    if (-not $n -or $n -eq $d) { $d = ''; break }
    $d = $n
}
if (-not $d) {
    $envDir = if ($hostName -eq 'gemini' -and $env:GEMINI_PROJECT_DIR) { $env:GEMINI_PROJECT_DIR } else { $env:CLAUDE_PROJECT_DIR }
    if ($envDir -and (Test-Path -LiteralPath (Join-Path $envDir $rel))) {
        $d = $envDir
    }
}
if (-not $d -and (Get-Command git -ErrorAction SilentlyContinue)) {
    $c = git rev-parse --git-common-dir 2>$null
    if ($c) {
        $resolved = Resolve-Path -LiteralPath $c -ErrorAction SilentlyContinue
        $common = if ($resolved) { $resolved.Path } else { $c }
        $p = if ($common -match '[\\/]\.git$' -or $common -eq '.git') { Split-Path $common } else { $common }
        :adopt foreach ($b in 'runtime/worktree_overlay.py', 'worktree_overlay.py') {
            foreach ($n in '.chaos-engine', 'chaos-engine', '.') {
                $s = Join-Path $p "$n/$b"
                if (Test-Path -LiteralPath $s) {
                    $null = u @($s, 'adopt') $false 2>&1
                    break adopt
                }
            }
        }
        $top = git rev-parse --show-toplevel 2>$null
        if ($top -and (Test-Path -LiteralPath (Join-Path $top $rel))) {
            $d = $top
        } elseif ($p -and (Test-Path -LiteralPath (Join-Path $p $rel))) {
            $d = $p
        }
    }
}
if (-not $d) {
    $hasCe = $false
    $probe = $PWD.Path
    while ($probe) {
        if (Test-Path -LiteralPath (Join-Path $probe '.chaos-engine') -PathType Container) { $hasCe = $true; break }
        $nxt = Split-Path $probe
        if (-not $nxt -or $nxt -eq $probe) { break }
        $probe = $nxt
    }
    if ($isStop -and -not $hasCe) {
        [Console]::Error.WriteLine('no-harness-runtime')
        exit 0
    }
    $k
    exit 2
}
$a = @((Join-Path $d $rel)) + $hArgs
$ptr = Join-Path $d '.chaos-engine-state/hook-python'
if (Test-Path -LiteralPath $ptr) {
    $pyExe = (Get-Content -LiteralPath $ptr -TotalCount 1 -ErrorAction SilentlyContinue)
    if ($pyExe) { $pyExe = $pyExe.Trim() }
    if ($pyExe -and (Test-Path -LiteralPath $pyExe)) {
        if ($z.Count -gt 0) { $z | & $pyExe @a } else { & $pyExe @a }
        exit $LASTEXITCODE
    }
}
$r.v = 0
u $a $true
if ($r.v) {
    exit $LASTEXITCODE
}
$k
exit 2
