# 把 out/*.md 批量导出成同名 PDF（无头 Edge）。
# 三个坑：
#   1. --print-to-pdf 必须是绝对路径，相对路径 Edge 会报 "系统找不到指定的路径"；
#   2. 不能用 $args —— 它是 PowerShell 的自动变量，赋值后行为不可控，
#      会让 Edge 把参数当成多个 target（报 "Multiple targets are not supported"）；
#   3. 每个 Edge 进程用独立的 --user-data-dir，否则共享目录会抢
#      plugin_browser_pipe_Default_ 命名管道并直接退出。
param(
    [string]$OutDir = "out",
    [string]$Edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$pairs = @(
    @{ md = "01_teachlint_8分钟Pre汇报稿.md";       pdf = "01_teachlint_8分钟Pre汇报稿.pdf" },
    @{ md = "demo_report_original.md";              pdf = "02_教学设计一致性审计报告_原始精修稿.pdf" },
    @{ md = "demo_report_degraded.md";              pdf = "03_教学设计一致性审计报告_AI裸生成版.pdf" },
    @{ md = "demo_report_fixed.md";                 pdf = "04_教学设计一致性审计报告_修复后.pdf" },
    @{ md = "demo_comparison.md";                   pdf = "05_before_after对照实验.pdf" },
    @{ md = "06_teachlint系统设计文档.md";          pdf = "06_teachlint系统设计文档.pdf" }
)

$fail = 0
foreach ($p in $pairs) {
    $md   = Join-Path $OutDir $p.md
    $pdf  = Join-Path $OutDir $p.pdf
    $html = Join-Path $OutDir ("_tmp_" + [IO.Path]::GetFileNameWithoutExtension($p.md) + ".html")
    if (-not (Test-Path $md)) { Write-Output "SKIP  (缺 md) $($p.md)"; continue }

    python md2html.py $md $html | Out-Null

    $udd  = Join-Path $env:TEMP ("edge_pdf_" + [Guid]::NewGuid().ToString("N"))
    $absHtml = (Resolve-Path $html).Path
    $absPdf  = [IO.Path]::GetFullPath((Join-Path (Get-Location).Path $pdf))
    # file:// URL 里的中文路径交给 [Uri] 做 UTF-8 百分号编码
    $url = ([Uri]$absHtml).AbsoluteUri

    $edgeArgs = @(
        "--headless", "--disable-gpu", "--no-sandbox", "--no-first-run",
        "--user-data-dir=$udd",
        "--no-pdf-header-footer",
        "--print-to-pdf=$absPdf",
        $url
    )
    $proc = Start-Process -FilePath $Edge -ArgumentList $edgeArgs -PassThru -NoNewWindow
    if (-not $proc.WaitForExit(60000)) { $proc.Kill(); Write-Output "TIMEOUT $($p.pdf)"; $fail++; continue }

    Start-Sleep -Milliseconds 300
    if (Test-Path $pdf) {
        $item = Get-Item $pdf
        $sz = $item.Length
        $t  = $item.LastWriteTime.ToString("HH:mm:ss")
        Write-Output ("OK    {0}  {1:N0} bytes  {2}" -f $p.pdf, $sz, $t)
    } else {
        Write-Output "FAIL  $($p.pdf)"
        $fail++
    }
    Remove-Item $html -Force -ErrorAction SilentlyContinue
    Remove-Item $udd -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Output ""
if ($fail -gt 0) { Write-Output "失败 $fail 份"; exit 1 } else { Write-Output "全部导出完成。" }
