Set-Location $PSScriptRoot
foreach ($port in 5173,8000,8091) {
    $file=".trust-$port.pid"
    if (!(Test-Path $file)) {continue}
    $serverId=[int](Get-Content $file)
    $process=Get-CimInstance Win32_Process -Filter "ProcessId=$serverId"
    if (!$process) {continue}
    if ($port -eq 5173 -and $process.Name -eq 'node.exe' -and $process.CommandLine.Contains('node_modules/vite/bin/vite.js --host 127.0.0.1')) {
        Stop-Process -Id $serverId
    }
    if ($port -ne 5173 -and $process.CommandLine.Contains($PSScriptRoot) -and $process.CommandLine.Contains("uvicorn") -and $process.CommandLine.Contains("--port $port")) {
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$serverId" | Where-Object { $_.CommandLine -eq $process.CommandLine } | ForEach-Object { Stop-Process -Id $_.ProcessId }
        Stop-Process -Id $serverId -ErrorAction SilentlyContinue
    }
}
Start-Sleep 2
