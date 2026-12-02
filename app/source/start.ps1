param([switch]$Doctor)

# Keep this file compatible with Windows PowerShell 5.1 (.NET Framework).
$ErrorActionPreference = 'Stop'
$script:FGLabTranscript = $false

function Write-FGLabStage([string]$Message) {
    Write-Host ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message)
}

function Write-FGLabProgress([int]$Percent, [string]$Label) {
    Write-Host ''
    Write-FGLabStage ('=== ' + $Label + ' ===')
    Write-Host ''
    if (!$env:FGLAB_STARTUP_PROGRESS) { return }
    $temporary = $env:FGLAB_STARTUP_PROGRESS + '.' + $PID + '.tmp'
    try {
        $content = 'FGLAB_PROGRESS 1' + "`n" + $Percent + "`n" + $Label + "`n"
        [IO.File]::WriteAllText($temporary, $content, (New-Object System.Text.UTF8Encoding($false)))
        if ([IO.File]::Exists($env:FGLAB_STARTUP_PROGRESS)) {
            [IO.File]::Replace($temporary, $env:FGLAB_STARTUP_PROGRESS, [System.Management.Automation.Language.NullString]::Value)
        } else { [IO.File]::Move($temporary, $env:FGLAB_STARTUP_PROGRESS) }
    } catch { Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue }
}

function Write-FGLabTrace([string]$Task, [string]$Status, [int]$Percent, [string]$Label, [string]$Reason = '') {
    if (!$env:FGLAB_STARTUP_LOG -and !$env:FGLAB_STARTUP_TRACE) { return }
    $path = if ($env:FGLAB_STARTUP_TRACE) { $env:FGLAB_STARTUP_TRACE } else { $env:FGLAB_STARTUP_LOG + '.startup.jsonl' }
    try {
        $packet = @{schema=1; phase='A'; task=$Task; status=$Status; percent=$Percent; label=$Label; pid=$PID;
            wall_ms=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(); source='PowerShell'}
        if ($Reason) { $packet.reason = $Reason }
        if ($script:FGLabProbeClock) { $packet.duration_ms = $script:FGLabProbeClock.Elapsed.TotalMilliseconds }
        [IO.File]::AppendAllText($path, (($packet | ConvertTo-Json -Compress) + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    } catch { Write-FGLabStage ('Startup trace: ' + $_.Exception.Message) }
}

function Initialize-FGLabLog {
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $script:OutputEncoding = $utf8
    [Console]::OutputEncoding = $utf8
    if ($env:FGLAB_CAPTURED_STDIO -eq '1' -and $env:FGLAB_STARTUP_LOG -and (Test-Path -LiteralPath $env:FGLAB_STARTUP_LOG)) {
        return $env:FGLAB_STARTUP_LOG
    }
    $bases = @($env:LOCALAPPDATA, [IO.Path]::GetTempPath()) | Where-Object { $_ } | Select-Object -Unique
    foreach ($base in $bases) {
        try {
            $folder = Join-Path $base 'FGLab\logs'
            New-Item -ItemType Directory -Force -Path $folder | Out-Null
            $file = Join-Path $folder ('startup-{0}-{1}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $PID)
            Start-Transcript -Path $file -Append | Out-Null
            $script:FGLabTranscript = $true
            $env:FGLAB_STARTUP_LOG = $file
            return $file
        } catch { }
    }
    throw 'Cannot create the startup log in LocalAppData or TEMP.'
}

function Invoke-FGLabNative {
    param([string]$Executable, [string[]]$Arguments)
    # In Windows PowerShell 5.1 redirected native stderr becomes ErrorRecord.
    # A missing module in a candidate Python is a failed probe, not a fatal script error.
    $previous = $ErrorActionPreference
    $code = 1
    try {
        $ErrorActionPreference = 'Continue'
        $PSNativeCommandUseErrorActionPreference = $false
        $global:LASTEXITCODE = $null
        & $Executable @Arguments 2>&1 | ForEach-Object { Write-Host $_.ToString() }
        if ($null -ne $global:LASTEXITCODE) { $code = [int]$global:LASTEXITCODE }
    } catch { Write-FGLabStage ('Cannot execute {0}: {1}' -f $Executable, $_.Exception.Message) }
    finally { $ErrorActionPreference = $previous }
    return $code
}

function Get-FGLabPythonCandidates([string]$AppRoot, [string]$EngineRoot) {
    $selected = if ($env:FGLAB_ENGINE_HOME) { Join-Path $env:FGLAB_ENGINE_HOME 'selected-python.json' } else { Join-Path $EngineRoot 'engines\selected-python.json' }
    $candidates = @($env:FGLAB_QT_PYTHON, (Join-Path $EngineRoot 'engines\qt-client-0.8.0-73\python.exe'), (Join-Path $EngineRoot 'engines\qt-client-0.8.0-72\python.exe'), (Join-Path $EngineRoot 'engines\qt-client-0.8.0-71\python.exe'), (Join-Path $EngineRoot 'engines\qt-client-0.8.0-70\python.exe'), (Join-Path $EngineRoot 'engines\qt-client-0.8.0-68\python.exe'), $env:FGLAB_CLIENT_PYTHON, (Join-Path $EngineRoot 'engines\client-0.8\python.exe'), $env:FGLAB_PYTHON)
    if (Test-Path -LiteralPath $selected) {
        try { $candidates += (Get-Content -LiteralPath $selected -Raw -Encoding UTF8 | ConvertFrom-Json).python }
        catch { Write-FGLabStage 'Ignoring an unreadable selected-python.json.' }
    }
    $candidates += Join-Path $AppRoot '.runtime\python.exe'
    $found = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($found) { $candidates += $found.Source }
    foreach ($base in @((Join-Path $env:USERPROFILE 'miniforge3'), (Join-Path $env:USERPROFILE 'miniconda3'), (Join-Path $env:USERPROFILE 'anaconda3'), (Join-Path $EngineRoot 'miniforge'))) {
        $candidates += Join-Path $base 'python.exe'
        $envs = Join-Path $base 'envs'
        if (Test-Path -LiteralPath $envs) {
            Get-ChildItem -LiteralPath $envs -Directory -ErrorAction SilentlyContinue | ForEach-Object { $candidates += Join-Path $_.FullName 'python.exe' }
        }
    }
    return $candidates | Where-Object { $_ } | Select-Object -Unique
}

function Invoke-FGLabDownloadClient([string]$Client,[string]$Url,[string]$Partial) {
    if ($Client -eq 'curl') {
        $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
        if (!(Test-Path -LiteralPath $curl -PathType Leaf)) { throw 'Windows curl.exe is unavailable.' }
        $errorFile = $Partial + '.curl-error'
        try {
            & $curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --tlsv1.2 --connect-timeout 20 --max-time 600 --retry 1 --output $Partial --url $Url 2> $errorFile
            if ($LASTEXITCODE -ne 0) { throw ('curl exit {0}: {1}' -f $LASTEXITCODE, (Get-Content -LiteralPath $errorFile -Raw -ErrorAction SilentlyContinue)) }
        } finally { Remove-Item -LiteralPath $errorFile -Force -ErrorAction SilentlyContinue }
    } elseif ($Client -eq 'PowerShell') {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Partial -TimeoutSec 600 -MaximumRedirection 10 | Out-Null
    } elseif ($Client -eq 'BITS') {
        Import-Module BitsTransfer -ErrorAction Stop
        $job = $null
        try {
            $job = Start-BitsTransfer -Source $Url -Destination $Partial -Asynchronous -TransferType Download -ErrorAction Stop
            $deadline = [DateTime]::UtcNow.AddSeconds(600)
            while ([DateTime]::UtcNow -lt $deadline) {
                $job = Get-BitsTransfer -JobId $job.JobId -ErrorAction Stop
                if ($job.JobState -eq 'Transferred') { Complete-BitsTransfer -BitsJob $job -ErrorAction Stop; $job = $null; return }
                if ($job.JobState -in @('Error','Suspended','Cancelled')) { throw ('BITS: ' + $job.ErrorDescription) }
                Start-Sleep -Milliseconds 500
            }
            throw 'BITS download timeout.'
        } finally { if ($null -ne $job) { Remove-BitsTransfer -BitsJob $job -Confirm:$false -ErrorAction SilentlyContinue } }
    } else { throw 'Unknown download client.' }
}

function Get-FGLabDownload([string]$Url, [string]$Destination, $Config = $null) {
    if (!$Url.StartsWith('https://github.com/conda-forge/miniforge/releases/download/')) { throw 'Unexpected installer origin.' }
    $partial = $Destination + '.partial'
    $errors = @()
    foreach ($client in @('curl','PowerShell','BITS')) {
        try {
            Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
            Write-FGLabStage ('Downloading {0} via {1}' -f $Url, $client)
            Invoke-FGLabDownloadClient $client $Url $partial
            if (!(Test-Path -LiteralPath $partial -PathType Leaf) -or (Get-Item -LiteralPath $partial).Length -eq 0) { throw 'Download produced no installer.' }
            if ($null -ne $Config -and !(Test-FGLabMiniforgeFile $partial $Config)) { throw 'Miniforge SHA256 or size mismatch; installation was not started.' }
            Move-Item -LiteralPath $partial -Destination $Destination -Force
            return
        } catch {
            $errors += $client + ': ' + $_.Exception.Message
            Write-FGLabStage ('Download failed via {0}: {1}' -f $client, $_.Exception.Message)
        } finally { Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue }
    }
    throw ('Не удалось загрузить проверенный Miniforge. Открытие github.com не гарантирует доступ к серверу release-assets.githubusercontent.com после перенаправления; проверьте HTTPS, прокси и антивирус. Можно скачать установщик в браузере и положить рядом с FGLab.exe файл ' + (Split-Path $Destination -Leaf) + ' либо указать FGLAB_MINIFORGE_INSTALLER. Проверка SHA256 остаётся обязательной. ' + ($errors -join ' | '))
}

function Get-FGLabMiniforgeConfig {
    $path = Join-Path $PSScriptRoot 'miniforge-win64.json'
    $config = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($config.version -notmatch '^\d+(\.\d+)+-\d+$' -or $config.sha256 -notmatch '^[a-fA-F0-9]{64}$') { throw 'Invalid pinned Miniforge version or SHA256.' }
    $expectedName = 'Miniforge3-' + $config.version + '-Windows-x86_64.exe'
    $expectedUrl = 'https://github.com/conda-forge/miniforge/releases/download/' + $config.version + '/' + $expectedName
    if ($config.filename -cne $expectedName -or $config.url -cne $expectedUrl) { throw 'Miniforge must come from the pinned official release.' }
    if ([long]$config.size_bytes -le 0 -or [long]$config.size_bytes -gt 536870912) { throw 'Invalid pinned Miniforge size.' }
    return $config
}

function Test-FGLabMiniforgeFile([string]$File, $Config) {
    if (!(Test-Path -LiteralPath $File -PathType Leaf)) { return $false }
    if ((Get-Item -LiteralPath $File).Length -ne [long]$Config.size_bytes) { return $false }
    return (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ieq $Config.sha256
}

function Get-FGLabMiniforgeInstaller([string]$CacheDirectory) {
    $config = Get-FGLabMiniforgeConfig
    New-Item -ItemType Directory -Force -Path $CacheDirectory | Out-Null
    $target = Join-Path $CacheDirectory $config.filename
    # 0.7.1 already downloaded this alias before failing on its nonexistent checksum URL.
    $legacy = Join-Path $CacheDirectory 'Miniforge3-Windows-x86_64.exe'
    $appRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
    $local = @($target,$legacy,$env:FGLAB_MINIFORGE_INSTALLER,(Join-Path $appRoot $config.filename),(Join-Path (Join-Path $appRoot 'downloads') $config.filename)) | Where-Object { $_ } | Select-Object -Unique
    foreach ($file in $local) {
        if (Test-FGLabMiniforgeFile $file $config) {
            Write-FGLabStage ('Reusing verified Miniforge ' + $config.version + ': ' + $file)
            return $file
        }
    }
    Write-FGLabStage ('Pinned Miniforge version: ' + $config.version)
    Get-FGLabDownload $config.url $target $config
    if (!(Test-FGLabMiniforgeFile $target $config)) { throw 'Miniforge SHA256 or size mismatch; installation was not started.' }
    Write-FGLabStage ('Miniforge SHA256 verified: ' + $config.sha256)
    return $target
}

function Invoke-FGLabStartup([switch]$Doctor) {
    Remove-Item Env:FGLAB_BOOTSTRAP_COMPLETE -ErrorAction SilentlyContinue
    $script:FGLabProbeClock = [Diagnostics.Stopwatch]::StartNew()
    Write-FGLabTrace 'A01' 'running' 0 'Проверка среды исполнения'
    Write-FGLabProgress 1 'Поиск установленного Python'
    $appRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
    if (!$env:LOCALAPPDATA) { throw 'LOCALAPPDATA is not defined; cannot install a per-user runtime.' }
    $engineRoot = Join-Path $env:LOCALAPPDATA 'FGLab'
    $baseRoot = Join-Path $engineRoot 'miniforge'
    $pythonPath = Join-Path $baseRoot 'python.exe'
    $ensure = Join-Path $appRoot 'app\client_runtime.py'
    $main = Join-Path $appRoot 'app\main.py'
    if (!(Test-Path -LiteralPath $ensure) -or !(Test-Path -LiteralPath $main)) { throw 'Application files are missing; extract the entire FGLab archive.' }
    foreach ($candidate in (Get-FGLabPythonCandidates $appRoot $engineRoot)) {
        if (!(Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
        if ($candidate -match '[\\/]Microsoft[\\/]WindowsApps[\\/]') { continue }
        Write-FGLabProgress 4 'Запуск проверки Python'
        Write-FGLabStage ('Checking Python: ' + $candidate)
        $code = Invoke-FGLabNative $candidate @('-I','-X','utf8',$ensure,'--check')
        if ($code -eq 0) {
            Write-FGLabTrace 'A01' 'done' 14 'Среда Python и Qt проверена'
            Write-FGLabTrace 'A02' 'skipped' 14 'Подготовка Python и Qt' 'Среда уже установлена'
            Write-FGLabProgress 14 'Загрузка приложения'
            $env:FGLAB_BOOTSTRAP_COMPLETE = 'verified'
            $arguments = @('-I','-X','utf8','-u',$main)
            if ($Doctor) { $arguments += '--doctor' }
            return (Invoke-FGLabNative $candidate $arguments)
        }
        Write-FGLabStage ('Candidate is unavailable or incompatible (exit {0}); continuing.' -f $code)
    }
    Write-FGLabTrace 'A02' 'running' 0 'Подготовка Python и Qt'
    Write-FGLabProgress 14 'Подготовка Python и Qt'
    $mutex = New-Object Threading.Mutex($false, 'Local\FGLabBootstrap')
    $locked = $false
    try {
        try { $locked = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
        if (!$locked) { throw 'Another FGLab runtime installation is already running; wait for it to finish.' }
        New-Item -ItemType Directory -Force -Path $engineRoot | Out-Null
        # Windows PowerShell/.NET installations may otherwise negotiate an obsolete TLS version.
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        if (!(Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
            Write-FGLabProgress 14 'Загрузка и проверка Miniforge'
            if ((Test-Path -LiteralPath $baseRoot) -and (Get-ChildItem -LiteralPath $baseRoot -Force | Select-Object -First 1)) {
                $backup = $baseRoot + '.incomplete-' + [Guid]::NewGuid().ToString('N')
                Write-FGLabStage ('Preserving the incomplete Miniforge installation: ' + $backup)
                Move-Item -LiteralPath $baseRoot -Destination $backup
            }
            $installer = Get-FGLabMiniforgeInstaller $engineRoot
            Write-FGLabStage ('Installing Miniforge: ' + $baseRoot)
            Write-FGLabProgress 15 'Установка Miniforge'
            # NSIS consumes the entire remainder after /D=; it must be last and unquoted.
            $arguments = '/S /InstallationType=JustMe /RegisterPython=0 /AddToPath=0 /D=' + $baseRoot
            $process = Start-Process -Wait -PassThru -FilePath $installer -ArgumentList $arguments
            if ($process.ExitCode -ne 0) { throw ('Miniforge installer failed (exit {0}).' -f $process.ExitCode) }
            if (!(Test-Path -LiteralPath $pythonPath -PathType Leaf)) { throw ('Miniforge did not create the expected Python: ' + $pythonPath) }
        }
        Write-FGLabStage 'Preparing the client environment.'
        Write-FGLabProgress 16 'Проверка клиентского окружения'
        $arguments = @('-I','-X','utf8','-u',$ensure)
        if ($Doctor) { $arguments += '--doctor' } else { $arguments += '--launch' }
        return (Invoke-FGLabNative $pythonPath $arguments)
    } finally {
        if ($locked) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}

function Invoke-FGLabEntry([switch]$Doctor) {
    $exitCode = 1
    try {
        $startupLog = Initialize-FGLabLog
        Write-FGLabStage ('FGLab 0.8.1; PowerShell ' + $PSVersionTable.PSVersion)
        Write-FGLabStage ('Startup log: ' + $startupLog)
        $exitCode = Invoke-FGLabStartup -Doctor:$Doctor
        if ($exitCode -ne 0) { throw ('Application or runtime preparation exited with code ' + $exitCode) }
    } catch {
        if (!$env:FGLAB_BOOTSTRAP_COMPLETE) { Write-FGLabTrace 'A01' 'failed' 0 'Проверка среды исполнения' $_.Exception.Message }
        Write-Host ('FGLAB_STARTUP_ERROR ' + $_.Exception.Message)
        Write-Host $_.InvocationInfo.PositionMessage
        Write-Host $_.ScriptStackTrace
        if ($env:FGLAB_STARTUP_LOG) { Write-Host ('Startup log: ' + $env:FGLAB_STARTUP_LOG) }
        $exitCode = 1
    } finally {
        if ($script:FGLabTranscript) { Stop-Transcript | Out-Null }
    }
    return $exitCode
}

if ($MyInvocation.InvocationName -ne '.') { exit (Invoke-FGLabEntry -Doctor:$Doctor) }
