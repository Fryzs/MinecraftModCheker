param(
    [switch]$SkipInstall,
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Artifacts = Join-Path $Root "artifacts"

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments
    )

    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code $LASTEXITCODE: $Command $Arguments"
    }
}

Push-Location $Root
try {
    if ($env:OS -ne "Windows_NT") {
        throw "The Windows package must be built on Windows."
    }

    if (-not $SkipInstall) {
        Invoke-Checked python -m pip install --upgrade pip
        Invoke-Checked python -m pip install . nuitka ordered-set zstandard
    }

    if (-not $SkipTests) {
        $previousPlatform = $env:QT_QPA_PLATFORM
        $env:QT_QPA_PLATFORM = "offscreen"
        try {
            Invoke-Checked python -m unittest discover -s tests -v
        }
        finally {
            $env:QT_QPA_PLATFORM = $previousPlatform
        }
    }

    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    if (-not (Test-Path $vswhere)) {
        throw "Visual Studio 2022 Build Tools are required (vswhere.exe was not found)."
    }
    $vsPath = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vsPath) {
        throw "The MSVC x64 build tools were not found."
    }
    Import-Module (Join-Path $vsPath "Common7\Tools\Microsoft.VisualStudio.DevShell.dll")
    Enter-VsDevShell -VsInstallPath $vsPath -SkipAutomaticLocation -DevCmdArguments "-arch=x64 -host_arch=x64"

    $pythonScripts = python -c "import sysconfig; print(sysconfig.get_path('scripts'))"
    if ($LASTEXITCODE -ne 0 -or -not $pythonScripts) {
        throw "Unable to locate the Python scripts directory."
    }
    $deploy = Join-Path $pythonScripts "pyside6-deploy.exe"
    if (-not (Test-Path $deploy)) {
        throw "pyside6-deploy.exe was not installed for the selected Python interpreter."
    }
    Invoke-Checked $deploy -c pysidedeploy.spec -f

    $exe = Get-ChildItem -Path (Join-Path $Root "dist") -Filter "ModFlow.exe" -Recurse |
        Select-Object -First 1
    if (-not $exe) {
        throw "pyside6-deploy completed without producing ModFlow.exe."
    }

    $cliHelp = & $exe.FullName --help 2>&1 | Out-String
    $cliExitCode = $LASTEXITCODE
    if ($cliExitCode -ne 0) {
        throw "Packaged CLI smoke test failed with exit code $cliExitCode."
    }
    if ($cliHelp -match "--no-clamav") {
        throw "The Windows CLI must not expose the ClamAV option."
    }

    $previousPlatform = $env:QT_QPA_PLATFORM
    $previousSmoke = $env:MODFLOW_GUI_SMOKE_TEST
    $env:QT_QPA_PLATFORM = "offscreen"
    $env:MODFLOW_GUI_SMOKE_TEST = "1"
    try {
        $guiSmoke = Start-Process -FilePath $exe.FullName -Wait -PassThru
    }
    finally {
        $env:QT_QPA_PLATFORM = $previousPlatform
        $env:MODFLOW_GUI_SMOKE_TEST = $previousSmoke
    }
    if ($guiSmoke.ExitCode -ne 0) {
        throw "Packaged GUI smoke test failed with exit code $($guiSmoke.ExitCode)."
    }

    $assetRoot = Join-Path $exe.Directory.FullName "modflow\assets"
    $requiredAssets = @(
        (Join-Path $assetRoot "icons\mod-flow.svg"),
        (Join-Path $assetRoot "icons\drive-ready.svg"),
        (Join-Path $assetRoot "icons\state-done.svg"),
        (Join-Path $assetRoot "icons\chevron-down.svg"),
        (Join-Path $assetRoot "previews\instance-generic.png"),
        (Join-Path $assetRoot "sounds\start.wav"),
        (Join-Path $assetRoot "sounds\success.wav"),
        (Join-Path $assetRoot "sounds\cancel.wav"),
        (Join-Path $assetRoot "sounds\error.wav"),
        (Join-Path $assetRoot "fonts\Geist-Variable.ttf"),
        (Join-Path $assetRoot "icons\LICENSE.lucide.txt"),
        (Join-Path $assetRoot "fonts\LICENSE.geist.txt")
    )
    foreach ($asset in $requiredAssets) {
        if (-not (Test-Path $asset)) {
            throw "Required packaged resource is missing: $asset"
        }
    }

    $multimediaPlugin = Get-ChildItem -Path $exe.Directory.FullName -File -Recurse |
        Where-Object { $_.Directory.Name -eq "multimedia" -and $_.Extension -eq ".dll" } |
        Select-Object -First 1
    if (-not $multimediaPlugin) {
        throw "The packaged Qt Multimedia backend is missing."
    }

    $packagedKey = Get-ChildItem -Path $exe.Directory.FullName -Filter "service-account.json" -Recurse |
        Select-Object -First 1
    if ($packagedKey) {
        throw "Refusing to package an unencrypted Google Service Account: $($packagedKey.FullName)"
    }

    $version = python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
    if ($LASTEXITCODE -ne 0 -or -not $version) {
        throw "Unable to read the package version from pyproject.toml."
    }

    $commit = if ($env:GITHUB_SHA) { $env:GITHUB_SHA } else { "local" }
    @(
        "Mod Flow $version",
        "Windows x64 portable build",
        "Built: $([DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ'))",
        "Commit: $commit",
        "Code signing: unsigned"
    ) | Set-Content -Path (Join-Path $exe.Directory.FullName "BUILD-INFO.txt") -Encoding ascii

    New-Item -ItemType Directory -Path $Artifacts -Force | Out-Null
    $archiveName = "ModFlow-$version-Windows-x64.zip"
    $archivePath = Join-Path $Artifacts $archiveName
    if (Test-Path $archivePath) {
        Remove-Item $archivePath -Force
    }
    Compress-Archive -Path (Join-Path $exe.Directory.FullName "*") -DestinationPath $archivePath -CompressionLevel Optimal

    $hash = Get-FileHash -Path $archivePath -Algorithm SHA256
    "$($hash.Hash.ToLowerInvariant())  $archiveName" |
        Set-Content -Path "$archivePath.sha256" -Encoding ascii

    Write-Host "Windows package: $archivePath"
    Write-Host "SHA-256: $($hash.Hash.ToLowerInvariant())"
}
finally {
    Pop-Location
}
