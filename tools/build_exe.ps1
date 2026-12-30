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

# Нельзя удалять/перезаписывать dist, пока запущен AppDeck из этой сборки:
# иначе работающее приложение теряет иконки и файлы и сыплет ошибками.
$running = Get-CimInstance Win32_Process -Filter "Name='AppDeck.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
        $_.ExecutablePath -and
        $_.ExecutablePath.StartsWith($root, [System.StringComparison]::OrdinalIgnoreCase)
    }
if ($running) {
    $pids = ($running | ForEach-Object { $_.ProcessId }) -join ', '
    throw "AppDeck запущен из этой папки (PID: $pids). Закройте приложение перед сборкой."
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
