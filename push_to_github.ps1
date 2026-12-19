# push_to_github.ps1 — 两个仓库一键推送
#
# 用法：
#     powershell -ExecutionPolicy Bypass -File push_to_github.ps1 -Teachlint <仓库地址> -Agents <fork地址>
#
# 例：
#     powershell -ExecutionPolicy Bypass -File push_to_github.ps1 `
#         -Teachlint git@github.com:<用户名>/teachlint.git `
#         -Agents   git@github.com:<用户名>/instructional_agents.git
#
# 不需要 token：走 SSH，密钥在 ~/.ssh/id_ed25519_github，
# ~/.ssh/config 里已配好 github.com 的 IdentityFile。
param(
    [string]$Teachlint = "",
    [string]$Agents = "",
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$agentsRoot = Join-Path (Split-Path -Parent $root) "instructional_agents"

function Push-Repo($path, $url, $branch, $label) {
    if (-not $url) { Write-Output "跳过 $label（未提供地址）"; return }
    Push-Location $path
    Write-Output "=== $label ==="
    # 幂等设 remote：有 origin 就改地址，没有就加
    $existing = @(git remote 2>$null)
    if ($existing -contains "origin") {
        git remote set-url origin $url
    } else {
        git remote add origin $url
    }
    git branch -M $branch 2>$null
    git push -u origin $branch 2>&1 | Select-Object -Last 6
    if ($LASTEXITCODE -ne 0) {
        Write-Output "!! $label 推送失败，检查 SSH 公钥是否已加到 GitHub 账号"
    } else {
        Write-Output "$label 推送成功 -> $url"
    }
    Pop-Location
}

# 先验一下 SSH 通不通，省得推到最后才发现公钥没加
Write-Output "=== SSH 连通性检查 ==="
$ErrorActionPreference = "Continue"      # ssh 的 stderr 不该终止脚本
$probe = (ssh -T -o BatchMode=yes -o ConnectTimeout=20 git@github.com 2>&1 | Out-String)
$ErrorActionPreference = "Stop"
if ($probe -match "successfully authenticated") {
    Write-Output "SSH 已认证：$probe"
} elseif ($probe -match "Permission denied") {
    Write-Output "!! SSH 公钥未生效。请先把公钥加到 GitHub → Settings → SSH and GPG keys"
    Write-Output "   公钥内容见下方，直接复制整行即可："
    Write-Output ""
    Get-Content "$env:USERPROFILE\.ssh\id_ed25519_github.pub" -Encoding UTF8
    Write-Output ""
    exit 1
} else {
    Write-Output "（探测输出：$probe）"
}

Push-Repo $root $Teachlint $Branch "teachlint（独立工具）"
Push-Repo $agentsRoot $Agents "feature/teachlint-audit-gate" "instructional_agents（上游 fork，质检关卡分支）"

Write-Output ""
Write-Output "完成。"
