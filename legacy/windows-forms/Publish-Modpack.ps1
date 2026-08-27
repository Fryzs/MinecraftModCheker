<#
  Синхронізує локальну папку mods з DigitalOcean Spaces.
  Потрібен AWS CLI: https://aws.amazon.com/cli/
  Один раз виконайте: aws configure
  Уведіть Spaces Access Key як Access Key ID і Spaces Secret Key як Secret Access Key.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$ModsPath,

    [Parameter(Mandatory)]
    [string]$Bucket,

    # Наприклад: https://fra1.digitaloceanspaces.com
    [Parameter(Mandatory)]
    [string]$Endpoint,

    # Наприклад: https://my-modpack.fra1.cdn.digitaloceanspaces.com
    [Parameter(Mandatory)]
    [string]$PublicBaseUrl,

    [string]$Version = (Get-Date -Format 'yyyy.MM.dd.HHmm')
)

$ErrorActionPreference = 'Stop'

if (-not (Get-Command aws -ErrorAction SilentlyContinue)) {
    throw 'AWS CLI не знайдено. Встановіть його, виконайте "aws configure" та запустіть скрипт знову.'
}

$modsFolder = (Resolve-Path -LiteralPath $ModsPath).Path
if (-not (Test-Path -LiteralPath $modsFolder -PathType Container)) {
    throw "Папка mods не знайдена: $ModsPath"
}

$baseUrl = $PublicBaseUrl.TrimEnd('/')
$files = Get-ChildItem -LiteralPath $modsFolder -File -Recurse | ForEach-Object {
    $relativePath = [IO.Path]::GetRelativePath($modsFolder, $_.FullName).Replace('\', '/')
    $urlPath = ($relativePath -split '/' | ForEach-Object { [Uri]::EscapeDataString($_) }) -join '/'
    [PSCustomObject]@{
        path   = $relativePath
        sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        url    = "$baseUrl/mods/$urlPath"
    }
}

$index = [PSCustomObject]@{
    version = $Version
    files   = @($files)
}

$temporaryIndex = Join-Path $env:TEMP 'minecraft-modpack-files.json'
$index | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $temporaryIndex -Encoding utf8

try {
    Write-Host 'Синхронізація файлів mods з DigitalOcean Spaces…'
    # --delete прибирає зі сховища моди, яких більше немає у вашій локальній папці.
    aws s3 sync $modsFolder "s3://$Bucket/mods" --endpoint-url $Endpoint --delete --no-progress
    if ($LASTEXITCODE -ne 0) { throw "aws s3 sync завершився з кодом $LASTEXITCODE." }

    # Завантажуємо список останнім: тільки після повного оновлення всіх JAR-файлів.
    aws s3 cp $temporaryIndex "s3://$Bucket/files.json" --endpoint-url $Endpoint --content-type 'application/json' --cache-control 'no-cache' --no-progress
    if ($LASTEXITCODE -ne 0) { throw "Не вдалося завантажити files.json (код $LASTEXITCODE)." }

    Write-Host "Готово. Опубліковано $($files.Count) файл(ів), версія $Version." -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $temporaryIndex -Force -ErrorAction SilentlyContinue
}
