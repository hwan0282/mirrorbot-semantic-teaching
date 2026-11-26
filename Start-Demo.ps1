param(
    [string]$EnvironmentPrefix,
    [int]$Repeat = 1,
    [switch]$Headless
)
$ErrorActionPreference = 'Stop'
if (-not $EnvironmentPrefix) {
    $localConfig = Join-Path $PSScriptRoot 'runtime.local.json'
    if (Test-Path -LiteralPath $localConfig) {
        $EnvironmentPrefix = (Get-Content -LiteralPath $localConfig -Raw | ConvertFrom-Json).environment_prefix
        if ($EnvironmentPrefix -and -not [IO.Path]::IsPathRooted($EnvironmentPrefix)) {
            $EnvironmentPrefix = Join-Path (Split-Path -Parent $localConfig) $EnvironmentPrefix
        }
    } else {
        $EnvironmentPrefix = Join-Path $PSScriptRoot '.simenv'
    }
}
# Set-Location does not necessarily update the process's .NET working directory.
$EnvironmentPrefix = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EnvironmentPrefix)
$pythonExe = Join-Path $EnvironmentPrefix 'python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw 'Create the conda environment in README first, or pass -EnvironmentPrefix.'
}
# Match the DLL search path supplied by conda activation, without changing the
# parent shell, registry or system-wide PATH.
$previousPath = $env:PATH
$previousPythonPath = $env:PYTHONPATH
try {
    $env:PATH = "$EnvironmentPrefix;$EnvironmentPrefix\Library\bin;$EnvironmentPrefix\Scripts;$previousPath"
    $env:PYTHONPATH = Join-Path $PSScriptRoot 'src'
    Push-Location -LiteralPath $PSScriptRoot
    try {
        $demoArgs = @('-m', 'mirrorbot', 'run-demo', '--repeat', "$Repeat")
        if (-not $Headless) { $demoArgs += @('--gui', '--hold-seconds', '15') }
        & $pythonExe @demoArgs
        $demoExit = $LASTEXITCODE
    } finally { Pop-Location }
} finally {
    $env:PATH = $previousPath
    $env:PYTHONPATH = $previousPythonPath
}
exit $demoExit
