# FlowFPV (antigo Gyroflow Auto 3) para Windows: monta a pasta do app (Python + pywebview + interface + ffmpeg + mp4_merge),
# testa o núcleo e a janela, e compila o instalador .exe. Roda no GitHub Actions (windows-latest).
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot
$Src = Join-Path $Root 'app3'
$Ver = ((Select-String -Path (Join-Path $Src 'nucleo\servidor.py') -Pattern '^VERSAO = "(.*)"').Matches[0].Groups[1].Value)
$Stage = Join-Path $env:RUNNER_TEMP 'gfa3_stage'
$Tmp = Join-Path $env:RUNNER_TEMP 'gfa3_tmp'
$Prova = Join-Path $Root 'dist\prova'
Remove-Item -Recurse -Force $Stage, $Tmp -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Stage, $Tmp, (Join-Path $Stage 'bin'), $Prova | Out-Null

Write-Host "interface"
Push-Location (Join-Path $Src 'interface')
npm ci --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw 'npm ci falhou' }
npm run build
if ($LASTEXITCODE -ne 0) { throw 'build da interface falhou' }
Pop-Location

Write-Host "Python"
$pbs = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16+20261110-x86_64-pc-windows-msvc-install_only.tar.gz'
Invoke-WebRequest $pbs -OutFile (Join-Path $Tmp 'py.tar.gz')
tar -xzf (Join-Path $Tmp 'py.tar.gz') -C $Stage
$py = Join-Path $Stage 'python\python.exe'
& $py -m pip install --quiet --no-warn-script-location --disable-pip-version-check "pywebview==6.2.1"
if ($LASTEXITCODE -ne 0) { throw 'pywebview não instalou' }
& $py -c "import webview, webview.dom, clr; print('pywebview', webview.__version__ if hasattr(webview, '__version__') else 'ok')"
if ($LASTEXITCODE -ne 0) { throw 'pywebview não importa' }
$L = Join-Path $Stage 'python\Lib'
'test', 'idlelib', 'ensurepip', 'lib2to3', 'pydoc_data', 'turtledemo' | ForEach-Object {
  Remove-Item -Recurse -Force (Join-Path $L $_) -ErrorAction SilentlyContinue }
Remove-Item -Recurse -Force (Join-Path $Stage 'python\include') -ErrorAction SilentlyContinue

Write-Host "ffmpeg / mp4_merge"
$ff = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-n9.1-latest-win64-gpl-9.1.zip'
Invoke-WebRequest $ff -OutFile (Join-Path $Tmp 'ff.zip')
Expand-Archive (Join-Path $Tmp 'ff.zip') -DestinationPath (Join-Path $Tmp 'ff') -Force
Get-ChildItem (Join-Path $Tmp 'ff') -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination (Join-Path $Stage 'bin') -Force
Invoke-WebRequest 'https://github.com/gyroflow/mp4-merge/releases/download/v0.1.11/mp4_merge-windows64.exe' -OutFile (Join-Path $Stage 'bin\mp4_merge.exe')

Write-Host "app $Ver"
$A = Join-Path $Stage 'app3'
New-Item -ItemType Directory -Force -Path (Join-Path $A 'interface') | Out-Null
Copy-Item (Join-Path $Src 'app.py'), (Join-Path $Src 'janela.py') $A
Copy-Item (Join-Path $Src 'nucleo') $A -Recurse
Copy-Item (Join-Path $Src 'interface\dist') (Join-Path $A 'interface') -Recurse
Copy-Item (Join-Path $Root 'arquivos\icone.ico') $Stage
Get-ChildItem $Stage -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force

# o app procura ffmpeg/ffprobe/mp4_merge em %LOCALAPPDATA%\GyroflowAuto\bin: o lançador copia de bin\ para lá
@'
import os, shutil, subprocess, sys
from pathlib import Path
R = Path(__file__).resolve().parent
dst = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "GyroflowAuto" / "bin"
dst.mkdir(parents=True, exist_ok=True)
for f in (R / "bin").glob("*.exe"):
    d = dst / f.name
    if not d.exists() or d.stat().st_size != f.stat().st_size or d.stat().st_mtime < f.stat().st_mtime:
        try:
            shutil.copy2(f, d)
        except OSError:
            pass
sys.argv[0] = str(R / "app3" / "app.py")
sys.path.insert(0, str(R / "app3"))
os.chdir(R / "app3")
import runpy
runpy.run_path(str(R / "app3" / "app.py"), run_name="__main__")
'@ | Set-Content -Encoding UTF8 (Join-Path $Stage 'GyroflowAuto.pyw')

Write-Host "teste: núcleo"
$env:GFA3_DADOS = Join-Path $Tmp 'dados'
$env:GFA3_CACHE = Join-Path $Tmp 'cache'
$pyw = Join-Path $Stage 'python\pythonw.exe'
& $py -c "import sys; sys.path.insert(0, r'$A'); import py_compile, glob; [py_compile.compile(f, doraise=True) for f in glob.glob(r'$A\**\*.py', recursive=True)]; from nucleo import plataforma as P; print('APP_DIR', P.APP_DIR)"
if ($LASTEXITCODE -ne 0) { throw 'código não compila' }
$srv = Start-Process $py -ArgumentList "`"$A\app.py`"", '--sem-janela' -PassThru -RedirectStandardOutput (Join-Path $Prova 'nucleo.txt') -RedirectStandardError (Join-Path $Prova 'nucleo_erro.txt')
$info = $null
for ($i = 0; $i -lt 40 -and -not $info; $i++) {
  Start-Sleep 1
  $f = Join-Path $env:GFA3_DADOS 'rodando.json'
  if (Test-Path $f) { $info = Get-Content $f -Raw | ConvertFrom-Json }
}
if (-not $info) { Get-Content (Join-Path $Prova 'nucleo_erro.txt'); throw 'o núcleo não ligou' }
$foto = Invoke-RestMethod "http://127.0.0.1:$($info.porta)/api/foto" -Headers @{ 'X-Chave' = $info.chave }
Write-Host "versão $($foto.versao) · plataforma $($foto.plataforma) · $($foto.projetos.Count) projeto(s)"
if ($foto.plataforma -ne 'windows') { throw 'plataforma errada' }
$html = Invoke-WebRequest "http://127.0.0.1:$($info.porta)/" -UseBasicParsing
if ($html.Content -notmatch '<div id="app">|<script') { throw 'a interface não veio' }
Stop-Process -Id $srv.Id -Force
Start-Sleep 2

Write-Host "teste: ffmpeg"
$env:LOCALAPPDATA_BAK = $env:LOCALAPPDATA
& (Join-Path $Stage 'bin\ffprobe.exe') -version | Select-Object -First 1

Write-Host "teste: janela"
Remove-Item (Join-Path $env:GFA3_DADOS 'rodando.json') -ErrorAction SilentlyContinue
$jan = Start-Process $pyw -ArgumentList "`"$Stage\GyroflowAuto.pyw`"" -PassThru
Start-Sleep 25
if ($jan.HasExited) { Get-Content (Join-Path $env:GFA3_DADOS 'historico.log') -ErrorAction SilentlyContinue; throw "a janela fechou sozinha (código $($jan.ExitCode))" }
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
[System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save((Join-Path $Prova 'janela.png'), [System.Drawing.Imaging.ImageFormat]::Png)
Get-Process | Where-Object { $_.MainWindowTitle } | Format-Table Id, ProcessName, MainWindowTitle -AutoSize | Out-String | Set-Content (Join-Path $Prova 'janelas.txt')
Get-Content (Join-Path $Prova 'janelas.txt')
if (-not (Get-Process | Where-Object { $_.MainWindowTitle -eq 'FlowFPV' })) { throw 'a janela "FlowFPV" não apareceu' }
Copy-Item (Join-Path $env:GFA3_DADOS 'historico.log') $Prova -ErrorAction SilentlyContinue
Stop-Process -Id $jan.Id -Force
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*gfa3_stage*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-ChildItem $Stage -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
Remove-Item Env:GFA3_DADOS, Env:GFA3_CACHE

Write-Host "instalador"
$env:GFA_VER = $Ver
$env:GFA_STAGE = $Stage
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { choco install innosetup -y --no-progress | Out-Null }
& $iscc (Join-Path $PSScriptRoot 'windows3.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup falhou' }

Write-Host "teste: instalar em silêncio"
$exe = Get-ChildItem (Join-Path $Root 'dist') -Filter '*.exe' | Select-Object -First 1
$p = Start-Process $exe.FullName -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru -Wait
if ($p.ExitCode -ne 0) { throw "instalador saiu com $($p.ExitCode)" }
$inst = Join-Path $env:LOCALAPPDATA 'Programs\FlowFPV'
if (-not (Test-Path (Join-Path $inst 'GyroflowAuto.pyw'))) { throw 'instalou no lugar errado' }
if (-not (Test-Path (Join-Path ([Environment]::GetFolderPath('Programs')) 'FlowFPV.lnk'))) { throw 'sem atalho no Menu Iniciar' }
Write-Host "instalado em $inst"

Write-Host "teste: atualizar por dentro do app"
& $py (Join-Path $PSScriptRoot 'windows_prova_atualizar.py') $exe.FullName $inst $Prova
$deu = $LASTEXITCODE
Start-Sleep 6
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
[System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save((Join-Path $Prova 'atualizado.png'), [System.Drawing.Imaging.ImageFormat]::Png)
if ($deu -ne 0) { Get-Content (Join-Path $env:LOCALAPPDATA 'GyroflowAuto\v3\historico.log') -Tail 30 -ErrorAction SilentlyContinue; throw 'a atualização por dentro do app falhou' }
if (-not (Get-Process | Where-Object { $_.MainWindowTitle -eq 'FlowFPV' })) { throw 'a janela não voltou depois de atualizar' }
Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*GyroflowAuto.pyw*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-ChildItem (Join-Path $Root 'dist')
