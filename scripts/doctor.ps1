. "$PSScriptRoot\common.ps1"
$Config = Read-Installation
if (-not $Config) { throw 'Bitte zuerst Install_Conda.bat starten.' }
$CondaPath = Find-Conda $Config.conda_exe
Invoke-Conda $CondaPath @('run', '--no-capture-output', '--prefix', $Config.env_prefix, 'python', '-m', 'geocraft', 'doctor', '--data-dir', (Join-Path $RepoRoot 'data'))
