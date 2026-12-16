# Build the portable SnapScale.exe (single file, no installer).
$ErrorActionPreference = "Stop"

python build_icon.py
if ($LASTEXITCODE -ne 0) { throw "build_icon.py failed" }

$icon = Join-Path $PSScriptRoot "assets\snapscale.ico"
$pyiArgs = @(
    "--noconfirm", "--clean", "--onefile", "--windowed",
    "--name", "SnapScale",
    "--icon", $icon,
    "--add-data", "assets/icons;assets/icons",
    "--add-data", "assets/snapscale.png;assets",
    "--add-data", "assets/snapscale.ico;assets"
)
# Bundle the sample photo (any extension) so the exe shows it on first run too.
$bird = Get-ChildItem (Join-Path $PSScriptRoot "assets") -Filter "Little bird color.*" -File | Select-Object -First 1
if ($bird) {
    $pyiArgs += @("--add-data", "assets/$($bird.Name);assets")
    Write-Host "Bundling sample image: $($bird.Name) ($([math]::Round($bird.Length / 1MB, 1)) MB)"
} else {
    Write-Host "No sample image found (assets/Little bird color.*) - exe will use the built-in demo."
}

python -m PyInstaller @pyiArgs snapscale_qt.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

Write-Host ""
Write-Host "Built: dist\SnapScale.exe"
Write-Host "Copy that one file anywhere and double-click to run."
