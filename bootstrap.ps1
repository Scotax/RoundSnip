# Use a clean extracted Full build as the local dependency source.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Full,
    [string]$LinksPack
)
$ErrorActionPreference = 'Stop'
$from = (Resolve-Path -LiteralPath $Full).Path
$root = (Resolve-Path -LiteralPath $PSScriptRoot).Path
if ($from -eq $root) { throw 'Choose a separate, extracted Full build.' }
$rows = @(Get-Content -LiteralPath (Join-Path $root 'dependencies.sha256'))
if ($rows.Count -ne 829) { throw 'Unexpected dependency list.' }
$pending = New-Object System.Collections.Generic.List[object]
foreach ($row in $rows) {
    if ($row -notmatch '^[a-f0-9]{64}  (runtime\\|tools\\ff(mpeg|probe)\.exe$|\.runtime\\aditor\.exe$|models\\yunet\.onnx$)') {
        throw 'Invalid manifest entry.'
    }
    $rel = $row.Substring(66)
    if ($rel.Contains('..') -or $rel.Contains(':') -or $rel.Contains('/')) { throw 'Invalid dependency path.' }
    $hash = $row.Substring(0,64)
    $out = Join-Path $root $rel
    $infile = Join-Path $from $rel
    $parent = [IO.Path]::GetDirectoryName($out)
    while ($parent -ne $root) {
        if ((Test-Path -LiteralPath $parent) -and ((Get-Item -Force -LiteralPath $parent).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Redirected destination $parent"
        }
        $parent = [IO.Path]::GetDirectoryName($parent)
    }
    if (Test-Path -LiteralPath $out) {
        if ((Get-FileHash -LiteralPath $out).Hash -ne $hash) { throw "A different file exists at $rel. Use a clean source folder." }
        continue
    }
    if ((Get-FileHash -LiteralPath $infile).Hash -ne $hash) { throw "Unrecognized dependency $rel" }
    $pending.Add(@($infile,$out,$hash))
}
foreach ($entry in $pending) {
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($entry[1])) | Out-Null
    [IO.File]::Copy($entry[0],$entry[1],$false)
    if ((Get-FileHash -LiteralPath $entry[1]).Hash -ne $entry[2]) { throw 'Dependency verification failed.' }
}
Push-Location -LiteralPath $root
try {
    $python = Join-Path $root 'runtime\python.exe'
    if ($LinksPack) {
        & $python -B -c "import os,sys,threading;sys.path.insert(0,os.getcwd());import extensions;from pathlib import Path;assert extensions.install(Path(sys.argv[1]),threading.Event())=='Links'" $LinksPack
        if ($LASTEXITCODE -ne 0) { throw 'Links pack check failed.' }
    }
    & $python -B dev_boot.py --check
    if ($LASTEXITCODE -ne 0) { throw 'RoundSnip source check failed.' }
    Write-Output "Dependency set verified. Copied $($pending.Count) files."
} finally {
    Pop-Location
}
