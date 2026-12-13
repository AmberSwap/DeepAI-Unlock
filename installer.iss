#ifndef BuildDir
  #error BuildDir must point to the PyInstaller application directory
#endif

[Setup]
AppId={{34214E6B-6AF9-48CF-916A-038F16EAC854}
AppName=DeepAI Unlock
AppVersion=1.4.2
AppPublisher=DeepAI Unlock
DefaultDirName={localappdata}\Programs\DeepAI Unlock
DefaultGroupName=DeepAI Unlock
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=DeepAI-Unlock-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
CloseApplicationsFilter=DeepAI Unlock.exe
RestartApplications=no
SetupIconFile=unlock.ico
UninstallDisplayIcon={app}\versions\1.4.2\DeepAI Unlock.exe
VersionInfoVersion=1.4.2.0

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#BuildDir}\*"; DestDir: "{app}\versions\1.4.2"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\DeepAI Unlock"; Filename: "{app}\versions\1.4.2\DeepAI Unlock.exe"; AppUserModelID: "AmberSwap.DeepAIUnlock"
Name: "{autodesktop}\DeepAI Unlock"; Filename: "{app}\versions\1.4.2\DeepAI Unlock.exe"; AppUserModelID: "AmberSwap.DeepAIUnlock"; Tasks: desktopicon

[Run]
Filename: "{app}\versions\1.4.2\DeepAI Unlock.exe"; Description: "{cm:LaunchProgram,DeepAI Unlock}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\versions\1.4.2\DeepAI Unlock.exe"; Flags: nowait; Check: IsUpdate
[Code]
function IsUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:UPDATE|0}') = '1');
end;
function OwnedStartup(Value: String): Boolean;
var
  Exe, Root: String;
begin
  Root := ExpandConstant('{app}');
  Result := False;
  if (Copy(Value, 1, 1) <> '"') or (Copy(Value, Length(Value)-10, 11) <> '" --startup') then exit;
  Exe := Copy(Value, 2, Length(Value)-12);
  Result := (CompareText(Exe, Root + '\DeepAI Unlock.exe') = 0) or
    ((CompareText(Copy(Exe, 1, Length(Root + '\versions\')), Root + '\versions\') = 0) and
     (CompareText(ExtractFileName(Exe), 'DeepAI Unlock.exe') = 0) and
     (CompareText(ExtractFileDir(ExtractFileDir(Exe)), Root + '\versions') = 0));
end;

procedure CurStepChanged(Step: TSetupStep);
var
  Value, Root, Folder: String;
  Entry: TFindRec;
begin
  if Step <> ssPostInstall then exit;
  Root := ExpandConstant('{app}');
  if RegQueryStringValue(HKCU64, 'Software\Microsoft\Windows\CurrentVersion\Run', 'DeepAI Unlock', Value) then
    if OwnedStartup(Value) then
      RegWriteStringValue(HKCU64, 'Software\Microsoft\Windows\CurrentVersion\Run', 'DeepAI Unlock',
        '"' + Root + '\versions\1.4.2\DeepAI Unlock.exe" --startup');
  if FindFirst(Root + '\versions\*', Entry) then begin
    try
      repeat
        if (Entry.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0) and
           (Entry.Name <> '.') and (Entry.Name <> '..') and (Entry.Name <> '1.4.2') and
           (Length(Entry.Name) > 0) and (Entry.Name[1] >= '0') and (Entry.Name[1] <= '9') then begin
          Folder := Root + '\versions\' + Entry.Name;
          if not DelTree(Folder, True, True, True) then
            Log('Old version still contains locked files: ' + Folder);
        end;
      until not FindNext(Entry);
    finally
      FindClose(Entry);
    end;
  end;
  DeleteFile(Root + '\DeepAI Unlock.exe');
  if not DelTree(Root + '\_internal', True, True, True) then
    Log('Legacy runtime still contains locked files.');
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Value, Exe, Key: String;
begin
  if Step = usUninstall then begin
    Key := 'Software\Microsoft\Windows\CurrentVersion\Run';
    Exe := ExpandConstant('{app}\DeepAI Unlock.exe');
    if RegQueryStringValue(HKCU64, Key, 'DeepAI Unlock', Value) then
      if OwnedStartup(Value) then
        RegDeleteValue(HKCU64, Key, 'DeepAI Unlock');
  end;
end;
