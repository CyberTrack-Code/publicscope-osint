[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$Rebuild
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = $PSScriptRoot
$workstationUrl = 'http://127.0.0.1:4319/'
$workstationPage = 'Public records search'
$engineProcess = $null
$uiProcess = $null
$priorToken = [Environment]::GetEnvironmentVariable('PUBLICSCOPE_WORKER_TOKEN', 'Process')
$priorTelemetry = [Environment]::GetEnvironmentVariable('NEXT_TELEMETRY_DISABLED', 'Process')
$priorRuntime = [Environment]::GetEnvironmentVariable('PUBLICSCOPE_RUNTIME', 'Process')
$priorTavilyKey = [Environment]::GetEnvironmentVariable('TAVILY_API_KEY', 'Process')
$modelSettings = @('OPENAI_API_KEY', 'PUBLICSCOPE_OPENAI_MODEL', 'OPENROUTER_API_KEY')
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

Push-Location -LiteralPath $root
try {
    foreach ($setting in $modelSettings) {
        [Environment]::SetEnvironmentVariable($setting, $null, 'Process')
    }
    # The worker reads Tavily from Windows Credential Manager.
    [Environment]::SetEnvironmentVariable('TAVILY_API_KEY', $null, 'Process')
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_WORKER_TOKEN', $null, 'Process')
    if (!(Test-PortFree 4319)) {
        if (!$Rebuild -and (Test-PublicScope $workstationUrl @{} $workstationPage)) {
            if (!$NoBrowser) { Open-PublicScopeBrowser $workstationUrl }
            Write-Host "PublicScope is already running at $workstationUrl"
            return
        }
        throw 'Loopback port 4319 is already in use. Close its process and try again.'
    }
    if (!(Test-PortFree 4320)) { throw 'Loopback port 4320 is already in use. Close its process and try again.' }
    if (!$NoBrowser) { Open-PublicScopeBrowser $workstationUrl }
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
    if ($Rebuild -or $nodeChanged -or !(Test-Path -LiteralPath (Join-Path $root '.next\BUILD_ID'))) {
        Invoke-Required $npm @('run', 'build')
    }

    $secret = New-Object byte[] 32
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($secret) } finally { $generator.Dispose() }
    $env:PUBLICSCOPE_WORKER_TOKEN = [Convert]::ToBase64String($secret)
    $env:PUBLICSCOPE_RUNTIME = $runtimeDir
    try {
        foreach ($setting in $modelSettings) {
            [Environment]::SetEnvironmentVariable($setting, $priorModelSettings[$setting], 'Process')
        }
        if ([string]::IsNullOrWhiteSpace($env:OPENAI_API_KEY)) {
            $env:OPENAI_API_KEY = [System.Environment]::GetEnvironmentVariable('OPENAI_API_KEY', 'User')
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
    Wait-PublicScope $uiProcess $workstationUrl @{} $workstationPage
    Write-Host 'PublicScope is ready at http://127.0.0.1:4319/ . Press Ctrl+C to stop.'
    while (!$engineProcess.HasExited -and !$uiProcess.HasExited) { Start-Sleep -Milliseconds 600 }
    throw 'A PublicScope process ended. See .runtime/*.log.'
} finally {
    foreach ($child in @($uiProcess, $engineProcess)) {
        if ($null -ne $child -and !$child.HasExited) { Stop-Process -InputObject $child -ErrorAction SilentlyContinue }
    }
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_WORKER_TOKEN', $priorToken, 'Process')
    [Environment]::SetEnvironmentVariable('PUBLICSCOPE_RUNTIME', $priorRuntime, 'Process')
    [Environment]::SetEnvironmentVariable('NEXT_TELEMETRY_DISABLED', $priorTelemetry, 'Process')
    [Environment]::SetEnvironmentVariable('TAVILY_API_KEY', $priorTavilyKey, 'Process')
    foreach ($setting in $modelSettings) {
        [Environment]::SetEnvironmentVariable($setting, $priorModelSettings[$setting], 'Process')
    }
    Pop-Location
}
