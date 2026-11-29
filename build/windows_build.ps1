# Monta a pasta do app Windows (Python + ffmpeg + mp4_merge + código) e compila o instalador .exe.
# Roda no GitHub Actions (windows-latest, que já tem o Inno Setup).
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot          # raiz do pacote (tem arquivos/)
$Src = Join-Path $Root 'arquivos'
$Ver = (Get-Content (Join-Path $Src 'versao.txt') -Raw).Trim()
$Stage = Join-Path $env:RUNNER_TEMP 'gfa_stage'
$Tmp = Join-Path $env:RUNNER_TEMP 'gfa_tmp'
Remove-Item -Recurse -Force $Stage, $Tmp -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Stage, $Tmp, (Join-Path $Stage 'bin'), (Join-Path $Stage 'luts') | Out-Null

Write-Host "Python"
$pbs = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16+20261110-x86_64-pc-windows-msvc-install_only.tar.gz'
Invoke-WebRequest $pbs -OutFile (Join-Path $Tmp 'py.tar.gz')
tar -xzf (Join-Path $Tmp 'py.tar.gz') -C $Stage            # cria $Stage\python
$L = Join-Path $Stage 'python\Lib'
'test', 'idlelib', 'ensurepip', 'lib2to3', 'pydoc_data', 'turtledemo' | ForEach-Object {
  Remove-Item -Recurse -Force (Join-Path $L $_) -ErrorAction SilentlyContinue }
Remove-Item -Recurse -Force (Join-Path $Stage 'python\include') -ErrorAction SilentlyContinue
Get-ChildItem $Stage -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force

Write-Host "ffmpeg"
$ff = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-n9.1-latest-win64-gpl-9.1.zip'
Invoke-WebRequest $ff -OutFile (Join-Path $Tmp 'ff.zip')
Expand-Archive (Join-Path $Tmp 'ff.zip') -DestinationPath (Join-Path $Tmp 'ff') -Force
Get-ChildItem (Join-Path $Tmp 'ff') -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination (Join-Path $Stage 'bin') -Force

Write-Host "mp4_merge"
Invoke-WebRequest 'https://github.com/gyroflow/mp4-merge/releases/download/v0.1.11/mp4_merge-windows64.exe' -OutFile (Join-Path $Stage 'bin\mp4_merge.exe')

Write-Host "código $Ver"
Get-ChildItem $Src -File | Where-Object { $_.Extension -in '.py', '.pyw', '.ico', '.png', '.txt' } | Copy-Item -Destination $Stage -Force
Copy-Item (Join-Path $Src 'luts\*.cube') (Join-Path $Stage 'luts') -Force
New-Item -ItemType Directory -Force -Path (Join-Path $Stage 'tkdnd') | Out-Null
Copy-Item (Join-Path $Src 'tkdnd\win-x64') (Join-Path $Stage 'tkdnd') -Recurse -Force

Write-Host "teste rápido"
$py = Join-Path $Stage 'python\python.exe'
& $py -c "import tkinter, json, zipfile, ctypes, winreg; r = tkinter.Tk(); r.withdraw(); r.update(); r.destroy(); print('tk ok', tkinter.TkVersion)"
if ($LASTEXITCODE -ne 0) { throw 'Python/tkinter falhou' }
Push-Location $Stage
& $py -c "import py_compile, glob; [py_compile.compile(f, doraise=True) for f in glob.glob('*.py') + ['painel.pyw']]; import plataforma as P; print('APP_DIR', P.APP_DIR); print('tool', P.tool('ffprobe'), P.tool('mp4_merge'))"
if ($LASTEXITCODE -ne 0) { throw 'código não compila' }
Pop-Location
& (Join-Path $Stage 'bin\ffprobe.exe') -version | Select-Object -First 1
Remove-Item -Recurse -Force (Join-Path $Stage '__pycache__') -ErrorAction SilentlyContinue

Write-Host "instalador"
$env:GFA_VER = $Ver
$env:GFA_STAGE = $Stage
New-Item -ItemType Directory -Force -Path (Join-Path $Root 'dist') | Out-Null
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { choco install innosetup -y --no-progress | Out-Null }
& $iscc (Join-Path $PSScriptRoot 'windows.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup falhou' }
Get-ChildItem (Join-Path $Root 'dist')
