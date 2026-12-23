$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path .runtime/python.exe) -or (Test-Path .runtime/unpacking)) {
    Write-Output 'UNITRA_PYTHON'
    $url='https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only.tar.gz'
    curl.exe -fsSL --retry 3 $url -o python.tar.gz.part
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash python.tar.gz.part).Hash -ne 'b5bd28026facbca690b9bd546d98e638a1fa9351298de0896f0d31073c4e7a81') {throw 'Python download failed'}
    New-Item -ItemType Directory -Force .runtime | Out-Null
    New-Item -ItemType File -Force .runtime/unpacking | Out-Null
    tar.exe -xzf python.tar.gz.part -C .runtime --strip-components 1
    if ($LASTEXITCODE -ne 0) {throw 'Python extraction failed'}
    Remove-Item -LiteralPath '.runtime/unpacking','python.tar.gz.part'
}
Write-Output 'UNITRA_PACKAGES'
.runtime/python.exe -m pip install --only-binary=:all: -r requirements.txt
if ($LASTEXITCODE -ne 0) {throw 'Package installation failed'}
Write-Output 'UNITRA_MODELS'
& "$PSScriptRoot\models.ps1"
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    Write-Output 'UNITRA_NVIDIA'
    .runtime/python.exe -m pip install --only-binary=:all: nvidia-cublas-cu12==12.6.4.1 nvidia-cuda-runtime-cu12==12.6.77
    if ($LASTEXITCODE -ne 0) {Write-Warning 'CUDA unavailable. Using CPU.'}
}
.runtime/python.exe -m pip check
if ($LASTEXITCODE -ne 0) {throw 'Package check failed'}
New-Item -ItemType File -Force .runtime/installed | Out-Null
Write-Host 'Ready. Open run.bat.'
