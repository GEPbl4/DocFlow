param(
    [string]$PythonExe = "$env:USERPROFILE\.venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$SpecPath = Join-Path $ProjectRoot "DocFlow.spec"
$DistRoot = Join-Path $ProjectRoot "dist"
$DistApp = Join-Path $DistRoot "DocFlow"
$InternalRoot = Join-Path $DistApp "_internal"
$ZipPath = Join-Path $DistRoot "DocFlow-Windows.zip"

if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Python not found: $PythonExe"
}

Write-Host "Using Python:" $PythonExe
$BasePrefix = (& $PythonExe -c "import sys; print(sys.base_prefix)").Trim()
$LibraryBin = Join-Path $BasePrefix "Library\\bin"
$ExtraDllNames = @(
    "sqlite3.dll",
    "libcrypto-3-x64.dll",
    "libssl-3-x64.dll",
    "liblzma.dll",
    "libbz2.dll",
    "ffi.dll",
    "libexpat.dll"
)

Push-Location $ProjectRoot
try {
    & $PythonExe -m pip install --upgrade pip
    & $PythonExe -m pip install -r (Join-Path $ProjectRoot "requirements.txt") pyinstaller

    if (Test-Path -LiteralPath (Join-Path $ProjectRoot "build")) {
        Remove-Item -LiteralPath (Join-Path $ProjectRoot "build") -Recurse -Force
    }

    if (Test-Path -LiteralPath $DistRoot) {
        Remove-Item -LiteralPath $DistRoot -Recurse -Force
    }

    & $PythonExe -m PyInstaller --clean $SpecPath

    if (-not (Test-Path -LiteralPath $DistApp)) {
        throw "Build output folder not found: $DistApp"
    }

    if (Test-Path -LiteralPath $LibraryBin) {
        foreach ($DllName in $ExtraDllNames) {
            $SourceDll = Join-Path $LibraryBin $DllName
            if (Test-Path -LiteralPath $SourceDll) {
                Copy-Item -LiteralPath $SourceDll -Destination (Join-Path $InternalRoot $DllName) -Force
            }
        }
    }

    if (Test-Path -LiteralPath $ZipPath) {
        Remove-Item -LiteralPath $ZipPath -Force
    }

    $Compressed = $false
    for ($Attempt = 1; $Attempt -le 5; $Attempt++) {
        try {
            Compress-Archive -LiteralPath $DistApp -DestinationPath $ZipPath -Force
            $Compressed = $true
            break
        }
        catch {
            if ($Attempt -eq 5) {
                throw
            }
            Start-Sleep -Seconds 3
        }
    }

    if (-not $Compressed) {
        throw "Zip archive was not created."
    }
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "Build completed."
Write-Host "Folder:" $DistApp
Write-Host "Zip:" $ZipPath
