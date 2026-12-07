; Installer for LoLQPop (Inno Setup 6). Built by tools/build_installer.py:
;   ISCC /DAppVersion=1.6.0 installer\lolqpop.iss
;
; Per-user install without admin rights (default %LOCALAPPDATA%\Programs\LoLQPop),
; so the built-in update function can replace LoLQPop.exe itself.
; Settings, log and certificates live in %APPDATA%\LoLQPop (created by the app).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F2C8B54-3D1E-4B7A-9C55-1A7E2F4D9B10}
AppName=LoLQPop
AppVersion={#AppVersion}
AppVerName=LoLQPop {#AppVersion}
AppPublisher=LoLQPop
AppPublisherURL=https://github.com/ChrisCermann/LoLQPop
AppSupportURL=https://github.com/ChrisCermann/LoLQPop/issues
PrivilegesRequired=lowest
DefaultDirName={autopf}\LoLQPop
DisableDirPage=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=LoLQPop-Setup
SetupIconFile=..\lolqpop\web\static\icons\icon.ico
UninstallDisplayIcon={app}\LoLQPop.exe
UninstallDisplayName=LoLQPop
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; a running LoLQPop (from anywhere) has to be closed first (NoMutex: only for local tests)
#ifndef NoMutex
AppMutex=Local\LoLQPop-single-instance
#endif

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Symbol auf dem Desktop"; GroupDescription: "Zusätzliche Symbole:"; Flags: unchecked

[Files]
Source: "..\dist\LoLQPop.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\LoLQPop"; Filename: "{app}\LoLQPop.exe"
Name: "{autodesktop}\LoLQPop"; Filename: "{app}\LoLQPop.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LoLQPop.exe"; Description: "LoLQPop jetzt starten"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; leftovers of the update function
Type: files; Name: "{app}\LoLQPop.old.exe"
Type: files; Name: "{app}\LoLQPop.update.exe"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Command, DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    { "Mit Windows starten" of this installation }
    if RegQueryStringValue(HKCU, RunKey, 'LoLQPop', Command) and
       (Pos(Lowercase(ExpandConstant('{app}')), Lowercase(Command)) > 0) then
      RegDeleteValue(HKCU, RunKey, 'LoLQPop');
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\LoLQPop');
    if DirExists(DataDir) and not UninstallSilent and
       (MsgBox('Auch die Einstellungen, das Log und die Zertifikate löschen?' + #13#10 + DataDir + #13#10#13#10 +
               'Bei „Nein“ bleiben sie erhalten und eine spätere Installation übernimmt sie.',
               mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES) then
      DelTree(DataDir, True, True, True);
  end;
end;
