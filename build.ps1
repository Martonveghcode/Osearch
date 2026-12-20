param([string]$Python = "python")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $scripts = & $Python -c "import sysconfig; print(sysconfig.get_path('scripts'))"
    $licenses = & $Python -c "import importlib.metadata as m; d=m.distribution('uv'); print(next(d.locate_file(f).parent for f in d.files if f.name=='LICENSE-MIT'))"
    & $Python -m PyInstaller --noconfirm --onefile --windowed --noupx --name Fieldnote --icon static/mark.ico --add-data "static:static" --add-data "webui_host/*.py:webui_host" --add-data "webui_host/runtime.txt:webui_host" --add-data "$scripts/uv.exe:." --add-data "${licenses}:licenses/uv" --workpath work/build --distpath outputs app.py
    if ($LASTEXITCODE) {throw 'Build failed'}
    Get-FileHash outputs/Fieldnote.exe
} finally {
    Pop-Location
}
