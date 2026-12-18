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
; let Windows' Restart Manager close Trickster 3 if it's still running
CloseApplications=force
RestartApplications=no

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

[Code]
// Trickster 3 can still be closing (or a second copy open) when the installer starts,
// and then Trickster3.exe can't be replaced ("DeleteFile failed; code 5. Access is
// denied."). Close it first and wait until the file is free.
function FileIsFree(const Path: String): Boolean;
var
  Tmp: String;
begin
  Result := True;
  if not FileExists(Path) then Exit;
  Tmp := Path + '.trickster-check';
  Result := RenameFile(Path, Tmp);
  if Result then RenameFile(Tmp, Path);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code, I: Integer;
  Exe: String;
begin
  Result := '';
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM Trickster3.exe /T /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exe := ExpandConstant('{app}\Trickster3.exe');
  for I := 1 to 30 do
  begin
    if FileIsFree(Exe) then Exit;
    Sleep(1000);
  end;
  Result := 'Trickster 3 is still running and could not be closed. Close it in Task Manager (Ctrl+Shift+Esc), then run the installer again.';
end;
