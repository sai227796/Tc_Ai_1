$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$base='http://127.0.0.1:5173'
if ((Invoke-WebRequest -UseBasicParsing $base).StatusCode -ne 200) { throw 'Web unavailable' }
$health=Invoke-RestMethod "$base/api/health"
if (!$health.docker -or !$health.gemini -or $health.database -ne 'postgresql') { throw 'Check service configuration' }
foreach ($route in 'history','analytics','languages') {
    if ((Invoke-WebRequest -UseBasicParsing "$base/api/$route").StatusCode -ne 200) {throw $route}
}
$codes=@{
    Python='print(42)'
    JavaScript='console.log(42)'
    C="#include <stdio.h>\nint main(){puts(""42"");}"
    'C++'="#include <iostream>\nint main(){std::cout<<42;}"
    Java='public class Main {public static void main(String[] a){System.out.println(42);}}'
}
foreach ($language in $codes.Keys) {
    $data=@{language=$language;code=$codes[$language].Replace('\n', [string][char]10);cases=@(@{input='';expected='42'})} | ConvertTo-Json -Depth 5
    $out=Invoke-RestMethod "$base/api/execute" -Method Post -ContentType application/json -Body $data -TimeoutSec 90
    if ($out.rows.Count -ne 1 -or !$out.rows[0].passed -or $out.rows[0].actual.Trim() -ne '42') { throw "$language failed $($out.error)" }
    Write-Output "$language passed"
}
docker compose run --rm --no-deps -v "$PSScriptRoot/backend/tests:/app/backend/tests:ro" runner python -m pytest -q backend/tests --tb=short
if ($LASTEXITCODE -ne 0) {throw 'Regression suite failed'}
