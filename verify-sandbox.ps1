$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:Path += ";$env:SystemRoot\System32;$env:SystemRoot"
$roots = @("$env:LOCALAPPDATA\Programs\DockerDesktop", "$env:ProgramFiles\Docker\Docker")
$desktop = $roots | Where-Object { Test-Path "$_\Docker Desktop.exe" } | Select-Object -First 1
if ($desktop) { $env:Path = "$desktop\resources\bin;$env:Path" }
if (!(Get-Command docker.exe -ErrorAction SilentlyContinue)) { throw 'Docker Desktop installation is missing.' }
if ($desktop -and !(Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue)) {
    Start-Process -FilePath "$desktop\Docker Desktop.exe" -WindowStyle Hidden
}
Write-Host 'Waiting for the local Docker Desktop Linux engine. Complete any first-run prompts in Docker Desktop.'
$deadline = (Get-Date).AddMinutes(4)
do {
    $endpoint = docker.exe context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' 2>$null
    if ($endpoint -like 'npipe://*') {
        $env:DOCKER_CONTEXT = 'desktop-linux'
        $os = docker.exe info --format '{{.OSType}}' 2>$null
        if ($LASTEXITCODE -eq 0 -and $os -eq 'linux') { break }
    }
    Start-Sleep 4
} while ((Get-Date) -lt $deadline)
if ($os -ne 'linux') { throw 'Docker Desktop Linux engine unavailable. Check WSL and Docker Desktop startup.' }
docker.exe build --tag trustcode-runner ./sandbox
if ($LASTEXITCODE -ne 0) { throw 'Sandbox build failed.' }
$report = Join-Path $PSScriptRoot '.pytest_cache\sandbox.xml'
& .\.venv\Scripts\python.exe -m pytest backend/tests/test_system.py::test_docker -v -rs "--junitxml=$report"
if ($LASTEXITCODE -ne 0) { throw 'Docker tests failed.' }
[xml]$results = Get-Content $report -Raw
$cases = $results.SelectNodes('//testcase')
if ($cases.Count -ne 8 -or $results.SelectNodes('//skipped|//error|//failure').Count) {
    throw 'Expected eight passing Docker tests with no skips.'
}
& .\start.ps1
$health = Invoke-RestMethod 'http://127.0.0.1:5173/api/health'
if (!$health.docker) { throw 'Tests passed but the API cannot reach the runner.' }
Write-Host 'All eight Docker tests passed and the TrustCode runner is ready.'
