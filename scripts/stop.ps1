. "$PSScriptRoot\common.ps1"
$Config = Read-Installation
if (-not $Config) { Write-Host 'Keine Installation gefunden.'; exit 0 }
$CondaPath = Find-Conda $Config.conda_exe
Invoke-Conda $CondaPath @('run', '--no-capture-output', '--prefix', $Config.env_prefix, 'python', '-m', 'geocraft', 'stop', '--data-dir', (Join-Path $RepoRoot 'data'))
