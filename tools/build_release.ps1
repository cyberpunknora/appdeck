param(
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$versionFile = Join-Path $root 'version.py'
$versionMatch = Select-String -Path $versionFile -Pattern 'APP_VERSION\s*=\s*"([^"]+)"'
if (-not $versionMatch) {
    throw "Не удалось определить APP_VERSION из $versionFile"
}
$version = $versionMatch.Matches[0].Groups[1].Value

$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
)
$iscc = $isccCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) {
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($command) { $iscc = $command.Source }
}
if (-not $iscc) {
    throw 'Не найден ISCC.exe. Установите Inno Setup 6 (winget install JRSoftware.InnoSetup).'
}

$buildArgs = @()
if ($Clean) { $buildArgs += '-Clean' }
& (Join-Path $PSScriptRoot 'build_exe.ps1') @buildArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$releaseDir = Join-Path $root 'dist\release'
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null

& $iscc "/DMyAppVersion=$version" (Join-Path $root 'installer\AppDeck.iss')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$portableZip = Join-Path $releaseDir "AppDeck-$version-win64-portable.zip"
if (Test-Path $portableZip) { Remove-Item -Force $portableZip }
Compress-Archive -Path (Join-Path $root 'dist\AppDeck') -DestinationPath $portableZip -Force

$artifacts = @(
    "AppDeck-Setup-$version-win64.exe",
    "AppDeck-$version-win64-portable.zip"
)
$lines = foreach ($name in $artifacts) {
    $path = Join-Path $releaseDir $name
    if (-not (Test-Path $path)) { throw "Не найден артефакт: $path" }
    $hash = (Get-FileHash -Path $path -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $name"
}
$sumsPath = Join-Path $releaseDir 'SHA256SUMS.txt'
Set-Content -Path $sumsPath -Value $lines -Encoding ascii

Write-Host "Готово (версия $version):"
Get-ChildItem -Path $releaseDir -File |
    Sort-Object Name |
    ForEach-Object { "  {0}  ({1:N1} МБ)" -f $_.Name, ($_.Length / 1MB) }
