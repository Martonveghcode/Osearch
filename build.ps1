param([string]$Python = "python")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & $Python -m PyInstaller --noconfirm --onefile --windowed --noupx --name Fieldnote --icon static/mark.ico --add-data "static:static" --workpath work/build --distpath outputs app.py
    if ($LASTEXITCODE) {throw 'Build failed'}
    Get-FileHash outputs/Fieldnote.exe
} finally {
    Pop-Location
}
