. "$PSScriptRoot\common.ps1"
Set-Location -LiteralPath $RepoRoot
$Config = Read-Installation
if (-not $Config) {
    Write-Host 'Erster Start: Die Conda-Umgebung wird eingerichtet.' -ForegroundColor Cyan
    & "$PSScriptRoot\install.ps1"
    $Config = Read-Installation
    if (-not $Config) { throw 'Installation konnte nicht abgeschlossen werden.' }
}
$CondaPath = Find-Conda $Config.conda_exe
$env:PYTHONUTF8 = '1'
Write-Host 'Dashboard startet im Browser. Dieses Fenster bitte offen lassen.' -ForegroundColor Cyan
Invoke-Conda $CondaPath @('run', '--no-capture-output', '--prefix', $Config.env_prefix, 'python', '-m', 'geocraft', 'serve', '--open-browser', '--data-dir', (Join-Path $RepoRoot 'data'))
