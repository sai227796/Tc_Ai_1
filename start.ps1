$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$py=(Resolve-Path .venv/Scripts/python.exe).Path
$pg=".npmtool/node_modules/@embedded-postgres/windows-x64/native/bin/pg_ctl.exe"
if ((Test-Path .pg) -and (Test-Path $pg)) {
    & $pg -D .pg status
    if ($LASTEXITCODE -ne 0) { & $pg -D .pg -l postgres.log -o "-p 55432 -h 127.0.0.1" start }
}
& $py -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Database migration failed' }
function Start-TrustService($port,$exe,$arguments,$directory,$log) {
    $client=[Net.Sockets.TcpClient]::new()
    try { $client.Connect('127.0.0.1',$port) } catch {}
    $up=$client.Connected
    $client.Dispose()
    if (!$up) {
        $p=Start-Process -WindowStyle Hidden -FilePath $exe -WorkingDirectory $directory -ArgumentList $arguments -RedirectStandardError "$PSScriptRoot/$log.log" -PassThru
        Set-Content ".trust-$port.pid" $p.Id
    }
}
$dockerBin="$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin"
if (!(Get-Command docker -ErrorAction SilentlyContinue) -and (Test-Path "$dockerBin\docker.exe")) {
    $env:Path="$dockerBin;$env:Path"
}
if (Get-Command docker -ErrorAction SilentlyContinue) {
    Start-TrustService 8091 $py '-m uvicorn sandbox.service:app --port 8091' $PSScriptRoot 'runner'
}
Start-TrustService 8000 $py '-m uvicorn backend.main:app --port 8000' $PSScriptRoot 'api'
$nodeExe=if (Get-Command node -ErrorAction SilentlyContinue) {(Get-Command node).Source} else {Get-Content .npmtool/node.path}
Start-TrustService 5173 $nodeExe 'node_modules/vite/bin/vite.js --host 127.0.0.1' "$PSScriptRoot/frontend" 'vite-error'
for ($i=0;$i -lt 60;$i++) {
    try {
        $health=Invoke-RestMethod 'http://127.0.0.1:5173/api/health' -TimeoutSec 7
        if ($health.database) {
            if (!$health.docker) { Write-Warning 'Docker verification is unavailable. Check Docker Desktop and runner.log.' }
            if (!$health.gemini) { Write-Warning 'Check the AI service configuration before using chat.' }
            Write-Output 'TrustCode AI is running at http://127.0.0.1:5173'
            return
        }
    } catch {}
    Start-Sleep 2
}
throw 'Startup timed out. Check api.log, postgres.log and vite-error.log.'
