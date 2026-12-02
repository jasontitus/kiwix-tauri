# Exercise only the gate's control flow in one PowerShell process, not the toolchain or SDK.
param([Parameter(Mandatory)][string]$Fixture)
$ErrorActionPreference = 'Stop'
$Fixture = (Resolve-Path $Fixture).Path
Copy-Item (Join-Path $PSScriptRoot '../docs/windows-agent-tools/run-gate.ps1') $Fixture
# Keep the gate's machine-specific VS and toolchain setup off the test host.
New-Item (Join-Path $Fixture 'env.ps1') -ItemType File | Out-Null
$env:TEMP = $Fixture

function npm.cmd { $global:LASTEXITCODE = 0 }
function python { $global:LASTEXITCODE = 0 }
function cargo {
    Add-Content -LiteralPath (Join-Path $Fixture 'cargo-target.log') -Value $env:CARGO_TARGET_DIR
    $global:LASTEXITCODE = [int]($failure -eq 'build' -and $args -contains '--no-run')
}
function node {
    $global:LASTEXITCODE = 0
    if ($args -contains '--prepare') {
        $lib = Join-Path $args[-1] 'lib'
        New-Item -ItemType Directory -Force $lib | Out-Null
        $global:LASTEXITCODE = [int]($failure -eq 'prepare')
        return $lib
    }
    if ($args -contains '--stage-tests') { $global:LASTEXITCODE = [int]($failure -eq 'stage') }
}

foreach ($priorTarget in @($null, (Join-Path $Fixture 'caller target'))) {
    foreach ($prior in @($null, (Join-Path $Fixture 'caller sdk'))) {
        foreach ($failure in 'none', 'prepare', 'build', 'stage') {
            $env:CARGO_TARGET_DIR = $priorTarget
            $env:SHERPA_ONNX_LIB_DIR = $prior
            Remove-Item (Join-Path $Fixture 'cargo-target.log') -ErrorAction SilentlyContinue
            $threw = $false
            try { & (Join-Path $Fixture 'run-gate.ps1') -Source $Fixture -Logs (Join-Path $Fixture 'logs') }
            catch { if ($failure -ne 'prepare') { throw }; $threw = $true }
            if ($threw -ne ($failure -eq 'prepare') -or (!$threw -and $LASTEXITCODE -ne [int]($failure -ne 'none'))) {
                throw "Unexpected gate outcome ($failure)"
            }
            if ($failure -ne 'prepare') {
                $expected = if ($priorTarget) { $priorTarget } else { Join-Path $Fixture 'src-tauri\target' }
                $used = @(Get-Content -LiteralPath (Join-Path $Fixture 'cargo-target.log') | Select-Object -Unique)
                if ($used.Count -ne 1 -or $used[0] -cne $expected) {
                    throw "Gate did not honor the Cargo target ($failure): expected $expected, used $($used -join ', ')"
                }
            }
            if ($env:CARGO_TARGET_DIR -cne $priorTarget -or $env:SHERPA_ONNX_LIB_DIR -cne $prior -or
                (Get-ChildItem -LiteralPath $Fixture -Filter 'kiwix-speech-*')) {
                throw "Leaked temporary SDK or changed caller environment ($failure)"
            }
        }
    }
}
exit 0
