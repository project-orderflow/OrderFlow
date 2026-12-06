$ErrorActionPreference = "Stop"

$repositoryRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repositoryRoot "docker-compose.test.yml"

& docker compose -f $composeFile up --build --abort-on-container-exit --exit-code-from backend-test backend-test
$testExitCode = $LASTEXITCODE

& docker compose -f $composeFile down
if ($LASTEXITCODE -ne 0) {
    Write-Warning "Could not remove stopped test containers. The test database volume was preserved."
}

if ($testExitCode -ne 0) {
    throw "Backend tests failed with exit code $testExitCode."
}
