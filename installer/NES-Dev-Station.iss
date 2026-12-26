; Inno Setup — простой установщик NES-Dev-Station для Windows.
;
; Как собрать:
;   1) python tools/build_exe.py            -> dist\NES-Dev-Station.exe
;   2) скомпилировать этот файл в Inno Setup (ISCC.exe) или:
;      iscc installer\NES-Dev-Station.iss   -> dist\NES-Dev-Station-Setup.exe
;
; Установка выполняется per-user (без прав администратора и UAC).

#define MyAppName "NES-Dev-Station"
#define MyAppVersion "0.4.0-alpha.1"
#define MyAppExeName "NES-Dev-Station.exe"

[Setup]
AppId={{A1B2C3D4-9E8F-4C7B-8A6D-5E4F3C2B1A0D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=NES-Dev-Station contributors
AppPublisherURL=https://github.com/NES-Dev-Station/NES-Dev-Station
AppSupportURL=https://github.com/NES-Dev-Station/NES-Dev-Station
AppUpdatesURL=https://github.com/NES-Dev-Station/NES-Dev-Station
DefaultDirName={localappdata}\Programs\NES-Dev-Station
DefaultGroupName=NES-Dev-Station
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=NES-Dev-Station-Setup
SetupIconFile=..\assets\icon_bmp.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить {#MyAppName}"; \
    Flags: nowait postinstall skipifsilent
