param(
    [string]$CondaExe = '',
    [string]$EnvPrefix = '',
    [switch]$Update
)
. "$PSScriptRoot\common.ps1"
Set-Location -LiteralPath $RepoRoot
$CondaPath = Find-Conda $CondaExe
if (-not $EnvPrefix) {
    $Existing = Read-Installation
    if ($Existing) {
        $EnvPrefix = $Existing.env_prefix
    } else {
        $Hash = [System.Security.Cryptography.SHA256]::Create()
        try {
            $Bytes = [System.Text.Encoding]::UTF8.GetBytes($RepoRoot.ToLowerInvariant())
            $Suffix = ([BitConverter]::ToString($Hash.ComputeHash($Bytes))).Replace('-', '').Substring(0, 8).ToLowerInvariant()
        } finally { $Hash.Dispose() }
        $EnvPrefix = Join-Path $env:LOCALAPPDATA "GeoCraftStudio\env-$Suffix"
    }
}
$EnvPrefix = [System.IO.Path]::GetFullPath($EnvPrefix)
Write-Host ''
Write-Host 'GeoCraft Studio - Conda-Installation' -ForegroundColor Cyan
Write-Host "Projekt:   $RepoRoot"
Write-Host "Umgebung:  $EnvPrefix"
Write-Host "Conda:     $CondaPath"
Write-Host ''
$EnvironmentFile = Join-Path $RepoRoot 'environment.yml'
if (Test-Path -LiteralPath (Join-Path $EnvPrefix 'conda-meta')) {
    Invoke-Conda $CondaPath @('env', 'update', '--prefix', $EnvPrefix, '--file', $EnvironmentFile)
} else {
    # Older conda-env parsers do not accept --yes on env create.
    $PreviousAlwaysYes = $env:CONDA_ALWAYS_YES
    try {
        $env:CONDA_ALWAYS_YES = 'true'
        Invoke-Conda $CondaPath @('env', 'create', '--prefix', $EnvPrefix, '--file', $EnvironmentFile)
    } finally {
        $env:CONDA_ALWAYS_YES = $PreviousAlwaysYes
    }
}
# GIS dependencies come from conda-forge, pip only registers this local package.
Invoke-Conda $CondaPath @('run', '--no-capture-output', '--prefix', $EnvPrefix, 'python', '-m', 'pip', 'install', '--no-deps', '--no-build-isolation', '-e', $RepoRoot)
Invoke-Conda $CondaPath @('run', '--no-capture-output', '--prefix', $EnvPrefix, 'python', '-m', 'geocraft', 'doctor', '--data-dir', (Join-Path $RepoRoot 'data'))
$Record = @{
    conda_exe = $CondaPath
    env_prefix = $EnvPrefix
    repo_root = $RepoRoot
    installed_at = (Get-Date).ToString('o')
}
[System.IO.File]::WriteAllText($ConfigPath, ($Record | ConvertTo-Json), (New-Object System.Text.UTF8Encoding($false)))
Write-Host ''
Write-Host 'Installation abgeschlossen. Jetzt Start_Dashboard.bat doppelklicken.' -ForegroundColor Green
