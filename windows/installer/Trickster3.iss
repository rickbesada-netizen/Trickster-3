[Setup]
AppId={{A3B3E0C9-2F31-4D95-9B3A-000000000003}}
AppName=Trickster 3
AppVersion=3.0
AppPublisher=Trickster
DefaultDirName={autopf}\Trickster 3
DefaultGroupName=Trickster 3
OutputDir=Output
OutputBaseFilename=Trickster-3-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\app.ico
; tells Windows to forget the icons it remembers
ChangesAssociations=yes
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
UninstallDisplayIcon={app}\Trickster3.exe

[Files]
Source: "..\dist\Trickster3.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\app.ico"; DestDir: "{app}"; DestName: "Trickster3.ico"; Flags: ignoreversion

[Icons]
Name: "{group}\Trickster 3"; Filename: "{app}\Trickster3.exe"; IconFilename: "{app}\Trickster3.ico"; AppUserModelID: "Trickster.Trickster3"
Name: "{autodesktop}\Trickster 3"; Filename: "{app}\Trickster3.exe"; IconFilename: "{app}\Trickster3.ico"; AppUserModelID: "Trickster.Trickster3"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Run]
Filename: "{app}\Trickster3.exe"; Description: "Launch Trickster 3"; Flags: postinstall nowait skipifsilent
