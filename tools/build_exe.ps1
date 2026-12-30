param(
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = 'python'
}

if ($Clean) {
    foreach ($folder in @('build', 'dist')) {
        $path = Join-Path $root $folder
        if (Test-Path $path) {
            Remove-Item -Recurse -Force $path
        }
    }
}

$env:QT_QPA_PLATFORM = 'offscreen'
& $python tools/build_locales.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $python tools/build_icon.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $python -m PyInstaller --noconfirm --clean AppDeck.spec
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$exe = Join-Path $root 'dist\AppDeck\AppDeck.exe'
if (-not (Test-Path $exe)) {
    throw "Не найден $exe"
}
Write-Host "Готово: $exe"
