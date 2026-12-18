$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$git = Join-Path $env:TEMP 'stockguard-portablegit\extract\cmd\git.exe'

if (-not (Test-Path $git)) {
  $exe = Join-Path $env:TEMP 'stockguard-portablegit\PortableGit.exe'
  $out = Join-Path $env:TEMP 'stockguard-portablegit\extract'
  New-Item -ItemType Directory -Force $out | Out-Null
  if (Test-Path $exe) {
    $p = Start-Process -FilePath $exe -ArgumentList @('-o', "`"$out`"", '-y') -PassThru -Wait
    Write-Output ("extract_exit=" + $p.ExitCode)
  }
}
Write-Output ("git_available=" + (Test-Path $git))
if (-not (Test-Path $git)) { Write-Output 'RESULT=FAILED_NO_GIT'; exit 1 }
Write-Output ("git_version=" + (& $git --version))

Remove-Item 'winget_git.txt', 'gitstat.txt', 'smoke2.txt', 'npm_out.txt', 'npm_exit.txt' -ErrorAction SilentlyContinue

& $git init -b main 2>&1 | Write-Output
& $git config user.name 'viveknani1603-star'
& $git config user.email 'viveknani1603-star@users.noreply.github.com'
& $git config core.autocrlf false
& $git remote remove origin 2>$null
& $git remote add origin 'https://github.com/viveknani1603-star/stockgaurd-ai.git'
Write-Output ("remote=" + (& $git remote get-url origin))

& $git add -A 2>&1 | Write-Output
& $git check-ignore -q .env
Write-Output ("env_ignored=" + ($LASTEXITCODE -eq 0))
& $git check-ignore -q database/stockguard.db
Write-Output ("db_ignored=" + ($LASTEXITCODE -eq 0))
$staged = @(& $git status --porcelain)
Write-Output ("staged_count=" + $staged.Count)
$envLeak = $staged | Where-Object { $_ -match '\s\.env$' }
Write-Output ("env_staged=" + ([bool]$envLeak))

& $git commit -m 'StockGuard AI: phantom stock-out risk engine, FastAPI backend with Supabase auth and server-side roles, daily CSV ingestion pipeline with audits, dashboard with freshness tracking' 2>&1 | Write-Output
Write-Output ("commit_exit=" + $LASTEXITCODE)

$env:GIT_TERMINAL_PROMPT = '0'
$env:GIT_ASKPASS = 'echo'
& $git ls-remote origin 2>&1 | Select-Object -First 3 | Write-Output
Write-Output ("lsremote_exit=" + $LASTEXITCODE)
& $git push -u origin main 2>&1 | Select-Object -First 6 | Write-Output
Write-Output ("push_exit=" + $LASTEXITCODE)
Write-Output 'RESULT=DONE'
