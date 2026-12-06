; Gyroflow Auto 3 — instalador Windows (Inno Setup). Gerado pelo GitHub Actions (build/windows_build3.ps1).
; Instala numa pasta própria; os dados ficam em %LOCALAPPDATA%\GyroflowAuto\v3 (a 2.x é desligada e migrada pelo próprio app).
#define AppVer GetEnv("GFA_VER")
#define Stage GetEnv("GFA_STAGE")

[Setup]
AppId={{B3E07C51-5F2A-4C8D-9A61-7E4D2B9C3F15}
AppName=Gyroflow Auto
AppVersion={#AppVer}
AppVerName=Gyroflow Auto {#AppVer}
AppPublisher=Paroneto
DefaultDirName={localappdata}\Programs\Gyroflow Auto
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
CloseApplications=no
RestartApplications=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; Flags: checkedonce

[InstallDelete]
Type: filesandordirs; Name: "{app}\app3"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\Gyroflow Auto"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\icone.ico"; AppUserModelID: "Paroneto.GyroflowAuto"
Name: "{userdesktop}\Gyroflow Auto"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\icone.ico"; AppUserModelID: "Paroneto.GyroflowAuto"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\GyroflowAuto.pyw"""; WorkingDir: "{app}"; Description: "Abrir o Gyroflow Auto agora"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -like '*GyroflowAuto.pyw*' -or $_.CommandLine -like '*Gyroflow Auto\app3*' } | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }"""; Flags: runhidden; RunOnceId: "ParaGyroflowAuto3"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
// fecha o Gyroflow Auto 3 aberto antes de trocar os arquivos (a 2.x quem desliga é o próprio app novo,
// depois que ela terminar o vídeo que estiver estabilizando)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like ''*GyroflowAuto.pyw*'' -or $_.CommandLine -like ''*Gyroflow Auto\app3*'' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"',
       '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;
