param(
    [string]$TaskUser = "$env:USERDOMAIN\$env:USERNAME",
    [string]$TaskName = "MetaLeadCRM-LeadScoringRefresh"
)

$ErrorActionPreference = "Stop"
$repositoryRoot = "D:\Meta-Lead-Test"
$runnerScript = Join-Path $repositoryRoot "scripts\Run-AssignmentReminders.ps1"
$pythonWorker = "backend.lead_scoring.v1.refresh"
$logFile = Join-Path $repositoryRoot "logs\lead-scoring-refresh.log"
$powerShellExecutable = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"

$existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $existingTask) {
    throw "A task with this name already exists; refusing to overwrite it."
}

$escapedUser = [System.Security.SecurityElement]::Escape($TaskUser)
$escapedRunner = [System.Security.SecurityElement]::Escape($runnerScript)
$escapedLogFile = [System.Security.SecurityElement]::Escape($logFile)
$escapedWorker = [System.Security.SecurityElement]::Escape($pythonWorker)
$escapedPowerShell = [System.Security.SecurityElement]::Escape($powerShellExecutable)
$startBoundary = (Get-Date).Date.AddDays(1).AddHours(2).AddMinutes(15)
$escapedStartBoundary = [System.Security.SecurityElement]::Escape(
    $startBoundary.ToString(
        "yyyy-MM-ddTHH:mm:00",
        [Globalization.CultureInfo]::InvariantCulture
    )
)
$taskXml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Daily reconciliation of AI lead-scoring snapshots and queued CRM events.</Description>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <UserId>$escapedUser</UserId>
      <LogonType>Password</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>true</StartWhenAvailable>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
  </Settings>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>$escapedStartBoundary</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>$escapedPowerShell</Command>
      <Arguments>-NoProfile -NonInteractive -File "$escapedRunner" -WorkerModule "$escapedWorker" -LogFile "$escapedLogFile"</Arguments>
      <WorkingDirectory>$repositoryRoot</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@

$securePassword = Read-Host `
    "Enter the password for $TaskUser (not echoed or written to logs)" `
    -AsSecureString
$passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR(
    $securePassword
)
try {
    $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
        $passwordPointer
    )
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Xml $taskXml `
        -User $TaskUser `
        -Password $plainPassword `
        -ErrorAction Stop | Out-Null
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    $plainPassword = $null
}

Write-Host "Registered daily task '$TaskName' at 2:15 AM."
