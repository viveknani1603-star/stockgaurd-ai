$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$git = Join-Path $env:TEMP 'stockguard-portablegit\extract\cmd\git.exe'
$log = Join-Path $root 'git_setup_out.txt'

$pushLine = ''
for ($i = 0; $i - 180; $i++) {
  if (Test-Path $log) { $t = Get-Content $log -Raw; if ($t -match 'push_exit=') { $pushLine = (($t -split "`r?`n") | Where-Object { $_ -match 'push_exit=' }); break } }
  Start-Sleep -Seconds 2
}
Write-Output ("push_status=" + $pushLine)
Write-Output ("log_tail_begin")
if (Test-Path $log) { Get-Content $log | Select-Object -Last 8 | Write-Output }
Write-Output ("log_tail_end")

# Drop setup helper files from the repository before/at the final push.
Remove-Item 'git_setup.ps1', 'git_finish.ps1', 'gitstat2.txt' -ErrorAction SilentlyContinue
& $git rm --cached 'git_setup.ps1' 2>$null | Out-Null
& $git rm --cached 'git_finish.ps1' 2>$null | Out-Null
$trackedOut = & $git ls-files 'git_setup_out.txt'
if ($trackedOut) { Remove-Item $log -ErrorAction SilentlyContinue; & $git rm --cached 'git_setup_out.txt' 2>$null | Out-Null }
& $git add -A 2>&1 | Out-Null
if ($pushLine -eq 'push_exit=0') {
  & $git commit -m 'Remove local git setup helper files from the repository' 2>&1 | Write-Output
} else {
  & $git commit --amend --no-edit 2>&1 | Write-Output
}
Write-Output ("commit2_exit=" + $LASTEXITCODE)

$env:GIT_TERMINAL_PROMPT = '0'
$env:GIT_ASKPASS = 'echo'
& $git push -u origin main 2>&1 | Select-Object -First 8 | Write-Output
Write-Output ("final_push_exit=" + $LASTEXITCODE)
Write-Output 'RESULT2=DONE'
