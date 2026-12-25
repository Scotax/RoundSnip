[CmdletBinding()]
param([switch]$Quick)
$ErrorActionPreference = 'Stop'
$oldPlatform = $env:QT_QPA_PLATFORM
$oldPath = $env:PATH
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:PATH = "$PSScriptRoot\tools;$PSScriptRoot\.runtime;$env:SystemRoot\System32;$env:SystemRoot"
    $python = Join-Path $PSScriptRoot 'runtime\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Run bootstrap.ps1 with the extracted Full folder first.' }
    if ($Quick) {
        & $python -B -u -c "import sys,os;sys.path.insert(0,os.getcwd());import unittest;unittest.main(module=None)" -v test_v13 test_v12 test_youtube
    } else {
        if (-not (Test-Path -LiteralPath 'tools\yt-dlp.exe')) { throw 'The loopback download tests require the Links pack. See CONTRIBUTING.md.' }
        & $python -B -u dev_boot.py --test
    }
    if ($LASTEXITCODE -ne 0) { throw 'Some checks failed. See the test report.' }
} finally {
    $env:PATH = $oldPath
    $env:QT_QPA_PLATFORM = $oldPlatform
    Pop-Location
}
