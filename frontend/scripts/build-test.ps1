$env:NEXT_PUBLIC_API_URL = "/backend"
$env:NEXT_TELEMETRY_DISABLED = "1"

Write-Output "Building frontend with NEXT_PUBLIC_API_URL=/backend"
& npm run build
exit $LASTEXITCODE
