# One-command Windows installer build (VISION.md Milestone AD; absorbs V item 2).
#
#   powershell -ExecutionPolicy Bypass -File desktop\build-installer.ps1 [-IncludeImageGen] [-SkipFrontend]
#
# Stages: build deps -> PyInstaller backend exe (full --collect-all set from
# docs/desktop.md) -> exe smoke test (must serve /health; pyotp/qrcode/etc. are
# imported at module load, so reaching uvicorn proves the bundle is sound) ->
# frontend static export -> electron-builder NSIS installer.
#
# torch/diffusers/transformers are EXCLUDED by default: image generation
# lazy-imports them (tools/image_gen.py) and answers with a friendly
# "not installed" message, and bundling torch multiplies installer size for a
# GPU-gated feature. Pass -IncludeImageGen to bundle them anyway.
param(
    [switch]$IncludeImageGen,
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "backend venv not found at $py" }

Write-Host "== 1/5 build deps =="
& $py -m pip install -q -r (Join-Path $root "backend\requirements-build.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "== 2/5 PyInstaller backend exe =="
$collect = @(
    "ctranslate2", "onnxruntime", "av", "litellm", "tiktoken_ext",
    "faster_whisper", "piper",
    "kokoro_onnx", "espeakng_loader", "phonemizer",     # Phase 21
    "language_tags", "csvw", "segments",                # phonemizer JSON data chain
    "sounddevice",                                      # Milestone E - PortAudio
    "keyring",                                          # Milestone AR - Win credential backend
    "winpty",                                           # Milestone BI - interactive ConPTY
    "radicale"                                         # Calendar CLI and dynamic plugins
)
$piArgs = @("--onefile", "--noconfirm", "--name", "jarvis-backend")
foreach ($c in $collect) { $piArgs += @("--collect-all", $c) }
if (-not $IncludeImageGen) {
    foreach ($m in @("torch", "diffusers", "transformers", "accelerate")) {
        $piArgs += @("--exclude-module", $m)
    }
}
# Milestone AQ (step 1) - stamp version + build date into the exe. Source of
# truth is desktop/package.json (electron-builder reads the same file); version.py
# reads the bundled build_info.json at runtime for /health + Settings About. The
# --add-data source path is relative to backend/ (the Push-Location CWD below).
$pkg = Get-Content (Join-Path $PSScriptRoot "package.json") -Raw | ConvertFrom-Json
$buildInfo = @{ version = $pkg.version; build_date = (Get-Date -Format "yyyy-MM-dd") } | ConvertTo-Json -Compress
# WriteAllText writes UTF-8 with NO BOM (Set-Content -Encoding utf8 on PS 5.1
# prepends a BOM, which version.py's json.loads chokes on). version.py also reads
# utf-8-sig now, so this is belt-and-suspenders.
[System.IO.File]::WriteAllText((Join-Path $root "backend\build_info.json"), $buildInfo)
$piArgs += @("--add-data", "build_info.json;.")
Write-Host "stamped version $($pkg.version) (build $(Get-Date -Format 'yyyy-MM-dd'))"
Push-Location (Join-Path $root "backend")
try {
    & $py -m PyInstaller @piArgs run_packaged.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
} finally { Pop-Location }

Write-Host "== 3/5 smoke test (frozen exe must serve /health) =="
$exe = Join-Path $root "backend\dist\jarvis-backend.exe"
& $exe --radicale --help | Out-Null
if ($LASTEXITCODE -ne 0) { throw "frozen calendar entry point failed" }
$smokePort = 18765
$env:APP_PORT = "$smokePort"
$env:JARVIS_HOME = $root
$proc = Start-Process -FilePath $exe -PassThru -WindowStyle Hidden
try {
    $ok = $false
    foreach ($i in 1..60) {
        Start-Sleep -Seconds 2
        if ($proc.HasExited) { throw "frozen exe exited early (code $($proc.ExitCode)) - a missing bundle dependency; check the console output" }
        try {
            $resp = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$smokePort/health" -TimeoutSec 2
            if ($resp.StatusCode -eq 200) { $ok = $true; break }
        } catch {}
    }
    if (-not $ok) { throw "frozen exe never served /health within 120s" }
    Write-Host "smoke test OK - /health responded"
} finally {
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    Remove-Item Env:APP_PORT -ErrorAction SilentlyContinue
    Remove-Item Env:JARVIS_HOME -ErrorAction SilentlyContinue
}

if (-not $SkipFrontend) {
    Write-Host "== 4/5 frontend static export =="
    Push-Location (Join-Path $root "frontend")
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "frontend build failed" }
    } finally { Pop-Location }
} else {
    Write-Host "== 4/5 skipped (reusing frontend/out) =="
}

Write-Host "== 5/5 electron-builder NSIS installer =="
Push-Location $PSScriptRoot
try {
    npx electron-builder
    if ($LASTEXITCODE -ne 0) { throw "electron-builder failed" }
} finally { Pop-Location }

$artifact = Get-ChildItem (Join-Path $PSScriptRoot "dist") -Filter "*.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
Write-Host ""
Write-Host "Installer built: $($artifact.FullName)"
Write-Host "Install flow: run it -> app launches -> autostart registers (Phase 13) -> login lands in the setup wizard (Milestone AC) while default credentials are active."
