$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Get-ModelFile($repo,$folder,$file,$hash) {
    New-Item -ItemType Directory -Force $folder | Out-Null
    $path = Join-Path $folder $file
    if ((Test-Path $path) -and (!$hash -or (Get-FileHash $path).Hash -eq $hash)) {return}
    Write-Host "Downloading $path"
    curl.exe -fsSL --retry 3 "https://huggingface.co/$repo/$file" -o "$path.part"
    if ($LASTEXITCODE -ne 0) {throw "Download failed: $path"}
    if ($hash -and (Get-FileHash "$path.part").Hash -ne $hash) {throw "Checksum failed: $path"}
    Move-Item -LiteralPath "$path.part" -Destination $path -Force
}
$asr='Systran/faster-whisper-base/resolve/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66'
$mt='mydubber-org/m2m100-418M-ct2-int8/resolve/71ff251591f41fa743595db5577a144460d77296'
foreach ($file in 'config.json','tokenizer.json','vocabulary.txt') {Get-ModelFile $asr models/whisper/base $file}
Get-ModelFile $asr models/whisper/base model.bin d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9
foreach ($file in 'config.json','shared_vocabulary.json','LICENSE') {Get-ModelFile $mt models/game-mt $file}
Get-ModelFile $mt models/game-mt sentencepiece.bpe.model d8f7c76ed2a5e0822be39f0a4f95a55eb19c78f4593ce609e2edbc2aea4d380a
Get-ModelFile $mt models/game-mt model.bin 590e9c7e229e84de8affe7b15487660a286d3d76e44a4ca10e33099b198d9a76
$en='jiangzhuo9357/opus-mt-en-ru-ct2/resolve/66f1027eb3d27d8f85c9f0496d7e0b7829c07504'
foreach ($file in 'config.json','shared_vocabulary.json') {Get-ModelFile $en models/opus-en-ru $file}
Get-ModelFile $en models/opus-en-ru source.spm 16bebef1389a0b8ab452772c4e35b9e605e5713f8ac7baa71ca701394eaa086d
Get-ModelFile $en models/opus-en-ru target.spm 745998e51ba5b058e38b7ac7765c25c43ed5c1c39cc92b27163b9b2e323c9d7c
Get-ModelFile $en models/opus-en-ru model.bin f5ae1da30bcb61e877c549be8fb5a434193893eb97509ccd0b954465f9a8f80c
$rev='08e178d48790749d25932bbc082711ddcfdfbc4f'
$medium="models/whisper/models--Systran--faster-whisper-medium/snapshots/$rev"
$repo="Systran/faster-whisper-medium/resolve/$rev"
foreach ($file in 'config.json','tokenizer.json','vocabulary.txt') {Get-ModelFile $repo $medium $file}
Get-ModelFile $repo $medium model.bin 9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae
