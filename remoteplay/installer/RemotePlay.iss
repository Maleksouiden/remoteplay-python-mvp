#define MyAppName "RemotePlay"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "RemotePlay"
#define MyAppExeName "RemotePlay.exe"

[Setup]
AppId={{8F3C1B7A-6E24-4D91-9C55-2A7B0E4D91F2}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\RemotePlay
DefaultGroupName=RemotePlay
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=RemotePlay-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "..\dist\RemotePlay\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\RemotePlay"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\RemotePlay"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch RemotePlay"; Flags: nowait postinstall skipifsilent
