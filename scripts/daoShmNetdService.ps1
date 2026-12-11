<#
daoShmNetdService.ps1 - install daoShmNetd (network SHMs) as a scheduled task of this
user, started at each log-on, hidden, restarted if it crashes. The Windows version of
daoShmNetdService (systemd on Linux, launchd on macOS).

Usage (PowerShell):
    .\daoShmNetdService.ps1 [install] [-Yes] [-DryRun] [-- daoShmNetd options...]
    .\daoShmNetdService.ps1 uninstall [-Yes]
    .\daoShmNetdService.ps1 start | stop | status

    -Yes        answer yes to every question
    -DryRun     show what would be done, change nothing
    -- OPTIONS  the options of daoShmNetd, e.g. -- --domain myInstrument --rate 0
                (daoShmNetd.exe --help); without them, it asks for them

Run it as the user who runs the dao programs (no administrator needed, except to add
the firewall rule). See daoBase docs, "Network SHMs", "Starting the service".
#>
param(
    [switch]$Yes,
    [switch]$DryRun,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest = @()                   # [action] then, after --, the daoShmNetd options
)
$ErrorActionPreference = 'Stop'
$Action = 'install'
$Options = @($Rest | Where-Object { $_ -ne '--' })
if ($Options.Count -gt 0 -and $Options[0] -in @('install', 'uninstall', 'start', 'stop', 'status')) {
    $Action = $Options[0]
    $Options = @($Options | Select-Object -Skip 1)
}
if ($Options.Count -gt 0 -and $Options[0] -notlike '-*') {
    throw "unknown action '$($Options[0])': install, uninstall, start, stop or status"
}
$Task = 'daoShmNetd'
$Log = Join-Path $env:LOCALAPPDATA 'daoShmNetd.log'

function Step($text) { Write-Host "`n== $text" }
function Say($text) { Write-Host "   $text" }
function Ask($question, $default = 'y') {
    $hint = if ($default -eq 'y') { '[Y/n]' } else { '[y/N]' }
    if ($Yes) { Write-Host "$question $hint y (-Yes)"; return $true }
    if (-not [Environment]::UserInteractive -or [Console]::IsInputRedirected) {
        Write-Host "$question $hint"
        throw 'no console to answer on: run it in PowerShell, or with -Yes'
    }
    $reply = Read-Host "$question $hint"
    if (-not $reply) { $reply = $default }
    return $reply -match '^[yY]'
}
function Run($text, [scriptblock]$block) {
    Write-Host "   > $text"
    if (-not $DryRun) { & $block }
}
function ControlPort {
    $i = [Array]::IndexOf($Options, '--control-port')
    if ($i -ge 0 -and $i + 1 -lt $Options.Count) { return [int]$Options[$i + 1] }
    if ($env:DAO_NET_CONTROL) { return [int]$env:DAO_NET_CONTROL }
    return 7709
}
function ServiceRequest($line) {
    # one line to the local daoShmNetd (127.0.0.1 only); its answer, or $null
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect('127.0.0.1', (ControlPort))
        $s = $c.GetStream(); $s.ReadTimeout = 3000
        $w = New-Object System.IO.StreamWriter($s); $w.Write("$line`n"); $w.Flush()
        $r = (New-Object System.IO.StreamReader($s)).ReadLine()
        $c.Close(); return $r
    } catch { return $null }
}
function Commands {
    Write-Host @"

How to use it:
   .\daoShmNetdService.ps1 status             installed? running?
   .\daoShmNetdService.ps1 start              start it now
   .\daoShmNetdService.ps1 stop               stop it (until the next start or log-on)
   Disable-ScheduledTask $Task                 no more at log-on (Enable-ScheduledTask: again)
   Get-Content "$Log" -Wait                   its log
   daoShmNet.py status                        what it sees: machines, replicas, streams
   .\daoShmNetdService.ps1 install            again, for new options or after an upgrade
   .\daoShmNetdService.ps1 uninstall          remove it
"@
}

$existing = Get-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue

if ($Action -eq 'status') {
    if ($existing) { Write-Host "scheduled task ${Task}: $($existing.State)" } else { Write-Host "scheduled task ${Task}: not installed" }
    $r = ServiceRequest 'PING'
    if ($r -like 'OK*') { Write-Host "a daoShmNetd answers on 127.0.0.1:$(ControlPort): $($r.Substring(3))" }
    else { Write-Host "no daoShmNetd answers on 127.0.0.1:$(ControlPort)" }
    Commands; exit 0
}
if ($Action -eq 'start') {
    if (-not $existing) { throw "$Task is not installed: .\daoShmNetdService.ps1 install" }
    Start-ScheduledTask -TaskName $Task; Start-Sleep 1
    Write-Host "started: $(ServiceRequest 'PING')"; exit 0
}
if ($Action -eq 'stop') {
    # a clean stop: the service quits (the task ends, it is not restarted)
    $r = ServiceRequest 'QUIT'
    if ($r) { Write-Host "stopped" } else { Write-Host "no daoShmNetd answered on 127.0.0.1:$(ControlPort)" }
    exit 0
}
if ($Action -eq 'uninstall') {
    if (-not $existing) { Write-Host "$Task is not installed."; exit 0 }
    if (-not (Ask "Stop $Task and remove its scheduled task?")) { exit 0 }
    Run 'stop daoShmNetd (QUIT)' { [void](ServiceRequest 'QUIT') }
    Run "Unregister-ScheduledTask $Task" { Unregister-ScheduledTask -TaskName $Task -Confirm:$false }
    Write-Host "Removed. daoShmNet.py start runs it by hand."; exit 0
}

# ------------------------------------------------------------------ install
Step 'The program'
$exe = $null
if ($env:DAOROOT -and (Test-Path (Join-Path $env:DAOROOT 'bin\daoShmNetd.exe'))) {
    $exe = Join-Path $env:DAOROOT 'bin\daoShmNetd.exe'
} elseif (Get-Command daoShmNetd.exe -ErrorAction SilentlyContinue) {
    $exe = (Get-Command daoShmNetd.exe).Source
}
if (-not $exe) { throw 'daoShmNetd.exe not found (in $env:DAOROOT\bin, nor on the PATH): install daoBase first' }
$exe = (Resolve-Path $exe).Path
Say $exe
Say (& $exe --version 2>&1 | Out-String).Trim()

Step 'Its options'
if ($Options.Count -eq 0 -and -not $Yes) {
    Say 'daoShmNetd.exe --help lists them. Common ones:'
    Say '  --domain NAME     the machines of one instrument (default: dao)'
    Say '  --rate HZ         frames a second a replica here receives (default 25; 0: all)'
    Say '  --peer HOST       another machine, if the network does not pass multicast'
    $line = Read-Host '   Options (empty: the defaults)'
    if ($line) { $Options = @($line -split '\s+' | Where-Object { $_ }) }
}
# the SHM folder: a task starts in C:\Windows\System32, and Windows has no /tmp
if ($Options -notcontains '--dir') {
    $dir = if ($env:DAO_SHM_DIR) { $env:DAO_SHM_DIR } else { 'C:\tmp' }
    if (-not $Yes) {
        $reply = Read-Host "   The folder of the SHMs (where the programs make them) [$dir]"
        if ($reply) { $dir = $reply }
    }
    $Options = @('--dir', $dir) + $Options
}
$dirIndex = [Array]::IndexOf($Options, '--dir') + 1
if (-not (Test-Path $Options[$dirIndex])) {
    Run "mkdir $($Options[$dirIndex])" { New-Item -ItemType Directory -Force $Options[$dirIndex] | Out-Null }
}
& $exe @Options --version *> $null
if ($LASTEXITCODE -ne 0) { throw "daoShmNetd refuses these options: $($Options -join ' ')" }
Say ($Options -join ' ')

Step 'A daoShmNetd already running'
$r = ServiceRequest 'PING'
if ($r -like 'OK*') {
    Say "one answers on 127.0.0.1:$(ControlPort) ($($r.Substring(3)))"
    if (Ask '   Stop it, so that the task takes over?') { Run 'QUIT' { [void](ServiceRequest 'QUIT'); Start-Sleep 1 } }
    else { Say 'kept: the task will not start while it runs (its port is taken)' }
} else { Say 'none' }

Step 'The scheduled task'
# hidden: PowerShell runs daoShmNetd with no window, its output appended to the log;
# its exit code is the task's: a crash (non-zero) is restarted, a clean stop is not
$quoted = ($Options | ForEach-Object { "'" + ($_ -replace "'", "''") + "'" }) -join ' '
$command = "& '$($exe -replace "'", "''")' $quoted *>> '$($Log -replace "'", "''")'; exit `$LASTEXITCODE"
$taskAction = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -Command `"$command`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Say "at each log-on of $env:USERDOMAIN\$env:USERNAME, hidden: $exe $($Options -join ' ')"
Say "log: $Log"
$verb = if ($existing) { 'Replace' } else { 'Create' }
if (-not (Ask "$verb the scheduled task $Task?")) { exit 0 }
Run "Register-ScheduledTask $Task" {
    Register-ScheduledTask -TaskName $Task -Action $taskAction -Trigger $trigger -Settings $settings `
        -Principal $principal -Description 'dao network SHMs (daoShmNetd), written by daoShmNetdService.ps1' -Force | Out-Null
}

Step 'The firewall'
Say 'the other machines reach this one on TCP 7710 (data) and UDP 7711 (discovery)'
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if ($admin) {
    if (-not (Get-NetFirewallRule -DisplayName 'daoShmNetd' -ErrorAction SilentlyContinue) -and
        (Ask 'Allow daoShmNetd in the firewall (private and domain networks)?')) {
        Run 'New-NetFirewallRule daoShmNetd' {
            New-NetFirewallRule -DisplayName 'daoShmNetd' -Direction Inbound -Program $exe -Action Allow `
                -Profile Private, Domain | Out-Null
        }
    }
} else {
    Say 'not an administrator: Windows asks at its first start (answer Allow), or, as administrator:'
    Say "New-NetFirewallRule -DisplayName daoShmNetd -Direction Inbound -Program '$exe' -Action Allow -Profile Private,Domain"
}

Step 'Starting it'
if (Ask "Start $Task now (it starts at each log-on anyway)?") {
    Run "Start-ScheduledTask $Task" { Start-ScheduledTask -TaskName $Task }
    if (-not $DryRun) {
        Start-Sleep 2
        $r = ServiceRequest 'PING'
        if ($r -like 'OK*') { Say "daoShmNetd answers: $($r.Substring(3))" }
        else { Say "daoShmNetd does not answer yet: see $Log" }
    }
}
Commands
