param(
    [string]$TaskUser = "$env:USERDOMAIN\$env:USERNAME",
    [string]$TaskName = "MetaLeadCRM-AssignmentReminders",
    [switch]$UpdateExisting,
    [switch]$PreviewXml,
    [ValidateRange(0, 60)]
    [int]$PreviewDelaySeconds = 0
)

$ErrorActionPreference = "Stop"
$repositoryRoot = "D:\Meta-Lead-Test"
$runnerScript = Join-Path $repositoryRoot "scripts\Run-AssignmentReminders.ps1"
$powerShellExecutable = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $existingTask -and -not $UpdateExisting -and -not $PreviewXml) {
    Write-Host "A task with this name already exists. No changes were made."
    Write-Host "Inspect it with: Get-ScheduledTask -TaskName '$TaskName' | Format-List *"
    Write-Host "Exported task definition:"
    Export-ScheduledTask -TaskName $TaskName
    throw "Refusing to overwrite an existing scheduled task."
}

if ($PreviewDelaySeconds -gt 0 -and -not $PreviewXml) {
    throw "PreviewDelaySeconds can only be used with PreviewXml."
}

function New-AssignmentReminderTaskXml {
    param([Parameter(Mandatory = $true)][datetime]$StartBoundary)

    $escapedUser = [System.Security.SecurityElement]::Escape($TaskUser)
    $escapedRunner = [System.Security.SecurityElement]::Escape($runnerScript)
    $escapedRoot = [System.Security.SecurityElement]::Escape($repositoryRoot)
    $escapedPowerShell = [System.Security.SecurityElement]::Escape(
        $powerShellExecutable
    )
    $escapedStartBoundary = [System.Security.SecurityElement]::Escape(
        $StartBoundary.ToString(
            "yyyy-MM-ddTHH:mm:00",
            [Globalization.CultureInfo]::InvariantCulture
        )
    )

    return @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Assignment reminder worker; startup and once-per-minute schedule.</Description>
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
    <AllowHardTerminate>true</AllowHardTerminate>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT72H</ExecutionTimeLimit>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>2</Count>
    </RestartOnFailure>
  </Settings>
  <Triggers>
    <BootTrigger>
      <Enabled>true</Enabled>
    </BootTrigger>
    <CalendarTrigger>
      <StartBoundary>$escapedStartBoundary</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
      <Repetition>
        <Interval>PT1M</Interval>
        <Duration>P1D</Duration>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
    </CalendarTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>$escapedPowerShell</Command>
      <Arguments>-NoProfile -NonInteractive -File "$escapedRunner"</Arguments>
      <WorkingDirectory>$escapedRoot</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@
}

if ($PreviewXml) {
    if ($PreviewDelaySeconds -gt 0) {
        Start-Sleep -Seconds $PreviewDelaySeconds
    }
    $boundaryTime = (Get-Date).AddMinutes(6)
    $startBoundary = Get-Date `
        -Year $boundaryTime.Year `
        -Month $boundaryTime.Month `
        -Day $boundaryTime.Day `
        -Hour $boundaryTime.Hour `
        -Minute $boundaryTime.Minute `
        -Second 0
    $taskXml = New-AssignmentReminderTaskXml -StartBoundary $startBoundary
    [Console]::Out.Write($taskXml)
    exit 0
}

if ($null -ne $existingTask) {
    $backupRoot = "D:\Meta-Lead-Test-Backups\ScheduledTasks"
    $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $safeTaskName = $TaskName -replace '[^\w.-]', '_'
    $backupFile = Join-Path $backupRoot "$safeTaskName-$timestamp.xml"
    New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
    $currentXml = Export-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    if ([string]::IsNullOrWhiteSpace($currentXml)) {
        throw "Could not export the existing task; no task changes were made."
    }
    Set-Content -LiteralPath $backupFile -Value $currentXml -Encoding Unicode
    if ((Get-Item -LiteralPath $backupFile).Length -le 0) {
        throw "Task export backup is empty; no task changes were made."
    }
    Write-Host "Existing task definition backed up to: $backupFile"
}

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
    $boundaryTime = (Get-Date).AddMinutes(6)
    $startBoundary = Get-Date `
        -Year $boundaryTime.Year `
        -Month $boundaryTime.Month `
        -Day $boundaryTime.Day `
        -Hour $boundaryTime.Hour `
        -Minute $boundaryTime.Minute `
        -Second 0
    $taskXml = New-AssignmentReminderTaskXml -StartBoundary $startBoundary
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Xml $taskXml `
        -User $TaskUser `
        -Password $plainPassword `
        -Force:$UpdateExisting `
        -ErrorAction Stop | Out-Null
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    $plainPassword = $null
}

Write-Host "Registered task '$TaskName'."
Get-ScheduledTask -TaskName $TaskName |
    Select-Object TaskName, State, TaskPath
