; Inno Setup: собирает установщик CryoBrowser-Setup-<версия>.exe из папки dist\CryoBrowser
; Версию можно передать так:  ISCC /DAppVer=1.5.1 windows\cryo.iss
#ifndef AppVer
  #define AppVer "1.5.1"
#endif
#define AppName "Браузер Крио"
[Setup]
AppId={{6B2F1A9E-52C4-4F3E-9A57-C41E0B0C7101}
AppName={#AppName}
AppVersion={#AppVer}
AppPublisher=Cryo Browser
DefaultDirName={autopf}\CryoBrowser
DefaultGroupName={#AppName}
OutputDir=..\dist
OutputBaseFilename=CryoBrowser-Setup-{#AppVer}
SetupIconFile=..\cryo_browser\icon.ico
UninstallDisplayIcon={app}\CryoBrowser.exe
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
[Tasks]
Name: "desktopicon"; Description: "Ярлык на рабочем столе"
[Files]
Source: "..\dist\CryoBrowser\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\CryoBrowser.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\CryoBrowser.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\CryoBrowser.exe"; Description: "Запустить Браузер Крио"; Flags: nowait postinstall skipifsilent
