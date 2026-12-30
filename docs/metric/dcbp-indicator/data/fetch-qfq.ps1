$ErrorActionPreference = 'Stop'
$base = 'C:\BeatMercy\codes\github-code\StellarConvoyage\docs\metric\dcbp-indicator\data'
New-Item -ItemType Directory -Force -Path $base | Out-Null
$ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'
$targets = @(
  @{ code = 'sz002594'; name = 'byd' },
  @{ code = 'sh688126'; name = 'hgy' }
)
$chunks = @(
  @{ s = '2021-01-01'; e = '2022-12-31' },
  @{ s = '2023-01-01'; e = '2024-12-31' },
  @{ s = '2025-01-01'; e = '2026-12-29' }
)
foreach ($t in $targets) {
  $map = @{}
  foreach ($c in $chunks) {
    $url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=$($t.code),day,$($c.s),$($c.e),640,qfq"
    $raw = curl.exe -s --max-time 40 -A $ua $url
    if (-not $raw) { continue }
    $j = $raw | ConvertFrom-Json
    $node = $j.data.($t.code)
    $rows = $null
    if ($node.qfqday) { $rows = $node.qfqday } elseif ($node.day) { $rows = $node.day }
    if (-not $rows) { continue }
    foreach ($r in $rows) {
      $d = [string]$r[0]
      if (-not $map.ContainsKey($d)) { $map[$d] = $r }
    }
  }
  if ($map.Count -eq 0) { Write-Output ($t.code + ': no data'); continue }
  $dates = $map.Keys | Sort-Object
  $lines = New-Object System.Collections.Generic.List[string]
  $lines.Add('date,open,high,low,close,volume')
  foreach ($d in $dates) {
    $r = $map[$d]
    # tencent qfqday order: [date, open, close, high, low, volume]
    $lines.Add(("{0},{1},{2},{3},{4},{5}" -f $r[0], $r[1], $r[3], $r[4], $r[2], $r[5]))
  }
  $out = Join-Path $base ($t.name + '.csv')
  [System.IO.File]::WriteAllLines($out, $lines, (New-Object System.Text.UTF8Encoding($false)))
  Write-Output ("{0} -> rows={1}  range={2} ~ {3}" -f $t.code, $dates.Count, $dates[0], $dates[$dates.Count-1])
}
