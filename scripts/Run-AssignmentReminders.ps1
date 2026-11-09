param(
    [string]$PythonExecutable = "D:\Meta-Lead-Test\.venv\Scripts\python.exe",
    [string]$WorkerModule = "backend.assignment_reminders",
    [string]$LogFile = "D:\Meta-Lead-Test\logs\assignment-reminders.log"
)

$ErrorActionPreference = "Stop"
$repositoryRoot = "D:\Meta-Lead-Test"
$logDirectory = Split-Path -Parent $LogFile
$maximumLogBytes = 5MB
$retainedLogs = 10
$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss zzz"

function Write-RunnerLog {
    param([Parameter(Mandatory = $true)][string]$Message)
    Add-Content -LiteralPath $LogFile -Value "[$timestamp] $Message" -Encoding UTF8
}

function Rotate-RunnerLog {
    if (-not (Test-Path -LiteralPath $LogFile)) {
        return
    }
    if ((Get-Item -LiteralPath $LogFile).Length -lt $maximumLogBytes) {
        return
    }

    $oldestLog = "$LogFile.$retainedLogs"
    if (Test-Path -LiteralPath $oldestLog) {
        Remove-Item -LiteralPath $oldestLog
    }
    for ($index = $retainedLogs - 1; $index -ge 1; $index--) {
        $source = "$LogFile.$index"
        if (Test-Path -LiteralPath $source) {
            Move-Item -LiteralPath $source -Destination "$LogFile.$($index + 1)"
        }
    }
    Move-Item -LiteralPath $LogFile -Destination "$LogFile.1"
}

$process = $null
try {
    if ($WorkerModule -notmatch '^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*$') {
        throw "WorkerModule must be a Python dotted module name."
    }

    Set-Location -LiteralPath $repositoryRoot
    New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
    Rotate-RunnerLog

    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $PythonExecutable
    $startInfo.Arguments = "-m $WorkerModule"
    $startInfo.WorkingDirectory = $repositoryRoot
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true

    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $startInfo

    Write-RunnerLog "Starting reminder worker."
    if (-not $process.Start()) {
        throw "Process.Start returned false for the configured Python executable."
    }

    $stdoutTask = $process.StandardOutput.ReadToEndAsync()
    $stderrTask = $process.StandardError.ReadToEndAsync()
    $process.WaitForExit()
    $stdout = $stdoutTask.GetAwaiter().GetResult()
    $stderr = $stderrTask.GetAwaiter().GetResult()

    foreach ($line in ($stdout -split '\r?\n')) {
        if ($line.Length -gt 0) {
            Write-RunnerLog "stdout: $line"
        }
    }
    foreach ($line in ($stderr -split '\r?\n')) {
        if ($line.Length -gt 0) {
            Write-RunnerLog "stderr: $line"
        }
    }

    $exitCode = $process.ExitCode
    Write-RunnerLog "exit_code=$exitCode"
}
catch {
    $exitCode = 1
    $failure = $_
    try {
        New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
        Rotate-RunnerLog
        Write-RunnerLog "Runner exception: $($failure.Exception.ToString())"
        if ($failure.ScriptStackTrace) {
            Write-RunnerLog "PowerShell stack: $($failure.ScriptStackTrace)"
        }
        Write-RunnerLog "exit_code=$exitCode"
    }
    catch {
        [Console]::Error.WriteLine(
            "Failed to write reminder runner log: $($_.Exception.ToString())"
        )
        [Console]::Error.WriteLine(
            "Original runner exception: $($failure.Exception.ToString())"
        )
    }
}
finally {
    if ($null -ne $process) {
        $process.Dispose()
    }
}

exit $exitCode
