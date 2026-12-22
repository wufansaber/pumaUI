$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot

$python = Join-Path $projectRoot ".venv-build\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Build environment not found. Create .venv-build and install requirements-build.txt."
}

& $python scripts\run_isolated_test_suite.py
if ($LASTEXITCODE -ne 0) {
    throw "Tests failed. Package was not built."
}

& $python -m PyInstaller --noconfirm --clean Puma9980UI.spec
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed."
}

& $python -m PyInstaller --noconfirm --clean Puma9980KeyGenerator.spec
if ($LASTEXITCODE -ne 0) {
    throw "Key generator PyInstaller build failed."
}

$exe = Join-Path $projectRoot "dist\Puma9980UI\Puma9980UI.exe"
if (-not (Test-Path -LiteralPath $exe)) {
    throw "Expected executable was not created: $exe"
}
$config = Join-Path (Split-Path -Parent $exe) "config.xml"
if ((Get-FileHash -LiteralPath $config).Hash -ne (Get-FileHash -LiteralPath (Join-Path $projectRoot "config.xml")).Hash) {
    throw "Packaged config.xml does not match the project defaults."
}
$keyGeneratorExe = Join-Path $projectRoot "dist\Puma9980KeyGenerator\Puma9980KeyGenerator.exe"
if (-not (Test-Path -LiteralPath $keyGeneratorExe)) {
    throw "Expected key generator executable was not created: $keyGeneratorExe"
}

# Verify the collected files using the packaged executable, outside the source tree.
$smokeDir = Join-Path $projectRoot ("build\smoke-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $smokeDir | Out-Null
$previousData = $env:LOCALAPPDATA
try {
    $env:LOCALAPPDATA = $smokeDir
    $smoke = Start-Process -FilePath $exe -ArgumentList "--smoke-test" -WorkingDirectory $smokeDir -WindowStyle Hidden -Wait -PassThru
    $report = Get-Content -LiteralPath (Join-Path $smokeDir "Puma9980UI\package-smoke-report.json") -Raw | ConvertFrom-Json
    if ($smoke.ExitCode -ne 0 -or !$report.passed -or !$report.checks.camera_wafer_image -or !$report.checks.startup_optics_xml_reload) {
        throw "Packaged smoke test failed. See $smokeDir"
    }
}
finally {
    $env:LOCALAPPDATA = $previousData
}

$releaseDir = Join-Path $projectRoot "release"
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
$archive = Join-Path $releaseDir "Puma9980UI-Windows.zip"
$archiveCreated = $false
for ($attempt = 1; $attempt -le 5; $attempt++) {
    try {
        Compress-Archive -LiteralPath (Join-Path $projectRoot "dist\Puma9980UI") -DestinationPath $archive -Force
        $archiveCreated = $true
        break
    }
    catch {
        if ($attempt -eq 5) {
            throw
        }
        Start-Sleep -Seconds 2
    }
}
if (-not $archiveCreated) {
    throw "Release archive was not created."
}

$keyGeneratorArchive = Join-Path $releaseDir "Puma9980-KeyGenerator-Windows.zip"
Compress-Archive -LiteralPath (Join-Path $projectRoot "dist\Puma9980KeyGenerator") -DestinationPath $keyGeneratorArchive -Force

# Keep the generator's Qt runtime in its own directory inside the admin bundle.
$adminBundle = Join-Path $releaseDir "Puma9980UI-Admin-Windows.zip"
$bundleItems = @(
    $exe
    $config
    (Join-Path (Split-Path -Parent $exe) "_internal")
    (Split-Path -Parent $keyGeneratorExe)
)
Compress-Archive -LiteralPath $bundleItems -DestinationPath $adminBundle -Force

Write-Host "Executable: $exe"
Write-Host "Release archive: $archive"
Write-Host "Administrator key generator: $keyGeneratorExe"
Write-Host "Administrator archive: $keyGeneratorArchive"
Write-Host "Administrator bundle (simulator and key generator): $adminBundle"
