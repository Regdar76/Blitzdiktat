; ============================================================================
; Blitzdiktat – Inno Setup Installer Script
; Voraussetzung: PyInstaller wurde bereits ausgeführt (dist\Blitzdiktat\ existiert)
;
; Erstellt: setup_blitzdiktat_<version>.exe
; ============================================================================

#define AppName      "Blitzdiktat"
#define AppVersion   "2.2.0"
#define AppPublisher "Thorben Meier"
#define AppURL       "https://github.com/Regdar76/Blitzdiktat"
#define AppExeName   "Blitzdiktat.exe"
#define DistDir      "dist\Blitzdiktat"

[Setup]
; --- Grundlegende Metadaten ---
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases

; --- Installationspfad ---
; Standardmäßig in Program Files; Admin-Rechte nicht zwingend erforderlich
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
AllowNoIcons=yes

; --- Installer-Ausgabe ---
OutputDir=C:\Github
OutputBaseFilename=Setup Blitzdiktat {#AppVersion}
SetupIconFile=resources\blitzdiktat.ico
Compression=lzma2/ultra64
SolidCompression=yes

; --- Windows-Anforderungen ---
MinVersion=10.0
; Alles (App, Whisper-Modell, LM Studio, Einstellungen) liegt im Benutzerprofil:
; keine Administrator-Abfrage nötig und keine Auswahl für den Anwender.
PrivilegesRequired=lowest

; --- Ablauf: keine Auswahl. Eine Seite "Bereit zur Installation" (sagt, was geladen
; wird und welche Bedingungen gelten), ein Klick auf "Installieren", Fortschrittsbalken,
; danach startet Blitzdiktat. Die Seite lässt sich nicht abschalten: Inno Setup zeigt
; sie trotz DisableReadyPage, wenn davor keine andere Seite zu sehen war.
WizardStyle=modern
ShowLanguageDialog=no
DisableWelcomePage=yes
DisableDirPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
DisableProgramGroupPage=yes

; --- Sonstiges ---
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} – KI-gestützte Spracheingabe für Windows

[Languages]
Name: "german";  MessagesFile: "compiler:Languages\German.isl"

[Messages]
; Es gibt keine Seite davor, also auch kein "Zurück".
german.ReadyLabel2a=Klicken Sie auf "Installieren", um mit der Installation zu beginnen.

; Die Aufgabe "localai" (lokale KI) steht in installer_lokale_ki.iss. Die
; Aufgabenseite wird übersprungen (siehe ShouldSkipPage); es gelten die Vorgaben.

[Files]
; Gesamten PyInstaller-Output einschließen
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

; Whisper-Small-Modell vorab einbündeln (in AppData des Nutzers ablegen)
Source: "dist\whisper_models\*"; DestDir: "{userappdata}\Blitzdiktat\whisper_models"; \
    Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
; Startmenü
Name: "{group}\{#AppName}";                    Filename: "{app}\{#AppExeName}"
Name: "{group}\{#AppName} deinstallieren";     Filename: "{uninstallexe}"

[Registry]
; Autostart: Blitzdiktat muss laufen, damit die Tastenkürzel funktionieren.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; \
    ValueType: string; ValueName: "{#AppName}"; \
    ValueData: """{app}\{#AppExeName}"""; \
    Flags: uninsdeletevalue; Check: WriteAutostart

; Kein [Run]-Eintrag für den Start von Blitzdiktat: [Run] läuft VOR ssPostInstall, also
; bevor LM Studio installiert und die Vorgabe für die lokale KI abgelegt ist. Die App
; startete dann ohne lokale KI. Gestartet wird sie deshalb am Ende von CurStepChanged
; in installer_lokale_ki.iss (StartApp, nicht bei /SILENT).

[UninstallRun]
; Laufende Instanz vor Deinstallation beenden (zusätzlich schon in CurUninstallStepChanged,
; bevor die lokale KI entfernt wird – [UninstallRun] läuft erst danach).
Filename: "taskkill.exe"; Parameters: "/f /im {#AppExeName}"; Flags: runhidden; RunOnceId: "KillBlitzdiktat"

[UninstallDelete]
; Nutzerdaten im AppData-Ordner NICHT löschen (API-Keys bleiben erhalten)
; Audioaufnahmen sind sensibel und werden immer entfernt — sie liegen unter
; %LOCALAPPDATA%\Blitzdiktat\Audioaufnahmen (nicht {userappdata}\recordings)
Type: filesandordirs; Name: "{localappdata}\Blitzdiktat\Audioaufnahmen"

; Lokale KI (LM Studio + Gemma 4 E2B): eigener Baustein mit Aufgabe, Downloads
; und Einrichtung. Muss vor dem [Code]-Abschnitt unten eingebunden werden.
#include "installer_lokale_ki.iss"

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppName}_is1';
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

var
  // War Blitzdiktat schon installiert? Dann ist dies ein Update.
  WasInstalled: Boolean;
  // Ältere Installation "für alle Benutzer" (bis 2.1.x, mit Administratorrechten: Eintrag
  // unter HKLM, Programm unter "Program Files"). Dieses Setup installiert nur noch für das
  // Benutzerkonto; Inno Setup sieht die alte Installation deshalb nicht von selbst.
  AllUsersInstalled: Boolean;
  // ... und es gibt daneben noch keine Installation für dieses Benutzerkonto.
  AllUsersOnly: Boolean;
  AllUsersDir, AllUsersVersion: String;
  // Gab es den Autostart-Eintrag schon vor diesem Setup?
  AutostartWasOn: Boolean;

// ── Autostart nur bei der ersten Installation eintragen ────────────────────
// Bei Updates bleibt die Wahl des Anwenders (Einstellungen → Windows-Start) erhalten.
// Sonderfall: Bisher gab es nur die Installation für alle Benutzer. Das Programm liegt
// jetzt in einem anderen Ordner – ein vorhandener Eintrag zeigte sonst weiter auf die alte
// Version. Er wird deshalb auf den neuen Ort umgeschrieben; ohne Eintrag bleibt es dabei.
function WriteAutostart(): Boolean;
begin
  Result := (not WasInstalled) or (AllUsersOnly and AutostartWasOn);
end;

// ── Keine Auswahlseiten: Aufgaben (lokale KI) gelten mit ihren Vorgaben ────
function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpSelectTasks);
end;

// ── Seite "Bereit zur Installation": sagen, was gleich passiert ─────────────
function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := 'Blitzdiktat {#AppVersion} wird für Ihr Benutzerkonto installiert' + NewLine +
            'und startet danach von selbst.' + NewLine + NewLine;
  if AllUsersInstalled then
    Result := Result + 'Die ältere Installation für alle Benutzer bleibt daneben bestehen.' + NewLine +
              'Entfernen: Windows-Einstellungen → Apps (Daten löschen? "Nein").' + NewLine + NewLine;
  Result := Result + LocalAiReadyText(Space, NewLine);
end;

// ── Ältere Installation für alle Benutzer suchen (32- und 64-Bit-Sicht) ─────
function FindAllUsersInstall(RootKey: Integer): Boolean;
begin
  Result := RegKeyExists(RootKey, UninstallKey);
  if Result then
  begin
    if not RegQueryStringValue(RootKey, UninstallKey, 'InstallLocation', AllUsersDir) then
      AllUsersDir := '';
    if not RegQueryStringValue(RootKey, UninstallKey, 'DisplayVersion', AllUsersVersion) then
      AllUsersVersion := '';
  end;
end;

// Die alte Installation lässt sich von hier aus nicht entfernen: Das braucht
// Administratorrechte, und ihre Deinstallation fragt mit Vorgabe "Ja", ob alle Daten
// gelöscht werden sollen. Deshalb nur hinweisen – der Anwender entscheidet.
// True = fortsetzen. Still (/SILENT, /VERYSILENT): ohne Rückfrage fortsetzen.
function ConfirmAllUsersInstall(): Boolean;
var
  Which, Text: String;
  ErrorCode: Integer;
begin
  Result := True;
  Which := 'Blitzdiktat';
  if AllUsersVersion <> '' then
    Which := Which + ' ' + AllUsersVersion;
  if AllUsersDir <> '' then
    Which := Which + ' (' + RemoveBackslashUnlessRoot(AllUsersDir) + ')';
  Log('Ältere Installation für alle Benutzer gefunden: ' + Which + '. Sie bleibt bestehen; ' +
      'dieses Setup wird als Update behandelt (lokale KI wird nicht von selbst geladen).');
  if WizardSilent() then
  begin
    Log('Stille Installation: wird ohne Rückfrage fortgesetzt.');
    exit;
  end;
  Text := 'Auf diesem Rechner ist ' + Which + ' für alle Benutzer installiert. ' +
          'Die neue Version wird nur noch für Ihr Benutzerkonto installiert und kann die ' +
          'ältere nicht selbst entfernen – dafür sind Administratorrechte nötig.' + #13#10#13#10 +
          'Empfohlen: zuerst die ältere Version entfernen (Windows-Einstellungen → Apps → ' +
          'Installierte Apps → Blitzdiktat → Deinstallieren) und dieses Setup danach erneut ' +
          'starten. Wichtig: Die Frage, ob alle Blitzdiktat-Daten gelöscht werden sollen, dabei ' +
          'mit "Nein" beantworten – sonst gehen Einstellungen und Transkriptionen verloren.' + #13#10#13#10 +
          'Wenn Sie trotzdem installieren, bleibt die ältere Version daneben bestehen ' +
          '(zweiter Eintrag unter "Apps", alte Verknüpfungen starten weiter die alte Version).';
  // (Die Liste der Beschriftungen darf nicht am Zeilenanfang stehen: Eine Zeile, die mit
  // einer eckigen Klammer beginnt, hält Inno Setup für einen Abschnitt.)
  if SuppressibleTaskDialogMsgBox(
       'Eine ältere Blitzdiktat-Installation für alle Benutzer ist vorhanden',
       Text, mbConfirmation,
       MB_OKCANCEL, ['Trotzdem installieren', 'Abbrechen und ältere Version zuerst entfernen'],
       0, IDOK) <> IDOK then
  begin
    Result := False;
    Log('Abgebrochen: Der Anwender entfernt zuerst die ältere Installation.');
    // Die Liste der installierten Apps gleich öffnen (schlägt das fehl, passiert nichts).
    ShellExec('open', 'ms-settings:appsfeatures', '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
  end;
end;

// ── Prüft ob eine ältere Version läuft und warnt den Nutzer ─────────────────
function InitializeSetup(): Boolean;
var
  ResultCode: Integer;
  UserInstalled: Boolean;
begin
  Result := True;
  UserInstalled := RegKeyExists(HKEY_CURRENT_USER, UninstallKey);
  AllUsersInstalled := FindAllUsersInstall(HKLM32);
  if (not AllUsersInstalled) and IsWin64 then
    AllUsersInstalled := FindAllUsersInstall(HKLM64);
  AllUsersOnly := AllUsersInstalled and (not UserInstalled);
  WasInstalled := UserInstalled or AllUsersInstalled;
  AutostartWasOn := RegValueExists(HKEY_CURRENT_USER, RunKey, '{#AppName}');
  if AllUsersInstalled then
    if not ConfirmAllUsersInstall() then
    begin
      Result := False;
      exit;
    end;
  // Laufende Instanz beenden falls vorhanden (erst jetzt: nicht, wenn abgebrochen wurde)
  Exec('taskkill.exe', '/f /im Blitzdiktat.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

// ── Update von der Installation für alle Benutzer: lokale KI nicht von selbst laden ──
// Inno Setup hält das für eine Neuinstallation (die Aufgabe "localai" wäre angehakt).
// Läuft vor InitializeWizard aus installer_lokale_ki.iss (Ereignisse mit Attribut zuerst).
<event('InitializeWizard')>
procedure SkipLocalAiOnAllUsersUpdate();
begin
  if AllUsersOnly then
    SkipLocalAi();
end;

// ── Deinstallation: Nutzer fragen ob alle App-Daten gelöscht werden sollen ──
// Es gibt zwei Datenorte:
//   {userappdata}\Blitzdiktat   – Einstellungen, Whisper-Modelle
//   {localappdata}\Blitzdiktat  – Transkriptionen, Protokoll-PDFs
//     (Audioaufnahmen darunter werden via [UninstallDelete] immer entfernt)
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  RoamingPath, LocalPath: String;
  Answer, ResultCode: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    // Zuerst Blitzdiktat beenden: Es soll LM Studio nicht neu starten, während es
    // entfernt wird. ([UninstallRun] läuft erst nach diesem Schritt.)
    Exec('taskkill.exe', '/f /im {#AppExeName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    // Lokale KI (LM Studio, Modelle) jetzt, solange die Merkdatei noch da ist.
    RemoveLocalAi();
  end;

  if CurUninstallStep = usPostUninstall then
  begin
    RoamingPath := ExpandConstant('{userappdata}\Blitzdiktat');
    LocalPath := ExpandConstant('{localappdata}\Blitzdiktat');
    // Stille Deinstallation: niemand kann antworten (eine Meldung bliebe stehen) –
    // die Daten bleiben.
    if UninstallSilent() then
      Log('Stille Deinstallation: Einstellungen und Daten bleiben erhalten.')
    else if DirExists(RoamingPath) or DirExists(LocalPath) then
    begin
      Answer := MsgBox(
        'Sollen alle Blitzdiktat-Daten ebenfalls gelöscht werden?' + #13#10 +
        '(Einstellungen, heruntergeladene Whisper-Modelle, Transkriptionen und Protokolle)' + #13#10#13#10 +
        'Pfade:' + #13#10 +
        RoamingPath + #13#10 +
        LocalPath,
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2   // Vorgabe "Nein": Enter löscht nichts
      );
      if Answer = IDYES then
      begin
        if DirExists(RoamingPath) then
          DelTree(RoamingPath, True, True, True);
        if DirExists(LocalPath) then
          DelTree(LocalPath, True, True, True);
      end;
    end;
  end;
end;
