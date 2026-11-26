param(
    [string]$EnvironmentPrefix,
    [int]$Camera = 0,
    [string]$Video,
    [switch]$Manual,
    [string]$Events,
    [switch]$Headless,
    [switch]$Preview,
    [double]$MaxSeconds = 0,
    [string]$Model,
    [string]$Task,
    [string]$Calibration,
    [string]$Log,
    [double[]]$CubePosition,
    [string]$SceneConfig
)
$ErrorActionPreference = 'Stop'
if ($Preview -and $SceneConfig) { throw 'SceneConfig requires teaching mode, not hand preview.' }
if ($PSBoundParameters.ContainsKey('CubePosition')) {
    if ($Preview) { throw 'CubePosition requires teaching mode, not hand preview.' }
    if ($CubePosition.Count -ne 3) { throw 'CubePosition requires exactly three world-meter values: X,Y,Z.' }
    foreach ($coordinate in $CubePosition) {
        if ([double]::IsNaN($coordinate) -or [double]::IsInfinity($coordinate)) {
            throw 'CubePosition values must be finite.'
        }
    }
}
$sourceCount = [int]$PSBoundParameters.ContainsKey('Camera') + [int][bool]$Video + [int][bool]$Manual + [int][bool]$Events
if ($sourceCount -gt 1) { throw 'Choose only one source: -Camera, -Video, -Manual, or -Events.' }
if (-not $EnvironmentPrefix) {
    $localConfig = Join-Path $PSScriptRoot 'runtime.vision.local.json'
    if (Test-Path -LiteralPath $localConfig) {
        $EnvironmentPrefix = (Get-Content -LiteralPath $localConfig -Raw | ConvertFrom-Json).environment_prefix
        if ($EnvironmentPrefix -and -not [IO.Path]::IsPathRooted($EnvironmentPrefix)) {
            $EnvironmentPrefix = Join-Path (Split-Path -Parent $localConfig) $EnvironmentPrefix
        }
    } else {
        $EnvironmentPrefix = Join-Path $PSScriptRoot '.visionenv'
    }
}
$EnvironmentPrefix = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EnvironmentPrefix)
$pythonExe = Join-Path $EnvironmentPrefix 'python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw 'Create environment-vision.yml first, or pass -EnvironmentPrefix.'
}
# Resolve user-provided paths before changing to the project directory.
foreach ($pathName in @('Video', 'Events', 'Model', 'Task', 'Calibration', 'Log', 'SceneConfig')) {
    $pathValue = Get-Variable -Name $pathName -ValueOnly
    if ($pathValue) {
        Set-Variable -Name $pathName -Value ($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($pathValue))
    }
}
$previousPath = $env:PATH
$previousPythonPath = $env:PYTHONPATH
try {
    $env:PATH = "$EnvironmentPrefix;$EnvironmentPrefix\Library\bin;$EnvironmentPrefix\Scripts;$previousPath"
    $env:PYTHONPATH = Join-Path $PSScriptRoot 'src'
    Push-Location -LiteralPath $PSScriptRoot
    try {
        $command = if ($Preview) { 'hand-preview' } else { 'teach' }
        $teachingArgs = @('-m', 'mirrorbot', $command, '--max-seconds', $MaxSeconds.ToString([Globalization.CultureInfo]::InvariantCulture))
        if ($Events) { $teachingArgs += @('--events', $Events) }
        elseif ($Video) { $teachingArgs += @('--video', $Video) }
        elseif ($Manual) { $teachingArgs += '--manual' }
        else { $teachingArgs += @('--camera', "$Camera") }
        if ($Headless) { $teachingArgs += '--headless' }
        if ($SceneConfig) { $teachingArgs += @('--scene-config', $SceneConfig) }
        if ($PSBoundParameters.ContainsKey('CubePosition')) {
            $teachingArgs += '--cube-position'
            foreach ($coordinate in $CubePosition) {
                $teachingArgs += $coordinate.ToString([Globalization.CultureInfo]::InvariantCulture)
            }
        }
        foreach ($option in @(@('model', $Model), @('task', $Task), @('calibration', $Calibration), @('log', $Log))) {
            if ($option[1]) { $teachingArgs += @("--$($option[0])", $option[1]) }
        }
        & $pythonExe @teachingArgs
        $teachingExit = $LASTEXITCODE
    } finally { Pop-Location }
} finally {
    $env:PATH = $previousPath
    $env:PYTHONPATH = $previousPythonPath
}
exit $teachingExit
