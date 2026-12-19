# Extract only the Rust engine from a local, verified Aditor v0.4.11 setup file.
param(
    [string]$Installer = "$HOME\Downloads\Aditor-Setup-0.4.11.exe",
    [string]$SevenZip = "$env:ProgramFiles\7-Zip\7z.exe"
)
$ErrorActionPreference = 'Stop'
$setupHash = 'fe57677d24966a5f7a6919f80d7544ffbaba8e0114790132f6af49d70d543a41'
$engineHash = 'f773d7e61294d2fdbef7e3113f159fdd69784e5d83d1c70b60850304b5e9de24'
$runtime = Join-Path $PSScriptRoot '.runtime'
$target = Join-Path $runtime 'aditor.exe'
if (Test-Path -LiteralPath $target) {
    if ((Get-FileHash -LiteralPath $target).Hash -ne $engineHash) {
        throw "A different engine exists at $target. It was left in place."
    }
    Write-Output "Verified $target"
    return
}
if ((Get-FileHash -LiteralPath $Installer).Hash -ne $setupHash) {
    throw 'The installer does not match GitHub release v0.4.11.'
}
$stage = Join-Path $runtime ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $stage -Force | Out-Null
$archive = Join-Path $stage 'app-64.7z'
$binary = Join-Path $stage 'aditor.exe'
try {
    & $SevenZip e $Installer "-o$stage" '$PLUGINSDIR\app-64.7z'
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract Aditor package.' }
    & $SevenZip e $archive "-o$stage" 'resources\engine\aditor\aditor.exe'
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $binary).Hash -ne $engineHash) {
        throw 'Could not verify the extracted engine.'
    }
    [IO.File]::Move($binary, $target)
    Write-Output "Ready at $target"
} finally {
    foreach ($file in @($archive, $binary)) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    [IO.Directory]::Delete($stage)
}
