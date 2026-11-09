param(
    [switch]$ProcessHealthCheck
)

$ErrorActionPreference = "Stop"

$repositoryRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repositoryRoot ".venv\Scripts\python.exe"
$logDirectory = Join-Path $repositoryRoot "logs"
$logFile = Join-Path $logDirectory "whatsapp-customer-followups.jsonl"
$heartbeatFile = Join-Path $logDirectory "whatsapp-customer-followups-health.json"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Project Python executable is missing: $python"
}

if (-not (Test-Path -LiteralPath (Join-Path $repositoryRoot ".env") -PathType Leaf)) {
    throw "Protected worker environment file is missing"
}

New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$env:WHATSAPP_CUSTOMER_FOLLOWUP_LOG_FILE = $logFile
$env:WHATSAPP_CUSTOMER_FOLLOWUP_HEARTBEAT_FILE = $heartbeatFile

Push-Location $repositoryRoot
try {
    if ($ProcessHealthCheck) {
        & $python -m backend.whatsapp_customer_followups --process-health-check
        exit $LASTEXITCODE
    }

    & $python -m backend.whatsapp_customer_followups --health-check
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    & $python -m backend.whatsapp_customer_followups
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
