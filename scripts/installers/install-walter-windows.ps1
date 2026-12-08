[CmdletBinding()]
param(
    [string]$BundlePath = "",
    [string]$BundleUrl = "https://github.com/ee-kapranov/walter-cad-assistant/releases/latest/download/walter-cad-assistant-bundle.zip"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Write-Status {
    param([string]$Message)
    Write-Host "==> $Message"
}

function Find-BundleRoot {
    param([string]$Root)
    $pyproject = Join-Path $Root "pyproject.toml"
    $bridge = Join-Path $Root "walter_bridge"
    if ((Test-Path $pyproject -PathType Leaf) -and (Test-Path $bridge -PathType Container)) {
        return (Resolve-Path $Root).Path
    }
    $candidate = Get-ChildItem -Path $Root -Filter "pyproject.toml" -File -Recurse |
        Where-Object {
            Test-Path (Join-Path $_.DirectoryName "walter_bridge") -PathType Container
        } |
        Select-Object -First 1
    if ($null -eq $candidate) {
        throw "No unpacked W.A.L.T.E.R. bundle was found in '$Root'."
    }
    return $candidate.DirectoryName
}

Write-Warning "Windows 10/11 support is experimental until tested on native Windows."

$temporaryRoot = Join-Path ([System.IO.Path]::GetTempPath()) (
    "walter-install-" + [System.Guid]::NewGuid().ToString("N")
)
$createdTemporaryRoot = $false

try {
    if ([string]::IsNullOrWhiteSpace($BundlePath)) {
        Write-Status "Downloading W.A.L.T.E.R. bundle"
        New-Item -ItemType Directory -Path $temporaryRoot | Out-Null
        $createdTemporaryRoot = $true
        $archive = Join-Path $temporaryRoot "walter-cad-assistant-bundle.zip"
        $unpacked = Join-Path $temporaryRoot "unpacked"
        Invoke-WebRequest -Uri $BundleUrl -OutFile $archive
        Expand-Archive -Path $archive -DestinationPath $unpacked
        $bundleRoot = Find-BundleRoot $unpacked
    }
    else {
        $bundleRoot = Find-BundleRoot $BundlePath
    }

    $localData = $env:LOCALAPPDATA
    if ([string]::IsNullOrWhiteSpace($localData)) {
        $homeAppData = Join-Path $HOME "AppData"
        $localData = Join-Path $homeAppData "Local"
    }
    $appData = $env:APPDATA
    if ([string]::IsNullOrWhiteSpace($appData)) {
        $homeAppData = Join-Path $HOME "AppData"
        $appData = Join-Path $homeAppData "Roaming"
    }

    $installRoot = Join-Path $localData "walter-cad-assistant"
    $modRoot = Join-Path (Join-Path $appData "FreeCAD") "Mod"
    $addonTarget = Join-Path $modRoot "WalterBridge"
    $configRoot = Join-Path $appData "walter-cad"
    $venvRoot = Join-Path $installRoot ".venv"
    $venvScripts = Join-Path $venvRoot "Scripts"
    $mcpExecutable = Join-Path $venvScripts "walter-mcp.exe"
    $mcpPython = Join-Path $venvScripts "python.exe"

    Write-Status "Installing WalterBridge and walter-mcp"
    New-Item -ItemType Directory -Path $installRoot -Force | Out-Null
    New-Item -ItemType Directory -Path $modRoot -Force | Out-Null
    New-Item -ItemType Directory -Path $configRoot -Force | Out-Null
    if (Test-Path $installRoot) {
        Get-ChildItem -Path $installRoot -Force | Remove-Item -Recurse -Force
    }
    Get-ChildItem -Path $bundleRoot -Force |
        Copy-Item -Destination $installRoot -Recurse -Force
    foreach ($generated in ".git", ".venv", ".pytest_cache", ".ruff_cache") {
        $generatedPath = Join-Path $installRoot $generated
        if (Test-Path $generatedPath) {
            Remove-Item -Path $generatedPath -Recurse -Force
        }
    }

    $uv = Get-Command "uv.exe" -ErrorAction SilentlyContinue
    if ($null -ne $uv) {
        Write-Status "Creating walter-mcp environment with uv"
        & $uv.Source "sync" "--project" $installRoot
    }
    else {
        $python = Get-Command "python.exe" -ErrorAction SilentlyContinue
        if ($null -eq $python) {
            $python = Get-Command "py.exe" -ErrorAction SilentlyContinue
        }
        if ($null -eq $python) {
            throw "Neither uv, python.exe, nor py.exe is available."
        }
        Write-Status "Creating walter-mcp environment with Python venv"
        & $python.Source "-m" "venv" $venvRoot
        & $mcpPython "-m" "pip" "install" "--upgrade" "pip"
        & $mcpPython "-m" "pip" "install" $installRoot
    }

    if (Test-Path $addonTarget) {
        Remove-Item -Path $addonTarget -Recurse -Force
    }
    Copy-Item -Path (Join-Path $installRoot "walter_bridge") `
        -Destination $addonTarget -Recurse -Force

    $config = @{
        workspace_path = $installRoot
        mcp_command = $mcpExecutable
    }
    $configPath = Join-Path $configRoot "config.json"
    $config | ConvertTo-Json | Set-Content -Path $configPath -Encoding utf8

    Write-Host "OK: WalterBridge installed at $addonTarget" -ForegroundColor Green
    Write-Host "OK: walter-mcp installed at $mcpExecutable" -ForegroundColor Green
    Write-Host "OK: Restart FreeCAD, then open the W.A.L.T.E.R. workbench." -ForegroundColor Green
}
finally {
    if ($createdTemporaryRoot -and (Test-Path $temporaryRoot)) {
        Remove-Item -Path $temporaryRoot -Recurse -Force
    }
}
