Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $OutputEncoding
$RepoRoot = Split-Path -Parent $PSScriptRoot
$ConfigPath = Join-Path $RepoRoot '.geocraft-install.json'

function Find-Conda([string]$ExplicitConda = '') {
    $Candidates = New-Object System.Collections.Generic.List[string]
    if ($ExplicitConda) { $Candidates.Add($ExplicitConda) }
    if ($env:CONDA_EXE) { $Candidates.Add($env:CONDA_EXE) }
    foreach ($Name in @('conda.exe', 'conda.bat')) {
        $Command = Get-Command $Name -ErrorAction SilentlyContinue
        if ($Command) { $Candidates.Add($Command.Source) }
    }
    foreach ($Base in @($env:USERPROFILE, $env:LOCALAPPDATA, $env:ProgramData)) {
        if (-not $Base) { continue }
        foreach ($Distribution in @('miniforge3', 'Miniforge3', 'miniconda3', 'Miniconda3', 'anaconda3', 'Anaconda3', 'mambaforge')) {
            $Candidates.Add((Join-Path $Base "$Distribution\Scripts\conda.exe"))
            $Candidates.Add((Join-Path $Base "$Distribution\condabin\conda.bat"))
        }
    }
    foreach ($Candidate in $Candidates) {
        if (Test-Path -LiteralPath $Candidate -PathType Leaf) {
            return (Resolve-Path -LiteralPath $Candidate).Path
        }
    }
    throw 'Conda nicht gefunden. Bitte Miniforge (Just Me) installieren: https://conda-forge.org/download/  Danach Install_Conda.bat erneut starten. Alternativ scripts\install.ps1 -CondaExe "C:\Pfad\Scripts\conda.exe".'
}

function Invoke-Conda([string]$CondaPath, [string[]]$Arguments) {
    & $CondaPath @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Conda-Befehl fehlgeschlagen (Exit $LASTEXITCODE)." }
}

function Read-Installation {
    if (-not (Test-Path -LiteralPath $ConfigPath)) { return $null }
    $Config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($Config.repo_root -ne $RepoRoot) { return $null }
    if (-not (Test-Path -LiteralPath (Join-Path $Config.env_prefix 'python.exe'))) { return $null }
    return $Config
}
