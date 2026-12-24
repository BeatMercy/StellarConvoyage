param(
    [string]$Output = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root 'launcher\StellarConvoyage.cs'
if (-not (Test-Path $source)) { throw "Launcher source not found: $source" }
if (-not $Output) { $Output = Join-Path $root 'StellarConvoyage.exe' }

$candidates = @(
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'),
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
)
$csc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $csc) { throw 'csc.exe from .NET Framework not found.' }

Write-Host "Compiling launcher: $source" -ForegroundColor Cyan
& $csc /nologo /target:exe /optimize+ /codepage:65001 "/out:$Output" $source /reference:System.dll
if ($LASTEXITCODE -ne 0) { throw "csc failed with exit code $LASTEXITCODE" }
if (-not (Test-Path $Output)) { throw 'Build finished but output file is missing.' }

$item = Get-Item $Output
Write-Host ("Built {0} ({1:N0} bytes)" -f $item.FullName, $item.Length) -ForegroundColor Green
