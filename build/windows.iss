; Gyroflow Auto — instalador Windows (Inno Setup). Gerado pelo GitHub Actions (build/windows_build.ps1).
#define AppVer GetEnv("GFA_VER")
#define Stage GetEnv("GFA_STAGE")

[Setup]
AppId={{6A1F4E2B-9C3D-4B7A-8E51-2D0C9F3A7B64}
AppName=Gyroflow Auto
AppVersion={#AppVer}
AppVerName=Gyroflow Auto {#AppVer}
AppPublisher=Paroneto
DefaultDirName={localappdata}\GyroflowAuto
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=GyroflowAuto-{#AppVer}-Windows-Instalador
SetupIconFile=..\arquivos\icone.ico
UninstallDisplayIcon={app}\icone.ico
UninstallDisplayName=Gyroflow Auto
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; Flags: checkedonce

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\Gyroflow Auto"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\painel.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\icone.ico"
Name: "{userdesktop}\Gyroflow Auto"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\painel.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\icone.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\painel.pyw"""; WorkingDir: "{app}"; Description: "Abrir o Gyroflow Auto agora"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -like '*GyroflowAuto*' } | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }"""; Flags: runhidden; RunOnceId: "ParaGyroflowAuto"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\bin"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\cache"

[Code]
// fecha o Gyroflow Auto antigo (painel e motor) antes de copiar os arquivos
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like ''*GyroflowAuto*'' -and $_.Name -like ''python*'' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"',
       '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;
