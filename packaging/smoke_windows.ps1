$ErrorActionPreference = "Stop"
$version = (Get-Content package.json -Raw | ConvertFrom-Json).version
$installer = (Resolve-Path "dist/FlowDesk-Setup-$version-x64.exe").Path
$env:FLOWDESK_WINDOWS_SMOKE_DIR = Join-Path $env:RUNNER_TEMP "flowdesk-smoke"
New-Item -ItemType Directory -Path $env:FLOWDESK_WINDOWS_SMOKE_DIR -Force | Out-Null

$setup = Start-Process -FilePath $installer -ArgumentList "/S" -PassThru
if (-not $setup.WaitForExit(90000)) { throw "FlowDesk installation timed out" }
if ($setup.ExitCode -ne 0) { throw "FlowDesk installer exited with $($setup.ExitCode)" }

$app = Join-Path $env:LOCALAPPDATA "Programs/FlowDesk/FlowDesk.exe"
if (-not (Test-Path $app)) { throw "Installed program was not found at $app" }
Start-Process -FilePath $app
$result = Join-Path $env:FLOWDESK_WINDOWS_SMOKE_DIR "result.json"
$deadline = (Get-Date).AddSeconds(155)
while (-not (Test-Path $result) -and (Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
}
if (-not (Test-Path $result)) { throw "Windows smoke test timed out" }
$report = Get-Content $result -Raw | ConvertFrom-Json
if (-not $report.ok -or $report.version -ne $version -or $report.video -ne "ready") {
    throw "FlowDesk smoke test failed: $($report | ConvertTo-Json -Compress)"
}
$media = Join-Path $env:FLOWDESK_WINDOWS_SMOKE_DIR "profile/data/media"
if (-not (Get-ChildItem $media -Filter "*.mp4" | Where-Object Length -gt 1024)) {
    throw "The installed app did not produce a video"
}
Write-Host "Windows installation, dashboard, and Korean MP4 rendering passed"
