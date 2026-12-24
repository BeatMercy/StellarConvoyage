[CmdletBinding()]
param(
    [int]$Port = 6880,
    [switch]$NoSync,
    [switch]$NoBuild,
    [switch]$Browser,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = $null
foreach ($name in @('python', 'python3.11', 'python3')) {
    $candidate = Get-Command $name -ErrorAction SilentlyContinue
    if (-not $candidate) { continue }
    try {
        & $candidate.Source --version *> $null
        if ($LASTEXITCODE -eq 0) {
            $python = $candidate
            break
        }
    }
    catch {
        continue
    }
}
if (-not $python) {
    throw '未找到可用的 Python 3.10+。请安装 Python，或在 PATH 中提供 python / python3.11。'
}

$distEntry = Join-Path $root 'frontend\dist\index.html'
if (-not $NoBuild -and -not (Test-Path $distEntry)) {
    Write-Host '[1/2] 构建前端资源…' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'frontend')
    try {
        if (-not (Test-Path 'node_modules')) {
            $pnpm = Get-Command pnpm.cmd -ErrorAction SilentlyContinue
            $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
            if ($pnpm) {
                & $pnpm.Source install
            }
            elseif ($npm) {
                & $npm.Source install
            }
            else {
                throw '前端依赖未安装，且未找到 pnpm / npm。请安装 Node.js 18+ 后重试。'
            }
        }
        $pnpm = Get-Command pnpm.cmd -ErrorAction SilentlyContinue
        $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
        if ($pnpm) {
            & $pnpm.Source build
        }
        elseif ($npm) {
            & $npm.Source run build
        }
        else {
            throw '未找到 pnpm / npm，无法构建前端。'
        }
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host '[1/2] 前端资源已就绪，跳过构建。' -ForegroundColor DarkGray
}

Write-Host "[2/2] 启动 StellarConvoyage：http://127.0.0.1:$Port" -ForegroundColor Cyan
$env:PYTHONPATH = Join-Path $root 'backend'
$arguments = @('backend/run.py', '--port', "$Port")
if ($NoSync) { $arguments += '--no-sync' }
if ($Browser -and -not $NoBrowser) { $arguments += '--open' }

& $python.Source @arguments
