param(
    # One or two sentences for the top of the release notes.
    [string]$WhatsNew = "",
    # Publish the installer already in dist/ instead of rebuilding it.
    [switch]$SkipBuild
)

# Builds Jarvis Lite and publishes the installer as a GitHub Release tagged
# lite-v<version> on this repository. The version comes from package.json.

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$repository = "Kaazmo7/jarvis"
$version = (Get-Content -LiteralPath (Join-Path $PSScriptRoot "package.json") -Raw | ConvertFrom-Json).version
$tag = "lite-v$version"

# Release only committed, pushed source so the tag matches what was built.
if (git -C $root status --porcelain) { throw "Commit your changes before releasing." }
git -C $root fetch --quiet origin
$commit = (git -C $root rev-parse HEAD).Trim()
if (-not (git -C $root branch -r --contains $commit)) { throw "Push this commit to GitHub before releasing." }
if (git -C $root ls-remote --tags origin "refs/tags/$tag") {
    throw "$tag already exists. Bump the version in desktop-lite/package.json first."
}

$installer = Join-Path $PSScriptRoot "dist/Jarvis Lite Setup $version.exe"
if (-not $SkipBuild -or -not (Test-Path -LiteralPath $installer)) {
    # The Google client ID and secret stay in the gitignored .build folder; only the installer carries them.
    $registration = Join-Path $PSScriptRoot ".build/app-client-id.txt"
    $google = @(if (Test-Path -LiteralPath $registration) { Get-Content -LiteralPath $registration }) + @($null, $null)
    & (Join-Path $PSScriptRoot "build-installer.ps1") -GoogleClientId $google[0] -GoogleClientSecret $google[1]
    if (-not (Test-Path -LiteralPath $installer)) { throw "The build did not produce $installer." }
}

$intro = if ($WhatsNew) { "$WhatsNew`n`n" } else { "" }
$notes = @"
$intro**Install (Windows 10 or 11, 64-bit)**

1. Download ``Jarvis.Lite.Setup.$version.exe`` below and run it. It isn't code-signed, so if Windows shows "Windows protected your PC", choose **More info**, then **Run anyway**.
2. Jarvis Lite opens with a setup guide. Create a free NVIDIA API key at https://build.nvidia.com/ and paste it where the guide says.
3. Turn on plugins under **Plugins**: Hey Jarvis (wake word), Voice, Computer Use, and Google Workspace. Google needs the owner to add your Google account as a test user first.

Updating: run the newer installer. Your chats and settings are kept.

Full guide: https://github.com/$repository/blob/$commit/docs/jarvis-lite.md#getting-started
"@
$notesFile = Join-Path ([IO.Path]::GetTempPath()) "jarvis-lite-release-notes.md"
Set-Content -LiteralPath $notesFile -Value $notes -Encoding utf8

# --latest=false keeps full Jarvis's newest release as the repository's "Latest".
gh release create $tag $installer --repo $repository --target $commit --title "Jarvis Lite $version" `
    --notes-file $notesFile --latest=false
if ($LASTEXITCODE -ne 0) { throw "GitHub could not create the release." }
Write-Host "Published https://github.com/$repository/releases/tag/$tag"
