$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path .runtime/python.exe)) {
    if (!(Get-Command py -ErrorAction SilentlyContinue)) {
        throw 'Install Python Install Manager from python.org first.'
    }
    py install 3.12 --target .runtime
    if ($LASTEXITCODE -ne 0) {throw 'Python 3.12 installation failed. Check Python Install Manager.'}
}
.runtime/python.exe -m pip install --only-binary=:all: -r requirements.txt
if ($LASTEXITCODE -ne 0) {throw 'Package installation failed'}
& "$PSScriptRoot\models.ps1"
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    .runtime/python.exe -m pip install --only-binary=:all: nvidia-cublas-cu12==12.6.4.1 nvidia-cuda-runtime-cu12==12.6.77
    if ($LASTEXITCODE -ne 0) {Write-Warning 'CUDA unavailable. Using CPU.'}
}
.runtime/python.exe -m pip check
if ($LASTEXITCODE -ne 0) {throw 'Package check failed'}
Write-Host 'Ready. Open run.bat.'
