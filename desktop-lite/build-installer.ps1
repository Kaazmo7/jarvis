param(
    [string]$Python = "python",
    [string]$GoogleClientId = $env:JARVIS_LITE_GOOGLE_CLIENT_ID,
    [string]$GoogleClientSecret = $env:JARVIS_LITE_GOOGLE_CLIENT_SECRET
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$build = Join-Path $PSScriptRoot ".build"
$venv = Join-Path $build "venv"
$pythonExe = Join-Path $venv "Scripts/python.exe"

if (-not (Test-Path -LiteralPath $pythonExe)) {
    & $Python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Lite build environment." }
}

& $pythonExe -c "import sys, sysconfig; sys.exit(sysconfig.get_platform() != 'win-amd64')"
if ($LASTEXITCODE -ne 0) { throw "The Windows x64 installer requires an x64 Python installation." }

& $pythonExe -m pip install -r (Join-Path $root "lite/requirements.txt") -r (Join-Path $root "lite/requirements-voice.txt") "pyinstaller==6.21.0"
if ($LASTEXITCODE -ne 0) { throw "Could not install the Lite build dependencies." }

& $pythonExe (Join-Path $PSScriptRoot "stage-whisper.py") (Join-Path $build "whisper-base")
if ($LASTEXITCODE -ne 0) { throw "Could not stage the Whisper model." }

& $pythonExe (Join-Path $PSScriptRoot "stage-wake.py") (Join-Path $build "wake-models")
if ($LASTEXITCODE -ne 0) { throw "Could not stage the wake-word models." }

& $pythonExe (Join-Path $PSScriptRoot "stage-kokoro.py") (Join-Path $build "kokoro")
if ($LASTEXITCODE -ne 0) { throw "Could not stage the Kokoro voice." }

$static = Join-Path $root "lite/static"
$pluginPackages = Join-Path $root "lite/plugin_packages"
$pluginData = @(Get-ChildItem -LiteralPath $pluginPackages -Directory | ForEach-Object {
    $manifest = Join-Path $_.FullName "manifest.json"
    if (Test-Path -LiteralPath $manifest -PathType Leaf) {
        '--add-data'
        "$manifest;lite/plugin_packages/$($_.Name)"
    }
})
if ($GoogleClientId) {
    $GoogleClientId = $GoogleClientId.Trim()
    if ($GoogleClientId.Length -gt 240 -or $GoogleClientId -cnotmatch '^[A-Za-z0-9_-]+\.apps\.googleusercontent\.com$') {
        throw "Provide the client ID of a Google OAuth Desktop app."
    }
    $registration = @($GoogleClientId)
    if ($GoogleClientSecret) {
        $GoogleClientSecret = $GoogleClientSecret.Trim()
        if ($GoogleClientSecret.Length -gt 240 -or $GoogleClientSecret -cnotmatch '^[A-Za-z0-9_-]+$') {
            throw "Provide the client secret of the same Google OAuth Desktop app."
        }
        $registration += $GoogleClientSecret
    }
    $googleRegistration = Join-Path $build "app-client-id.txt"
    Set-Content -LiteralPath $googleRegistration -Encoding ascii -Value $registration
    $pluginData += @('--add-data', "$googleRegistration;lite/plugin_packages/google_workspace")
}
# --onedir: a one-file build unpacks itself to %TEMP% on every launch, which took about 21 s.
& $pythonExe -m PyInstaller --clean --noconfirm --onedir --name jarvis-lite-backend `
    --paths $root --distpath (Join-Path $build "sidecar") --workpath (Join-Path $build "work") `
    --specpath $build --add-data "$static;lite/static" @pluginData --collect-all keyring `
    --hidden-import uvicorn.loops.asyncio --hidden-import uvicorn.protocols.http.h11_impl `
    --hidden-import uvicorn.lifespan.on `
    --collect-all sounddevice --collect-all faster_whisper --collect-all ctranslate2 --collect-all onnxruntime --collect-all av `
    --collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer `
    --collect-all language_tags --collect-all csvw --collect-all segments `
    --copy-metadata huggingface-hub --exclude-module torch --exclude-module transformers `
    (Join-Path $PSScriptRoot "run-backend.py")
if ($LASTEXITCODE -ne 0) { throw "Could not freeze the Lite backend." }

Push-Location $PSScriptRoot
try {
    npm.cmd ci
    if ($LASTEXITCODE -ne 0) { throw "Could not install the Lite desktop build dependencies." }
    npx.cmd --no-install electron-builder --win --x64 --publish never
    if ($LASTEXITCODE -ne 0) { throw "Could not build the Windows installer." }
} finally {
    Pop-Location
}
