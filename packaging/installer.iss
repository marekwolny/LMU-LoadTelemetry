; Instalator bez uprawnien administratora. Budowanie: ISCC /DAppVersion=1.0.0 packaging\installer.iss
; Ten sam plik jest pobierany przez aplikacje i uruchamiany po cichu przy aktualizacji (lmu_update.py).
#ifndef AppVersion
  #error AppVersion is required
#endif
#define AppName "LMU LoadTelemetry"

[Setup]
AppId={{6E0A3C52-7B1D-4E57-9C41-2F4B7D8A9E10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=marekwolny
AppPublisherURL=https://github.com/marekwolny/LMU-LoadTelemetry
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=LMU-LoadTelemetry-Setup-{#AppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppName}.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
; na zamkniecie programu czekamy sami (nizej): nie wolno ubic trwajacego nagrywania
CloseApplications=no
SetupMutex=LMULoadTelemetrySetup

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "pl"; MessagesFile: "compiler:Languages\Polish.isl"

[CustomMessages]
en.StillRunning=LMU LoadTelemetry is still running. Close it (stop the recording first) and try again.
pl.StillRunning=LMU LoadTelemetry nadal działa. Zamknij program (najpierw zatrzymaj nagrywanie) i spróbuj ponownie.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppName}.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppName}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppName}.exe"; Parameters: "--updated"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
var
  Installed: Boolean;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Tries: Integer;
begin
  Result := '';
  Tries := 0;
  { po cichu do 60 s (program wlasnie sie zamyka), w oknie instalatora od razu komunikat }
  while CheckForMutexes('LMULoadTelemetry') do
  begin
    if (not WizardSilent) or (Tries >= 240) then
    begin
      Result := CustomMessage('StillRunning');
      Exit;
    end;
    Sleep(250);
    Tries := Tries + 1;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    Installed := True;
end;

{ Okno otwieramy po "Uruchom ponownie" (/RELAUNCH=1) oraz gdy ktos kliknal ikone w trakcie aktualizacji. }
procedure DeinitializeSetup();
var
  Marker, Exe, Param: String;
  Code: Integer;
begin
  Marker := ExpandConstant('{localappdata}\{#AppName}\updates\relaunch');
  if (ExpandConstant('{param:RELAUNCH|0}') <> '1') and not FileExists(Marker) then
    Exit;
  DeleteFile(Marker);
  try
    Exe := ExpandConstant('{app}\{#AppName}.exe');
  except
    Exe := ExpandConstant('{localappdata}\Programs\{#AppName}\{#AppName}.exe');
  end;
  if Installed then
    Param := '--updated'
  else
    Param := '--updated --update-failed';
  if FileExists(Exe) and not CheckForMutexes('LMULoadTelemetry') then
    Exec(Exe, Param, '', SW_SHOWNORMAL, ewNoWait, Code);
end;
