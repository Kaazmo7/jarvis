param(
    # One or two sentences for the top of the release notes.
    [string]$WhatsNew = "",
    # Publish the installer already in dist/ instead of rebuilding it.
    [switch]$SkipBuild,
    # Publish even if the default or backup model doesn't answer right now.
    [switch]$SkipModelCheck
)

# Builds Jarvis Lite and publishes the installer as a GitHub Release tagged
# v<version> on the public releases repository, where installed copies look for
# updates. The source stays in this private repository. The version comes from
# package.json.

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$package = Get-Content -LiteralPath (Join-Path $PSScriptRoot "package.json") -Raw | ConvertFrom-Json
$version = $package.version
$repository = "$($package.build.publish.owner)/$($package.build.publish.repo)"
$tag = "v$version"

# Release only committed, pushed source so the release matches a known commit.
if (git -C $root status --porcelain) { throw "Commit your changes before releasing." }
git -C $root fetch --quiet origin
$commit = (git -C $root rev-parse HEAD).Trim()
if (-not (git -C $root branch -r --contains $commit)) { throw "Push this commit to GitHub before releasing." }
# Listing avoids gh's "release not found" stderr, which Windows PowerShell turns into a terminating error.
if (@(gh release list --repo $repository --limit 200 --json tagName --jq ".[].tagName") -contains $tag) { throw "$tag already exists on $repository. Bump the version in desktop-lite/package.json first." }

# A dead default would break every tester's first message, so check before building.
if (-not $SkipModelCheck) {
    $checker = Join-Path $PSScriptRoot ".build/venv/Scripts/python.exe"
    if (-not (Test-Path -LiteralPath $checker)) { $checker = Join-Path $root "backend/.venv/Scripts/python.exe" }
    & $checker (Join-Path $PSScriptRoot "check-models.py")
    if ($LASTEXITCODE -ne 0) {
        throw "The default or backup model didn't answer. Change DEFAULT_MODEL/FALLBACK_MODEL, or rerun with -SkipModelCheck."
    }
}

$dist = Join-Path $PSScriptRoot "dist"
$installer = Join-Path $dist "Jarvis-Lite-Setup-$version.exe"
# Installed copies read latest.yml to find the update, and the blockmap lets them download only what changed.
$assets = @($installer, "$installer.blockmap", (Join-Path $dist "latest.yml"))
if (-not $SkipBuild -or ($assets | Where-Object { -not (Test-Path -LiteralPath $_) })) {
    # The Google client ID and secret stay in the gitignored .build folder; only the installer carries them.
    $registration = Join-Path $PSScriptRoot ".build/app-client-id.txt"
    $google = @(if (Test-Path -LiteralPath $registration) { Get-Content -LiteralPath $registration }) + @($null, $null)
    & (Join-Path $PSScriptRoot "build-installer.ps1") -GoogleClientId $google[0] -GoogleClientSecret $google[1]
    foreach ($asset in $assets) {
        if (-not (Test-Path -LiteralPath $asset)) { throw "The build did not produce $asset." }
    }
}
if ((Get-Content -LiteralPath $assets[2] -Raw) -notmatch "(?m)^version: $([regex]::Escape($version))\s*$") {
    throw "dist/latest.yml does not describe $version. Rebuild without -SkipBuild."
}

$intro = if ($WhatsNew) { "$WhatsNew`n`n" } else { "" }
$notes = @"
$intro**Install (Windows 10 or 11, 64-bit)**

1. Download ``Jarvis-Lite-Setup-$version.exe`` below and run it. It isn't code-signed, so if Windows shows "Windows protected your PC", choose **More info**, then **Run anyway**.
2. Jarvis Lite opens with a setup guide. Create a free NVIDIA API key at https://build.nvidia.com/ and paste it where the guide says.
3. Turn on plugins under **Plugins**: Hey Jarvis (wake word), Voice, Computer Use, and Google Workspace. Google needs the owner to add your Google account as a test user first.

**Updating:** Jarvis Lite checks for new versions on its own and asks before downloading or restarting. Your chats and settings are kept. (Versions before 0.14.0 can't update themselves; install this one once by hand.)
"@
$notesFile = Join-Path ([IO.Path]::GetTempPath()) "jarvis-lite-release-notes.md"
Set-Content -LiteralPath $notesFile -Value $notes -Encoding utf8

# Installed copies update to whichever release GitHub marks Latest.
gh release create $tag @assets --repo $repository --title "Jarvis Lite $version" --notes-file $notesFile --latest
if ($LASTEXITCODE -ne 0) { throw "GitHub could not create the release." }
Write-Host "Published https://github.com/$repository/releases/tag/$tag (source commit $commit)"
