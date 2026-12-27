<#
.SYNOPSIS
    Safely compact the Docker Desktop data VHDX (dry-run by default).

.DESCRIPTION
    Stages:
      1  precheck (admin / authorization / policy / window / capacity / overwrite)
      2  stop Docker Desktop (graceful) and WSL
      3  wait for detach, exclusive-open test, re-measure size
      4  offline robocopy to E:\DockerVHDX-Backup\<stamp>_<authId>\
      5  size + SHA256 verification, write backup_verified.json
      6  Optimize-VHD -Mode Full
      7  start Docker Desktop, restart only previously running containers
      8  integrity verification (counts / health / NAS / git)

    Nothing destructive happens without -Apply plus a complete authorization
    set (ids, window end, owners quiesced) plus a manually typed confirmation.

.PARAMETER SelfTest
    Run built-in non-destructive self tests and exit.

.PARAMETER Apply
    Execute the real maintenance.

.PARAMETER Rollback
    Restore the VHDX from a verified offline copy.

.PARAMETER PlanPath
    Maintenance record / baseline JSON (default: reports\project-cleaner\07\baseline_maintenance.json).

.PARAMETER Simulate
    Dry-run only: inject a failure at one stage to exercise error branches.

.EXAMPLE
    .\compact-docker-vhdx.ps1 -SelfTest

.EXAMPLE
    .\compact-docker-vhdx.ps1

.EXAMPLE
    .\compact-docker-vhdx.ps1 -Apply -AuthorizationId AUTH-001 -PolicyApprovalId POL-001 `
        -WindowEnd (Get-Date).AddHours(2) -AllOwnersQuiesced

.NOTES
    Exit codes: 0 ok | 2 dry-run ok | 10 not admin | 11 authorization incomplete
                12 wsl blocked | 13 vhdx missing | 14 disk space short
                15 backup exists | 20 docker stop failed | 21 wsl stop failed
                22 vhdx still locked | 30 copy failed | 31 size mismatch
                32 sha256 mismatch | 40 optimize failed | 50 restore failed
                60 verification failed | 70 self-test failed
#>
[CmdletBinding()]
param(
    [switch]$Apply,
    [switch]$Rollback,
    [switch]$SelfTest,

    [string]$AuthorizationId = '',
    [string]$PolicyApprovalId = '',
    [datetime]$WindowEnd = [datetime]::MinValue,
    [switch]$AllOwnersQuiesced,

    [string]$VhdxPath = 'D:\AI-Platform\docker-data\DockerDesktopWSL\disk\docker_data.vhdx',
    [string]$BackupRoot = 'E:\DockerVHDX-Backup',
    [string]$PlanPath = '',
    [int]$MinFreeGbOnE = 105,
    [int]$StopTimeoutSeconds = 180,
    [string]$ProdHealthUrl = 'http://127.0.0.1:18080/api/health',
    [string]$ProdHomeUrl = 'http://127.0.0.1:18080/',
    [string]$NasUrl = 'http://192.168.50.59:14003/',

    [ValidateSet('none', 'docker_stop', 'wsl', 'vhdx_lock', 'disk_space', 'copy', 'hash', 'optimize', 'restore')]
    [string]$Simulate = 'none'
)

$ErrorActionPreference = 'Stop'
$script:Stage = 'init'
$script:ConfirmPhrase = 'APPROVE ALL LOCAL DOCKER AND WSL OUTAGE'
$script:SimulateMap = @{ docker_stop = 20; wsl = 21; vhdx_lock = 22; disk_space = 14
                         copy = 30; hash = 32; optimize = 40; restore = 50 }

function Write-Step([string]$Text) {
    Write-Host ("[{0}] {1}" -f (Get-Date).ToString('HH:mm:ss'), $Text) -ForegroundColor Cyan
}
function Write-Ok([string]$Text) { Write-Host "      OK   $Text" -ForegroundColor Green }
function Write-Note([string]$Text) { Write-Host "      --   $Text" -ForegroundColor Gray }
function Write-Warn2([string]$Text) { Write-Host "      WARN $Text" -ForegroundColor Yellow }

function Stop-With([int]$Code, [string]$Message, [string]$Hint = '') {
    Write-Host "      FAIL $Message" -ForegroundColor Red
    if ($Hint) { Write-Host "      HINT $Hint" -ForegroundColor Yellow }
    Write-Host "STAGE=$script:Stage EXIT=$Code"
    exit $Code
}

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Invoke-Native {
    param(
        [Parameter(Mandatory)][string]$Exe,
        [string[]]$Arguments = @(),
        [int]$TimeoutSec = 300,
        [switch]$AllowFailure
    )
    $stdout = & $Exe @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($null -eq $code) { $code = 0 }
    if (-not $AllowFailure -and $code -ne 0) {
        $tail = ($stdout | Select-Object -Last 5) -join ' | '
        Stop-With 90 "command failed: $Exe rc=$code :: $tail"
    }
    return [pscustomobject]@{ Code = $code; Output = $stdout }
}

function Test-VhdxExclusive([string]$Path) {
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        $fs.Close(); $fs.Dispose()
        return $true
    } catch { return $false }
}

function Get-HttpStatus([string]$Url) {
    try { return [int](Invoke-WebRequest -Uri $Url -TimeoutSec 10 -UseBasicParsing).StatusCode }
    catch {
        if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
        return $null
    }
}

function Get-UrlBody([string]$Url) {
    try { return (Invoke-WebRequest -Uri $Url -TimeoutSec 10 -UseBasicParsing).Content } catch { return '' }
}

function New-BackupDirName([string]$AuthId, [datetime]$Now) {
    $safe = ($AuthId -replace '[^A-Za-z0-9_.-]', '_')
    if (-not $safe) { $safe = 'NOAUTH' }
    return ('{0}_{1}' -f $Now.ToString('yyyyMMdd'), $safe)
}

function Get-RequiredFreeBytes([int64]$VhdxBytes) { return [int64]($VhdxBytes * 2 + 5GB) }

# ------------------------------------------------------------------ self test
function Invoke-SelfTest {
    Write-Step 'self-test :: internal assertions (no docker call, no file write)'
    $script:SelfTestFail = $false

    function Assert([string]$Name, [scriptblock]$Body) {
        try {
            if ((& $Body) -eq $true) { Write-Ok $Name }
            else { Write-Host "      FAIL $Name" -ForegroundColor Red; $script:SelfTestFail = $true }
        } catch {
            Write-Host ("      FAIL {0} :: {1}" -f $Name, $_.Exception.Message) -ForegroundColor Red
            $script:SelfTestFail = $true
        }
    }

    Assert 'admin check returns boolean' { (Test-IsAdmin) -is [bool] }
    Assert 'simulate map covers 8 stages' { $script:SimulateMap.Count -eq 8 }
    Assert 'simulate codes match contract' {
        $script:SimulateMap['docker_stop'] -eq 20 -and $script:SimulateMap['wsl'] -eq 21 -and
        $script:SimulateMap['vhdx_lock'] -eq 22 -and $script:SimulateMap['disk_space'] -eq 14 -and
        $script:SimulateMap['copy'] -eq 30 -and $script:SimulateMap['hash'] -eq 32 -and
        $script:SimulateMap['optimize'] -eq 40 -and $script:SimulateMap['restore'] -eq 50
    }
    Assert 'confirm phrase is exact' { $script:ConfirmPhrase -eq 'APPROVE ALL LOCAL DOCKER AND WSL OUTAGE' }
    Assert 'capacity math doubles the image' { (Get-RequiredFreeBytes 1000) -eq (2000 + 5GB) }
    Assert 'backup dir naming pattern' {
        $n = New-BackupDirName 'AUTH 001/x' ([datetime]'2026-12-02T21:00:00')
        $n -eq '20261202_AUTH_001_x'
    }
    Assert 'manifest json round-trip' {
        $o = [pscustomobject]@{ SHA256 = ('a' * 64); Size = 123; VerifiedAt = '2026-12-02T21:00:00Z' }
        $back = ($o | ConvertTo-Json -Compress | ConvertFrom-Json)
        $back.SHA256 -eq $o.SHA256 -and $back.Size -eq $o.Size
    }
    Assert 'no forbidden command text in script' {
        $text = Get-Content -LiteralPath $PSCommandPath -Raw
        $bad = @(
            (('docker', 'system', 'prune') -join ' '),
            (('docker', 'volume', 'prune') -join ' '),
            (('docker', 'image', 'prune') -join ' '),
            (('git', 'clean') -join ' ')
        )
        @($bad | Where-Object { $text -match [regex]::Escape($_) }).Count -eq 0
    }
    Assert 'exit code contract has no duplicates' {
        $codes = @(0, 2, 10, 11, 12, 13, 14, 15, 20, 21, 22, 30, 31, 32, 40, 50, 60, 70)
        ($codes | Select-Object -Unique).Count -eq $codes.Count
    }
    Assert 'exclusive-open probe rejects missing file' { (Test-VhdxExclusive 'Z:\definitely\missing.vhdx') -eq $false }

    if ($script:SelfTestFail) { Write-Host 'SELF_TEST=FAIL' -ForegroundColor Red; exit 70 }
    Write-Host 'SELF_TEST=PASS' -ForegroundColor Green
    exit 0
}

if ($SelfTest) { Invoke-SelfTest }

# -------------------------------------------------------------------- context
$script:Stage = 'context'
Write-Step 'compact-docker-vhdx :: context'
$mode = if ($Rollback) { 'ROLLBACK' } elseif ($Apply) { 'APPLY' } else { 'DRY-RUN' }
Write-Note ("mode      = $mode")
Write-Note ("vhdx      = $VhdxPath")
Write-Note ("backup    = $BackupRoot")
Write-Note ("simulate  = $Simulate")

if ($Simulate -ne 'none' -and ($Apply -or $Rollback)) {
    Stop-With 2 'Simulate is only allowed in dry-run mode' 'drop -Apply / -Rollback when testing failure branches'
}
if (-not (Test-Path -LiteralPath $VhdxPath)) {
    Stop-With 13 "vhdx not found: $VhdxPath" 'check Docker Desktop disk image location (Settings > Resources)'
}
$vhdxItem = Get-Item -LiteralPath $VhdxPath
$sizeBefore = [int64]$vhdxItem.Length
Write-Ok ("vhdx present: {0:N0} bytes ({1:N2} GiB) mtime {2}" -f $sizeBefore, ($sizeBefore / 1GB), $vhdxItem.LastWriteTime)

if (-not $PlanPath) {
    $guess = Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) 'reports\project-cleaner\07\baseline_maintenance.json'
    if (Test-Path -LiteralPath $guess) { $PlanPath = $guess }
}
$plan = $null
if ($PlanPath -and (Test-Path -LiteralPath $PlanPath)) {
    try {
        $plan = Get-Content -LiteralPath $PlanPath -Raw | ConvertFrom-Json
        Write-Ok ("plan loaded: {0} containers / {1} volumes" -f $plan.docker.containers_total, @($plan.docker.volumes).Count)
    } catch { Write-Warn2 'plan unreadable, container restore list unavailable' }
} else { Write-Warn2 "plan not found (use -PlanPath): $PlanPath" }

$runningBefore = @()
if ($plan -and $plan.docker.containers) {
    $runningBefore = @($plan.docker.containers | Where-Object { $_.state -eq 'running' } | ForEach-Object { $_.name })
}
Write-Note ("running before (from plan) = " + $runningBefore.Count)

# ------------------------------------------------------------------ precheck
$script:Stage = 'precheck'
Write-Step 'precheck :: admin / authorization / capacity / overwrite'

$isAdmin = Test-IsAdmin
if ($isAdmin) { Write-Ok 'administrator = yes' } else { Write-Warn2 'administrator = NO (Apply requires elevation)' }

$authMissing = @()
if (-not $AuthorizationId) { $authMissing += 'AuthorizationId' }
if (-not $PolicyApprovalId) { $authMissing += 'PolicyApprovalId' }
if ($WindowEnd -eq [datetime]::MinValue) { $authMissing += 'WindowEnd' }
if (-not $AllOwnersQuiesced) { $authMissing += 'AllOwnersQuiesced' }
if ($authMissing.Count -eq 0) {
    Write-Ok ("authorization set complete (window ends {0:yyyy-MM-dd HH:mm})" -f $WindowEnd)
} else {
    Write-Warn2 ("authorization incomplete: missing " + ($authMissing -join ', '))
}

$eDrive = Split-Path -Qualifier $BackupRoot
$requiredFree = Get-RequiredFreeBytes $sizeBefore
if (Test-Path -LiteralPath "$eDrive\") {
    $eFree = [int64](Get-PSDrive -Name $eDrive.TrimEnd(':')).Free
    Write-Note ("backup drive {0} free {1:N2} GB, need {2:N2} GB" -f $eDrive, ($eFree / 1GB), ($requiredFree / 1GB))
    if ($eFree -lt $requiredFree) { Stop-With 14 "not enough free space on $eDrive" 'free space or point -BackupRoot to another volume' }
    if (($eFree / 1GB) -lt $MinFreeGbOnE) { Stop-With 14 "free space below -MinFreeGbOnE ($MinFreeGbOnE GB)" 'lower it only with a written decision' }
    Write-Ok 'backup capacity sufficient'
} else { Write-Warn2 "backup drive $eDrive not found" }

$backupDir = Join-Path $BackupRoot (New-BackupDirName $AuthorizationId (Get-Date))
$backupFile = Join-Path $backupDir 'docker_data.vhdx'
Write-Note ("backup target = $backupFile")
if ((Test-Path -LiteralPath $backupFile) -or (Test-Path -LiteralPath (Join-Path $backupDir 'backup_verified.json'))) {
    Stop-With 15 "backup already exists for this authorization/date, refusing to overwrite: $backupDir" 'historical backups are immutable; use a new -AuthorizationId or clean the folder deliberately'
}
Write-Ok 'no existing backup at target (safe to create)'

$dockerState = (& docker desktop status 2>&1 | Out-String) -replace '\s+', ' '
Write-Note ("docker desktop status: " + $dockerState.Trim())
Write-Note ("containers running now = " + (@(& docker ps --format '{{.Names}}' 2>$null)).Count)

# ------------------------------------------------------------------ dry run
if (-not $Apply -and -not $Rollback) {
    $script:Stage = 'dry-run'
    if ($Simulate -ne 'none') {
        $code = $script:SimulateMap[$Simulate]
        Write-Warn2 ("simulated failure at stage '{0}' -> exit {1} (nothing was touched)" -f $Simulate, $code)
        Write-Host "STAGE=$Simulate EXIT=$code"
        exit $code
    }
    Write-Step 'dry-run plan (nothing will be stopped / copied / compacted)'
    @(
        '1. docker desktop stop (graceful, exit code checked)',
        '2. wsl --shutdown (fail closed if the security policy denies it)',
        '3. wait for vmmem to disappear, exclusive-open test on the vhdx',
        '4. re-read vhdx size after stop',
        "5. robocopy /J to $backupFile (rc < 8, size must match)",
        '6. SHA256 source vs backup, write backup_verified.json / before.json / authorization.json',
        '7. Optimize-VHD -Mode Full (failure aborts, no fallback method)',
        '8. docker desktop start, wait for engine',
        '9. restart only the containers that were running before',
        '10. verify containers / volumes / images / health / NAS / git'
    ) | ForEach-Object { Write-Host "      $_" }
    Write-Step 'dry-run finished'
    exit 2
}

# --------------------------------------------------------------------- apply
if (-not $isAdmin) { Stop-With 10 'Apply requires an elevated PowerShell session' 'rerun as Administrator' }
if ($authMissing.Count -gt 0) {
    Stop-With 11 ('authorization incomplete: ' + ($authMissing -join ', ')) 'provide ids, window end and -AllOwnersQuiesced'
}
if ($WindowEnd -le (Get-Date)) {
    Stop-With 11 ("maintenance window already expired at {0:yyyy-MM-dd HH:mm}" -f $WindowEnd) 'extend the window before starting'
}
$typed = Read-Host ("type exactly: $script:ConfirmPhrase")
if ($typed -ne $script:ConfirmPhrase) { Stop-With 11 'confirmation phrase mismatch' 'nothing was changed' }

$metadata = [ordered]@{
    AuthorizationId = $AuthorizationId
    PolicyApprovalId = $PolicyApprovalId
    WindowEnd = $WindowEnd.ToString('o')
    AllOwnersQuiesced = [bool]$AllOwnersQuiesced
    Host = $env:COMPUTERNAME
    Operator = $env:USERNAME
    StartedAt = (Get-Date).ToString('o')
    VhdxPath = $VhdxPath
    SizeBefore = $sizeBefore
}

$rollbackImage = $null
try {
    if ($Rollback) {
        $script:Stage = 'rollback'
        Write-Step 'rollback :: stop docker before replacing the vhdx'
        $manifestPath = Join-Path $backupDir 'backup_verified.json'
        if (-not (Test-Path -LiteralPath $manifestPath)) {
            Stop-With 30 "backup manifest missing: $manifestPath" 'pass the matching -AuthorizationId so the backup dir resolves'
        }
        $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
        if (-not (Test-Path -LiteralPath $backupFile)) { Stop-With 30 "backup image missing: $backupFile" }
        if ((Get-FileHash -LiteralPath $backupFile -Algorithm SHA256).Hash -ne $manifest.SHA256) {
            Stop-With 32 'backup hash does not match its manifest' 'do not restore from an unverified copy'
        }
        Write-Ok 'backup verified against manifest'

        Invoke-Native -Exe 'docker' -Arguments @('desktop', 'stop') -TimeoutSec $StopTimeoutSeconds | Out-Null
        Start-Sleep -Seconds 20
        Invoke-Native -Exe 'wsl.exe' -Arguments @('--shutdown') -AllowFailure | Out-Null
        Start-Sleep -Seconds 15
        if (-not (Test-VhdxExclusive $VhdxPath)) { Stop-With 22 'vhdx still locked, refusing to overwrite' 'stop Docker/WSL manually then rerun' }

        $rollbackImage = "$VhdxPath.failed-$(Get-Date -Format yyyyMMdd-HHmmss)"
        Rename-Item -LiteralPath $VhdxPath -NewName (Split-Path -Leaf $rollbackImage)
        Write-Ok "suspect image preserved: $rollbackImage"

        Copy-Item -LiteralPath $backupFile -Destination $VhdxPath -Force
        if ((Get-FileHash -LiteralPath $VhdxPath -Algorithm SHA256).Hash -ne $manifest.SHA256) {
            Stop-With 32 'restored image hash mismatch' "keep $rollbackImage for forensics"
        }
        Write-Ok 'restored image verified'

        Invoke-Native -Exe 'docker' -Arguments @('desktop', 'start') -TimeoutSec 300 | Out-Null
        for ($i = 0; $i -lt 60; $i++) { docker info *> $null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep -Seconds 5 }
        Write-Ok 'rollback finished, verify services manually'
        exit 0
    }

    $script:Stage = 'stop-docker'
    Write-Step 'stop :: docker desktop'
    Invoke-Native -Exe 'docker' -Arguments @('desktop', 'stop') -TimeoutSec $StopTimeoutSeconds | Out-Null
    Start-Sleep -Seconds 20
    Write-Ok 'docker desktop stop requested'

    $script:Stage = 'stop-wsl'
    Write-Step 'stop :: wsl'
    $wsl = Invoke-Native -Exe 'wsl.exe' -Arguments @('--shutdown') -AllowFailure
    if ($wsl.Code -ne 0) { Stop-With 21 "wsl --shutdown failed rc=$($wsl.Code)" 'approve wsl.exe in Security Center or stop WSL manually' }
    Start-Sleep -Seconds 15

    $script:Stage = 'detach'
    for ($i = 0; $i -lt 24; $i++) {
        if (-not (Get-Process 'vmmem*' -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Seconds 5
    }
    if (Get-Process 'vmmem*' -ErrorAction SilentlyContinue) {
        Stop-With 22 'vmmem still running after wsl --shutdown' 'check other WSL distros; do not force-kill unknown processes'
    }
    if (-not (Test-VhdxExclusive $VhdxPath)) {
        Stop-With 22 'vhdx still locked after stop' 'close Docker Desktop UI, wait, retry; never force-delete'
    }
    Write-Ok 'vhdx detached and exclusively openable'

    $sizeStopped = [int64](Get-Item -LiteralPath $VhdxPath).Length
    Write-Note ("size after stop = {0:N0} bytes (pre-stop {1:N0})" -f $sizeStopped, $sizeBefore)
    if ($sizeStopped -ne $sizeBefore) { Write-Warn2 'size changed while stopping; using post-stop size as reference' }

    $script:Stage = 'copy'
    Write-Step "copy :: offline image to $backupDir"
    if (-not (Test-Path -LiteralPath $backupDir)) { New-Item -ItemType Directory -Force -Path $backupDir | Out-Null }
    $copy = Invoke-Native -Exe 'robocopy' -Arguments @(
        (Split-Path -Parent $VhdxPath), $backupDir, (Split-Path -Leaf $VhdxPath), '/J', '/NP', '/R:2', '/W:5'
    ) -AllowFailure
    if ($copy.Code -ge 8) { Stop-With 30 "robocopy failed rc=$($copy.Code)" 'check free space and locks' }

    $sizeBackup = [int64](Get-Item -LiteralPath $backupFile).Length
    if ($sizeBackup -ne $sizeStopped) { Stop-With 31 "copy size mismatch: $sizeStopped vs $sizeBackup" }
    Write-Ok ("copy size verified: {0:N0} bytes" -f $sizeBackup)

    $script:Stage = 'hash'
    Write-Step 'verify :: SHA256 of source and backup (several minutes)'
    $hSrc = (Get-FileHash -LiteralPath $VhdxPath -Algorithm SHA256).Hash
    $hDst = (Get-FileHash -LiteralPath $backupFile -Algorithm SHA256).Hash
    Write-Note "source = $hSrc"
    Write-Note "backup = $hDst"
    if ($hSrc -ne $hDst) { Stop-With 32 'SHA256 mismatch, refusing to compact' 'keep both files, investigate before retry' }
    Write-Ok 'SHA256 identical'

    $before = [ordered]@{
        CapturedAt = (Get-Date).ToString('o')
        SizeBytes = $sizeStopped
        Containers = @(& docker ps -a --format '{{.Names}}|{{.Status}}')
        Volumes = @(& docker volume ls -q)
        Images = @(& docker images --format '{{.ID}}')
        SystemDf = @(& docker system df)
        DFree = (Get-PSDrive D).Free
    }
    $before | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $backupDir 'before.json') -Encoding UTF8
    $metadata | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $backupDir 'authorization.json') -Encoding UTF8
    [ordered]@{ SHA256 = $hDst; SizeBytes = $sizeBackup; SourcePath = $VhdxPath; VerifiedAt = (Get-Date).ToString('o') } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $backupDir 'backup_verified.json') -Encoding UTF8
    Write-Ok 'manifests written (before / authorization / backup_verified)'

    $script:Stage = 'optimize'
    Write-Step 'compact :: Optimize-VHD -Mode Full'
    if (-not (Get-Command Optimize-VHD -ErrorAction SilentlyContinue)) {
        Stop-With 40 'Optimize-VHD unavailable' 'enable the Hyper-V PowerShell module'
    }
    $t0 = Get-Date
    Invoke-Native -Exe 'Optimize-VHD' -Arguments @('-Path', $VhdxPath, '-Mode', 'Full') -TimeoutSec 3600 | Out-Null
    $sizeAfter = [int64](Get-Item -LiteralPath $VhdxPath).Length
    $reclaimed = $sizeStopped - $sizeAfter
    if ($reclaimed -lt 0) { Stop-With 40 "vhdx grew during compaction ($sizeStopped -> $sizeAfter)" }
    Write-Ok ("compacted in {0:N0}s: {1:N0} -> {2:N0} bytes (reclaimed {3:N2} GB)" -f ((Get-Date) - $t0).TotalSeconds, $sizeStopped, $sizeAfter, ($reclaimed / 1GB))

    $script:Stage = 'restore'
    Write-Step 'restore :: docker desktop'
    Invoke-Native -Exe 'docker' -Arguments @('desktop', 'start') -TimeoutSec 300 | Out-Null
    $engine = $false
    for ($i = 0; $i -lt 60; $i++) {
        docker info *> $null
        if ($LASTEXITCODE -eq 0) { $engine = $true; break }
        Start-Sleep -Seconds 5
    }
    if (-not $engine) { Stop-With 50 'docker engine did not become ready' "roll back: -Rollback -AuthorizationId $AuthorizationId" }
    Write-Ok 'engine ready'

    foreach ($name in $runningBefore) {
        $state = (& docker inspect --format '{{.State.Status}}' $name 2>$null)
        if ($LASTEXITCODE -ne 0) { Write-Warn2 "container missing: $name"; continue }
        if ($state -ne 'running') { & docker start $name *> $null; Write-Note "started $name (was $state)" }
    }
    Write-Ok ("running containers now = " + (@(& docker ps --format '{{.Names}}')).Count)

    $script:Stage = 'verify'
    Write-Step 'verify :: counts / health / git'
    $exit = 0
    $containersNow = @(& docker ps -a --format '{{.Names}}')
    $volumesNow = @(& docker volume ls -q)
    Write-Note ("containers total={0} running={1} volumes={2}" -f $containersNow.Count, (@(& docker ps -q)).Count, $volumesNow.Count)
    if ($plan) {
        $expectContainers = [int]$plan.docker.containers_total
        if ($containersNow.Count -lt $expectContainers) { Write-Warn2 "container count dropped: $($containersNow.Count) < $expectContainers"; $exit = 60 }
        foreach ($v in @($plan.docker.volumes)) {
            if ($volumesNow -notcontains $v) { Write-Warn2 "volume missing: $v"; $exit = 60 }
        }
    }
    $prodCode = Get-HttpStatus $ProdHomeUrl
    $healthCode = Get-HttpStatus $ProdHealthUrl
    $healthBody = Get-UrlBody $ProdHealthUrl
    Write-Note ("prod home=$prodCode health=$healthCode data_ok=$($healthBody -match 'database.:.ok')")
    if ($prodCode -ne 200 -or $healthCode -ne 200 -or $healthBody -notmatch '"database":"ok"') { $exit = 60 }
    $nasCode = Get-HttpStatus $NasUrl
    Write-Note "nas=$nasCode"
    if ($nasCode -ne 200) { $exit = 60 }

    $repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
    if (Test-Path -LiteralPath (Join-Path $repo '.git')) {
        $head = (& git -C $repo rev-parse HEAD 2>$null)
        Write-Note ("git head={0} tracked={1}" -f $head.Substring(0, 8), (@(& git -C $repo ls-files 2>$null)).Count)
    }

    Write-Step 'summary'
    "VHDX_SIZE_BEFORE=$sizeStopped"
    "VHDX_SIZE_AFTER=$sizeAfter"
    "ACTUAL_RECLAIMED_BYTES=$reclaimed"
    "BACKUP_DIR=$backupDir"
    "BACKUP_SHA256=$hDst"
    Write-Ok 'maintenance finished'
    exit $exit
} catch {
    Write-Host "      ERROR $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "STAGE=$script:Stage" -ForegroundColor Yellow
    if ($script:Stage -in @('optimize', 'restore')) {
        Write-Host 'HINT vhdx state is uncertain: do NOT start Docker blindly; verify the file, then roll back.' -ForegroundColor Yellow
    } elseif ($script:Stage -in @('stop-docker', 'stop-wsl', 'detach', 'copy', 'hash')) {
        Write-Host 'HINT nothing was compacted; safe to restart with: docker desktop start' -ForegroundColor Yellow
    }
    if ($rollbackImage) { Write-Host "HINT preserved image: $rollbackImage" -ForegroundColor Yellow }
    exit 99
}
