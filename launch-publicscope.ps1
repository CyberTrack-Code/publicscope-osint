[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$Rebuild
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = $PSScriptRoot
$workstationUrl = 'http://127.0.0.1:4319/'
$launcherHealth = $workstationUrl + 'api/launcher-health'
$engineProcess = $null
$uiProcess = $null
$priorToken = [Environment]::GetEnvironmentVariable('PUBLICSCOPE_WORKER_TOKEN', 'Process')
$priorTelemetry = [Environment]::GetEnvironmentVariable('NEXT_TELEMETRY_DISABLED', 'Process')
$priorRuntime = [Environment]::GetEnvironmentVariable('PUBLICSCOPE_RUNTIME', 'Process')
$priorBuild = [Environment]::GetEnvironmentVariable('PUBLICSCOPE_BUILD', 'Process')
$priorInstance = [Environment]::GetEnvironmentVariable('PUBLICSCOPE_INSTANCE', 'Process')
$modelSettings = @('OPENAI_API_KEY', 'PUBLICSCOPE_OPENAI_MODEL', 'OPENROUTER_API_KEY', 'TAVILY_API_KEY')
$priorModelSettings = @{}
foreach ($setting in $modelSettings) {
    $priorModelSettings[$setting] = [Environment]::GetEnvironmentVariable($setting, 'Process')
}

function Invoke-Required {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE." }
}

function Test-PortFree([int]$Port) {
    $probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try {
        $probe.Start()
        return $true
    } catch [Net.Sockets.SocketException] {
        return $false
    } finally {
        $probe.Stop()
    }
}

function Get-SourceFingerprint {
    $files = @(git.exe -C $root -c core.quotepath=false ls-files -c -o --exclude-standard -- app components engine public package.json package-lock.json requirements.txt tsconfig.json proxy.ts 'next.config.*' launch-publicscope.ps1 |
        Sort-Object -Unique)
    if ($LASTEXITCODE -ne 0 -or !$files.Count) { throw 'Cannot identify the current PublicScope source tree.' }
    $entries = @(foreach ($name in $files) {
        $file = Join-Path $root $name
        if (Test-Path -LiteralPath $file -PathType Leaf) { $name + ' ' + (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash }
    })
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes(($entries -join '|'))))).Replace('-', '').ToLowerInvariant() }
    finally { $hasher.Dispose() }
}

function Test-OwnedListener($Listener) {
    if ($Listener.LocalAddress -ne '127.0.0.1') { return $false }
    $process = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $Listener.OwningProcess)
    if ($null -eq $process -or !$process.CommandLine) { return $false }
    $tokenPattern = '"[^"]*"|\S+'
    $arguments = @([regex]::Matches($process.CommandLine, $tokenPattern) | ForEach-Object { $_.Value.Trim('"') })
    if ($Listener.LocalPort -eq 4319) {
        $cli = Join-Path $root 'node_modules\next\dist\bin\next'
        return $process.Name -eq 'node.exe' -and $arguments.Count -eq 7 -and $arguments[1] -eq $cli -and
            ($arguments[2..6] -join ' ') -eq 'start --hostname 127.0.0.1 --port 4319'
    }
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $workerCommand = '-m uvicorn engine.main:app --host 127.0.0.1 --port 4320 --no-proxy-headers --no-access-log'
    if ($process.Name -ne 'python.exe' -or $arguments.Count -ne 10 -or
            ($arguments[1..9] -join ' ') -ne $workerCommand) { return $false }
    if ($arguments[0] -eq $python) { return $true }
    $parent = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $process.ParentProcessId)
    if ($null -eq $parent -or !$parent.CommandLine) { return $false }
    $wrapper = @([regex]::Matches($parent.CommandLine, $tokenPattern) | ForEach-Object { $_.Value.Trim('"') })
    return $parent.Name -eq 'python.exe' -and $wrapper.Count -eq 10 -and $wrapper[0] -eq $python -and
        ($wrapper[1..9] -join ' ') -eq $workerCommand
}

function Stop-StalePublicScope {
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object LocalPort -In 4319,4320)
    foreach ($listener in $listeners) {
        if (!(Test-OwnedListener $listener)) {
            throw "Port $($listener.LocalPort) is in use by another process. PublicScope did not stop it."
        }
    }
    Write-Host 'Restarting the previous PublicScope build.'
    foreach ($listener in $listeners) {
        if (Test-OwnedListener $listener) { Stop-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue }
    }
    for ($attempt = 0; $attempt -lt 25; $attempt++) {
        if ((Test-PortFree 4319) -and (Test-PortFree 4320)) { return }
        Start-Sleep -Milliseconds 240
    }
    throw 'The previous PublicScope ports did not close.'
}

function Test-PublicScope {
    param([string]$Url, [hashtable]$RequestHeaders, [string]$Expected)
    try {
        $reply = Invoke-WebRequest -Uri $Url -Headers $RequestHeaders -UseBasicParsing -TimeoutSec 2 -MaximumRedirection 0
        return $reply.StatusCode -eq 200 -and $reply.Content -match $Expected
    } catch {
        return $false
    }
}

function Wait-PublicScope {
    param($Process, [string]$Url, [hashtable]$RequestHeaders = @{}, [string]$Expected = 'PublicScope')
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if ($Process.HasExited) { throw "$Url exited early. See .runtime/*.log." }
        if (Test-PublicScope $Url $RequestHeaders $Expected) { return }
        Start-Sleep -Milliseconds 400
    }
    throw "$Url did not become ready. See .runtime/*.log."
}

function Open-PublicScopeBrowser([string]$Url) {
    $chrome = Get-Command -Name chrome.exe, chrome -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -ne $chrome) {
        try { Start-Process -FilePath $chrome.Source -ArgumentList $Url; return } catch { }
    }
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LocalAppData)) {
        if (!$base) { continue }
        $candidate = Join-Path $base 'Google\Chrome\Application\chrome.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            try { Start-Process -FilePath $candidate -ArgumentList $Url; return } catch { }
        }
    }
    Start-Process $Url
}

$rootHasher = [Security.Cryptography.SHA256]::Create()
try { $rootMarker = ([BitConverter]::ToString($rootHasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($root.ToLowerInvariant())))).Replace('-', '') }
finally { $rootHasher.Dispose() }
$startupLock = New-Object Threading.Mutex($false, "Local\PublicScope-$rootMarker")
$ownsStartup = $false
Push-Location -LiteralPath $root
try {
    try { $ownsStartup = $startupLock.WaitOne(0) } catch [Threading.AbandonedMutexException] { $ownsStartup = $true }
    if (!$ownsStartup) { Write-Host 'PublicScope is already starting.'; return }
    foreach ($setting in $modelSettings) {
        [Environment]::SetEnvironmentVariable($setting, $null, 'Process')
    }
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_WORKER_TOKEN', $null, 'Process')
    $fingerprint = Get-SourceFingerprint
    if (!$Rebuild -and (Test-PublicScope $launcherHealth @{} ('"build":"' + $fingerprint + '"'))) {
        if (!$NoBrowser) { Open-PublicScopeBrowser $workstationUrl }
        Write-Host "PublicScope is already running at $workstationUrl"
        return
    }
    if (!(Test-PortFree 4319) -or !(Test-PortFree 4320)) { Stop-StalePublicScope }
    Write-Host 'Starting PublicScope at http://127.0.0.1:4319/ ...'
    $node = (Get-Command node.exe).Source
    $npm = (Get-Command npm.cmd).Source
    $runtimeDir = Join-Path $root '.runtime'
    New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $requirements = Join-Path $root 'requirements.txt'
    if (!(Test-Path -LiteralPath $python)) {
        Invoke-Required 'py.exe' @('-3.12', '-m', 'venv', '.venv')
    }
    $dependencyHash = (Get-FileHash -LiteralPath $requirements -Algorithm SHA256).Hash
    $pythonStamp = Join-Path $runtimeDir 'python-dependencies.sha256'
    if (!(Test-Path -LiteralPath $pythonStamp) -or (Get-Content -LiteralPath $pythonStamp -Raw).Trim() -ne $dependencyHash) {
        Invoke-Required $python @('-m', 'pip', 'install', '-r', 'requirements.txt')
        Set-Content -LiteralPath $pythonStamp -Value $dependencyHash
    }
    $env:NEXT_TELEMETRY_DISABLED = '1'
    $nextCli = Join-Path $root 'node_modules\next\dist\bin\next'
    $lockHash = (Get-FileHash -LiteralPath (Join-Path $root 'package-lock.json') -Algorithm SHA256).Hash
    $nodeStamp = Join-Path $runtimeDir 'node-dependencies.sha256'
    $nodeChanged = !(Test-Path -LiteralPath $nextCli) -or !(Test-Path -LiteralPath $nodeStamp) -or
        (Get-Content -LiteralPath $nodeStamp -Raw).Trim() -ne $lockHash
    if ($nodeChanged) {
        Invoke-Required $npm @('ci')
        Set-Content -LiteralPath $nodeStamp -Value $lockHash
    }
    $buildId = Join-Path $root '.next\BUILD_ID'
    $buildStamp = Join-Path $runtimeDir 'workstation-build.sha256'
    $expectedStamp = if (Test-Path -LiteralPath $buildId) { $fingerprint + ' ' + (Get-Content -LiteralPath $buildId -Raw).Trim() } else { '' }
    if ($Rebuild -or $nodeChanged -or !$expectedStamp -or !(Test-Path -LiteralPath $buildStamp) -or
        (Get-Content -LiteralPath $buildStamp -Raw).Trim() -ne $expectedStamp) {
        Invoke-Required $npm @('run', 'build')
        if ((Get-SourceFingerprint) -ne $fingerprint) { throw 'Source changed during the build. Start PublicScope again.' }
        Set-Content -LiteralPath $buildStamp -Value ($fingerprint + ' ' + (Get-Content -LiteralPath $buildId -Raw).Trim())
    }

    $secret = New-Object byte[] 32
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($secret) } finally { $generator.Dispose() }
    $env:PUBLICSCOPE_WORKER_TOKEN = [Convert]::ToBase64String($secret)
    $env:PUBLICSCOPE_RUNTIME = $runtimeDir
    $env:PUBLICSCOPE_BUILD = $fingerprint
    $env:PUBLICSCOPE_INSTANCE = [Guid]::NewGuid().ToString('N')
    try {
        foreach ($setting in $modelSettings) {
            [Environment]::SetEnvironmentVariable($setting, $priorModelSettings[$setting], 'Process')
        }
        if ([string]::IsNullOrWhiteSpace($env:OPENAI_API_KEY)) {
            $env:OPENAI_API_KEY = [System.Environment]::GetEnvironmentVariable('OPENAI_API_KEY', 'User')
        }
        if ([string]::IsNullOrWhiteSpace($env:TAVILY_API_KEY)) {
            $env:TAVILY_API_KEY = [System.Environment]::GetEnvironmentVariable('TAVILY_API_KEY', 'User')
        }
        if ([string]::IsNullOrWhiteSpace($env:PUBLICSCOPE_OPENAI_MODEL)) {
            $env:PUBLICSCOPE_OPENAI_MODEL = [System.Environment]::GetEnvironmentVariable('PUBLICSCOPE_OPENAI_MODEL', 'User')
            if ([string]::IsNullOrWhiteSpace($env:PUBLICSCOPE_OPENAI_MODEL)) {
                $env:PUBLICSCOPE_OPENAI_MODEL = 'gpt-6.1-terra'
            }
        }
        if ($env:PUBLICSCOPE_OPENROUTER_MODEL -notlike '*:free') {
            [Environment]::SetEnvironmentVariable('OPENROUTER_API_KEY', $null, 'Process')
        }
        $engineProcess = Start-Process -FilePath $python -ArgumentList @(
            '-m', 'uvicorn', 'engine.main:app', '--host', '127.0.0.1', '--port', '4320',
            '--no-proxy-headers', '--no-access-log'
        ) -WorkingDirectory $root -WindowStyle Hidden -PassThru `
          -RedirectStandardOutput (Join-Path $runtimeDir 'engine.stdout.log') `
          -RedirectStandardError (Join-Path $runtimeDir 'engine.stderr.log')
    } finally {
        foreach ($setting in $modelSettings) {
            [Environment]::SetEnvironmentVariable($setting, $null, 'Process')
        }
    }
    $uiProcess = Start-Process -FilePath $node -ArgumentList @(
        ('"{0}"' -f $nextCli), 'start', '--hostname', '127.0.0.1', '--port', '4319'
    ) -WorkingDirectory $root -WindowStyle Hidden -PassThru `
      -RedirectStandardOutput (Join-Path $runtimeDir 'workstation.stdout.log') `
      -RedirectStandardError (Join-Path $runtimeDir 'workstation.stderr.log')
    Wait-PublicScope $engineProcess 'http://127.0.0.1:4320/health' @{'X-PublicScope-Internal' = $env:PUBLICSCOPE_WORKER_TOKEN}
    Wait-PublicScope $uiProcess $launcherHealth @{} ('"instance":"' + $env:PUBLICSCOPE_INSTANCE + '"')
    $startupLock.ReleaseMutex()
    $ownsStartup = $false
    if (!$NoBrowser) { Open-PublicScopeBrowser $workstationUrl }
    Write-Host 'PublicScope is ready at http://127.0.0.1:4319/ . Press Ctrl+C to stop.'
    while (!$engineProcess.HasExited -and !$uiProcess.HasExited) { Start-Sleep -Milliseconds 600 }
    throw 'A PublicScope process ended. See .runtime/*.log.'
} finally {
    foreach ($child in @($uiProcess, $engineProcess)) {
        if ($null -ne $child -and !$child.HasExited) { Stop-Process -InputObject $child -ErrorAction SilentlyContinue }
    }
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_WORKER_TOKEN', $priorToken, 'Process')
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_RUNTIME', $priorRuntime, 'Process')
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_BUILD', $priorBuild, 'Process')
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_INSTANCE', $priorInstance, 'Process')
    [Environment]::SetEnvironmentVariable('NEXT_TELEMETRY_DISABLED', $priorTelemetry, 'Process')
    foreach ($setting in $modelSettings) {
        [Environment]::SetEnvironmentVariable($setting, $priorModelSettings[$setting], 'Process')
    }
    if ($ownsStartup) { $startupLock.ReleaseMutex() }
    $startupLock.Dispose()
    Pop-Location
}
