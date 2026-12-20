; FlowFPV (antigo Gyroflow Auto 3) — instalador Windows (Inno Setup). Gerado pelo GitHub Actions (build/windows_build3.ps1).
; Instala numa pasta própria; os dados ficam em %LOCALAPPDATA%\GyroflowAuto\v3 (a 2.x é desligada e migrada pelo próprio app).
#define AppVer GetEnv("GFA_VER")
#define Stage GetEnv("GFA_STAGE")

[Setup]
AppId={{B3E07C51-5F2A-4C8D-9A61-7E4D2B9C3F15}
AppName=FlowFPV
AppVersion={#AppVer}
AppVerName=FlowFPV {#AppVer}
AppPublisher=Paroneto
DefaultDirName={localappdata}\Programs\FlowFPV
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=FlowFPV-{#AppVer}-Windows-Instalador
SetupIconFile=..\arquivos\icone.ico
UninstallDisplayIcon={app}\icone.ico
UninstallDisplayName=FlowFPV
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; Flags: checkedonce

[InstallDelete]
Type: filesandordirs; Name: "{app}\app3"
; o app mudou de nome: os atalhos com o nome antigo saem e entram os novos
Type: files; Name: "{userprograms}\Gyroflow Auto.lnk"
Type: files; Name: "{userdesktop}\Gyroflow Auto.lnk"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\FlowFPV"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\icone.ico"; AppUserModelID: "Paroneto.GyroflowAuto"
Name: "{userdesktop}\FlowFPV"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\icone.ico"; AppUserModelID: "Paroneto.GyroflowAuto"; Tasks: desktopicon
; quem já tinha o atalho antigo na Área de Trabalho ganha o novo no lugar, mesmo sem marcar a opção de novo
Name: "{userdesktop}\FlowFPV"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\icone.ico"; AppUserModelID: "Paroneto.GyroflowAuto"; Check: TinhaAtalhoNaMesa

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; Description: "Abrir o FlowFPV agora"; Flags: postinstall nowait skipifsilent
; atualização de dentro do app (nucleo/atualizar.py chama com /SILENT /ATUALIZAR=1): abre o app novo no fim, sem perguntar
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; Flags: nowait; Check: Atualizando

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-CimInstance Win32_Process | Where-Object {{ $_.ProcessId -ne $PID -and ($_.CommandLine -like '*GyroflowAuto.pyw*' -or $_.CommandLine -like '*Gyroflow Auto\app3*' -or $_.CommandLine -like '*FlowFPV\app3*') } | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }"""; Flags: runhidden; RunOnceId: "ParaGyroflowAuto3"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
// fecha o app aberto antes de trocar os arquivos (a 2.x quem desliga é o próprio app novo,
// depois que ela terminar o vídeo que estiver estabilizando)
var
  AtalhoNaMesa: Boolean;

function Atualizando: Boolean;
begin
  Result := ExpandConstant('{param:ATUALIZAR|0}') = '1';
end;

function TinhaAtalhoNaMesa: Boolean;
begin
  Result := AtalhoNaMesa;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  AtalhoNaMesa := FileExists(ExpandConstant('{userdesktop}\Gyroflow Auto.lnk'));
  Exec('powershell.exe', '-NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and ($_.CommandLine -like ''*GyroflowAuto.pyw*'' -or $_.CommandLine -like ''*Gyroflow Auto\app3*'' -or $_.CommandLine -like ''*FlowFPV\app3*'') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"',
       '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;
