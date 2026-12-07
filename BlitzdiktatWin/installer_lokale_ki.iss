; ============================================================================
; Blitzdiktat – Installer-Baustein "Lokale KI"
;
; Wird von installer.iss eingebunden. Richtet auf Wunsch die Textverarbeitung
; ohne Internet ein:
;   1. LM Studio herunterladen (offizielle Adresse des Herstellers) und
;      still installieren – nur wenn es noch nicht installiert ist.
;   2. Das Sprachmodell Gemma 4 E2B von Hugging Face herunterladen und in den
;      Modellordner von LM Studio legen – nur wenn es dort noch fehlt.
;   3. Eine kleine Vorgabe-Datei ablegen; Blitzdiktat stellt sich damit beim
;      nächsten Start auf "Eigener Server" mit diesem Modell um und startet
;      den Server von LM Studio künftig selbst.
;
; Beide Downloads sind auf eine feste Version festgelegt und werden über ihre
; SHA-256-Prüfsumme geprüft. Beides wird NICHT mit dem Installer ausgeliefert:
; zusammen wären es über 4 GB (GitHub erlaubt 2 GB je Datei), und LM Studio
; darf nur vom Hersteller verteilt werden.
;
; Geladen wird VOR dem Kopieren der Programmdateien (PrepareToInstall), mit
; eigener Fortschrittsanzeige. Scheitert ein Download (kein Netz, Adresse nicht
; erreichbar, abgebrochen), wird Blitzdiktat trotzdem installiert – ohne
; Meldung; die App holt die Einrichtung der lokalen KI beim Start nach. Die
; Installation von Blitzdiktat selbst hängt nie an einem Download.
;
; Neue LM-Studio-Version eintragen:  winget show --id ElementLabs.LMStudio -e
; (liefert Adresse und Prüfsumme), Größe in Bytes aus dem Download.
; ============================================================================

#define LMStudioVersion "0.4.29-2"
; Adressen sind für den Installer-Test (tools\installertest) überschreibbar.
#ifndef LMStudioUrl
  #define LMStudioUrl   "https://installers.lmstudio.ai/win32/x64/" + LMStudioVersion + "/LM-Studio-" + LMStudioVersion + "-x64.exe"
#endif
#define LMStudioSha256  "969dc4f02f44b215fc68e3ba71f6832359b688e71fd7b0c02d863fbb536c9647"
#define LMStudioBytes   "654595456"
#define LMSetupName     "LM-Studio-Setup.exe"

; Gemma 4 E2B (Apache-2.0), 4-Bit-Fassung von lmstudio-community, fester Stand
#define GemmaFile       "gemma-4-E2B-it-Q4_K_M.gguf"
#ifndef GemmaUrl
  #define GemmaUrl      "https://huggingface.co/lmstudio-community/gemma-4-E2B-it-GGUF/resolve/eed445ccfb8aef2e279df1a97e133baf06e443b4/" + GemmaFile
#endif
#define GemmaSha256     "71e6e8cb64a76da1a734fb8f6ba389d2784950d9902f5e87244fca0a15190c94"
#define GemmaBytes      "3427880384"
; Name, unter dem LM Studio dieses Modell anbietet
#define GemmaModelId    "gemma-4-e2b-it"

; Zielordner – für den Installer-Test (tools\installertest) überschreibbar
#ifndef ModelDir
  #define ModelDir   "{%USERPROFILE}\.lmstudio\models\lmstudio-community\gemma-4-E2B-it-GGUF"
#endif
#ifndef MarkerDir
  #define MarkerDir  "{userappdata}\Blitzdiktat"
#endif
; Muss für den nicht erhöhten Benutzer lesbar sein ({tmp} ist es nicht).
#define LMSetupDir   "{app}\Setup-Dateien"
; Freier Platz, ab dem die lokale KI mit eingerichtet wird – je nachdem, was noch fehlt
; (Höchststand plus 3 GB Reserve; fehlt nichts, gibt es keine Schwelle):
;   beides           Downloads im Temp-Ordner (4,1), deren Kopien (4,1) und Blitzdiktat
;                    selbst (1,8) liegen kurz nebeneinander: rund 10 GB.
;   nur das Modell   Download (3,4), Kopie (3,4), Blitzdiktat (1,8): rund 8,7 GB.
;   nur LM Studio    Download (0,65), Kopie (0,65), LM Studio (2,2), Blitzdiktat (1,8): rund 5,3 GB.
#define LocalAiMinFreeGB "13"
#define LocalAiMinFreeGemmaGB "12"
#define LocalAiMinFreeLMStudioGB "9"
; Arbeitsspeicher in MB, ab dem das Setup das Sprachmodell lädt: 9,7 GB – so viel verlangt
; auch die App für Gemma 4 E2B ohne Grafikkarte (model_catalog.py: ram_gb + RAM_RESERVE_GB;
; ein Test vergleicht beide Werte). Darunter lüde das Setup 3,4 GB für ein Modell, das die
; App selbst nie laden würde. Ist das Modell schon da, gilt die Schwelle nicht.
#define LocalAiMinRamMB "9933"

[Tasks]
Name: "localai"; \
    Description: "LM Studio und das Sprachmodell Gemma 4 E2B herunterladen und einrichten (Download ca. 4,1 GB). Es gelten die Bedingungen von LM Studio (lmstudio.ai/terms) und die Lizenz von Gemma (Apache 2.0)."; \
    GroupDescription: "Lokale KI – Textverarbeitung ohne Internet und ohne OpenAI-Schlüssel:"; \
    Flags: checkedonce

[Files]
; Beide Dateien lädt der [Code]-Teil vorher nach {tmp} (siehe DownloadLocalAi).
; Fehlt eine, weil der Download nicht gelang, entfällt der Eintrag einfach.
Source: "{tmp}\{#LMSetupName}"; DestDir: "{#LMSetupDir}"; ExternalSize: {#LMStudioBytes}; \
    Flags: external skipifsourcedoesntexist ignoreversion; Tasks: localai; Check: NeedLMStudio

Source: "{tmp}\{#GemmaFile}"; DestDir: "{#ModelDir}"; ExternalSize: {#GemmaBytes}; \
    Flags: external skipifsourcedoesntexist ignoreversion uninsneveruninstall; Tasks: localai; Check: NeedGemma

[Code]
type
  // MEMORYSTATUSEX (für GlobalMemoryStatusEx)
  TLocalAiMemoryStatus = record
    dwLength: DWORD;
    dwMemoryLoad: DWORD;
    ullTotalPhys: Int64;
    ullAvailPhys: Int64;
    ullTotalPageFile: Int64;
    ullAvailPageFile: Int64;
    ullTotalVirtual: Int64;
    ullAvailVirtual: Int64;
    ullAvailExtendedVirtual: Int64;
  end;

var
  LocalAiPage: TDownloadWizardPage;
  LMStudioTestDone: Boolean;
  // Was schon vor diesem Setup da war – nur was das Setup selbst installiert,
  // wird bei der Deinstallation wieder entfernt.
  LMStudioPreExisting: Boolean;
  GemmaPreExisting: Boolean;
  // Gab es den Datenordner von LM Studio (.lmstudio: Modelle, Chats) schon vorher?
  // Dann gehört er dem Anwender und wird nie gelöscht – auch wenn das Programm
  // an einem unüblichen Ort lag und deshalb als "nicht installiert" erkannt wurde.
  LMStudioDataPreExisting: Boolean;
  // Die lokale KI wurde abgewählt, weil zu wenig Platz frei ist (LocalAiNeedGB wären nötig)
  // oder weil der Arbeitsspeicher für das Sprachmodell nicht reicht.
  LocalAiNoSpace: Boolean;
  LocalAiNeedGB: Integer;
  LocalAiNoRam: Boolean;
  // Die lokale KI wird in diesem Lauf nicht eingerichtet (zu wenig Platz oder
  // Arbeitsspeicher, Update von der Installation für alle Benutzer). Gilt zusätzlich zur
  // abgewählten Aufgabe "localai": Es wird auch dann nichts geladen, wenn die Abwahl
  // einmal nicht greifen sollte.
  LocalAiSkipped: Boolean;

function LocalAiGlobalMemoryStatusEx(var Buffer: TLocalAiMemoryStatus): BOOL;
  external 'GlobalMemoryStatusEx@kernel32.dll stdcall delayload';

// ── Ist LM Studio schon installiert? ────────────────────────────────────────
// Dieselben Orte wie in der App (services\local_server.py: _program_dirs und
// _APP_LOCATIONS) – ein Test vergleicht beide Listen. Sonst installierte das Setup ein
// zweites LM Studio neben eines, das die App längst kennt. "*" = jeder Unterordner.
function AppExists(const Base, Folder, Exe: String): Boolean;
var
  FindRec: TFindRec;
begin
  Result := False;
  if Folder <> '*' then
  begin
    Result := FileExists(Base + '\' + Folder + '\' + Exe);
    exit;
  end;
  if FindFirst(Base + '\*', FindRec) then
  try
    repeat
      if ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0)
         and (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        Result := FileExists(Base + '\' + FindRec.Name + '\' + Exe);
    until Result or (not FindNext(FindRec));
  finally
    FindClose(FindRec);
  end;
end;

function LMStudioIn(const Base: String): Boolean;
begin
  Result := AppExists(Base, 'LM Studio', 'LM Studio.exe')
         or AppExists(Base, 'LM-Studio', 'LM Studio.exe')
         or AppExists(Base, 'LMStudio', 'LM Studio.exe')
         or AppExists(Base, 'Bionic', 'Bionic.exe')
         or AppExists(Base, '*', 'LM Studio.exe');
end;

function LMStudioInstalled(): Boolean;
begin
#ifdef LokaleKiTest
  // Im Installer-Test wird LM Studio nur heruntergeladen, nicht installiert.
  Result := LMStudioTestDone;
#else
  Result := LMStudioIn(ExpandConstant('{localappdata}\Programs'))
         or LMStudioIn(ExpandConstant('{commonpf32}'));
  if (not Result) and IsWin64 then
    Result := LMStudioIn(ExpandConstant('{commonpf64}'));
#endif
end;

// ── Liegt das Modell vollständig im Modellordner? ───────────────────────────
function GemmaModelPresent(): Boolean;
var
  Size: Int64;
begin
  Result := FileSize64(ExpandConstant('{#ModelDir}\{#GemmaFile}'), Size)
            and (Size = {#GemmaBytes});
end;

function NeedLMStudio(): Boolean;
begin
  Result := not LMStudioInstalled();
end;

function NeedGemma(): Boolean;
begin
  Result := not GemmaModelPresent();
end;

// ── Lokale KI in diesem Lauf weglassen / ist sie vorgesehen? ────────────────
procedure SkipLocalAi();
begin
  LocalAiSkipped := True;
  WizardSelectTasks('!localai');
end;

function LocalAiSelected(): Boolean;
begin
  Result := WizardIsTaskSelected('localai');
  if LocalAiSkipped then
    Result := False;
end;

// ── Wie viel Platz muss frei sein? Hängt davon ab, was noch fehlt (0 = nichts) ──
function LocalAiNeededFreeGB(): Integer;
begin
  if NeedLMStudio() and NeedGemma() then
    Result := {#LocalAiMinFreeGB}
  else if NeedGemma() then
    Result := {#LocalAiMinFreeGemmaGB}
  else if NeedLMStudio() then
    Result := {#LocalAiMinFreeLMStudioGB}
  else
    Result := 0;
end;

// ── Arbeitsspeicher des Rechners in MB (0 = nicht ermittelbar) ──────────────
function TotalRamMB(): Int64;
var
  Status: TLocalAiMemoryStatus;
begin
  Result := 0;
  try
    Status.dwLength := SizeOf(Status);
    if LocalAiGlobalMemoryStatusEx(Status) then
      Result := Status.ullTotalPhys div 1048576;
  except
    Log('Lokale KI: Arbeitsspeicher nicht ermittelbar (' + GetExceptionMessage + ').');
  end;
end;

// ── Zu wenig Platz oder Arbeitsspeicher: lokale KI stillschweigend weglassen ──
// (keine Rückfrage). Blitzdiktat selbst läuft auch ohne; die KI lässt sich später einrichten.
procedure InitializeWizard();
var
  FreeBytes, TotalBytes, RamMB: Int64;
begin
  LocalAiPage := CreateDownloadPage(
    'Lokale KI wird heruntergeladen',
    'LM Studio und das Sprachmodell Gemma 4 E2B werden geladen. Das dauert je nach Leitung einige Minuten.',
    nil);
  LocalAiPage.ShowBaseNameInsteadOfUrl := True;
  LMStudioPreExisting := LMStudioInstalled();
  GemmaPreExisting := GemmaModelPresent();
  LMStudioDataPreExisting := DirExists(ExpandConstant('{%USERPROFILE}\.lmstudio'));
  // Platz: nur so viel verlangen, wie für das Fehlende nötig ist. Ist alles schon da,
  // wird nichts geladen – dann gibt es auch keine Schwelle.
  LocalAiNeedGB := LocalAiNeededFreeGB();
  if (LocalAiNeedGB > 0) and GetSpaceOnDisk64(ExpandConstant('{%USERPROFILE}'), FreeBytes, TotalBytes) then
    if FreeBytes < Int64(LocalAiNeedGB) * 1073741824 then
    begin
      SkipLocalAi();
      LocalAiNoSpace := True;
      Log('Lokale KI: weniger als ' + IntToStr(LocalAiNeedGB) + ' GB frei, wird übersprungen.');
    end;
  // Arbeitsspeicher: Das Modell nur laden, wenn der Rechner es auch nach dem Maßstab der
  // App schafft. Ein schon vorhandenes Modell wird wie in der App einfach genutzt.
  if NeedGemma() then
  begin
    RamMB := TotalRamMB();
    if (RamMB > 0) and (RamMB < {#LocalAiMinRamMB}) then
    begin
      SkipLocalAi();
      LocalAiNoRam := True;
      Log('Lokale KI: zu wenig Arbeitsspeicher für das Sprachmodell, wird übersprungen.');
    end;
  end;
end;

// ── Download vor der Installation ───────────────────────────────────────────
// Ein Fehlschlag bricht nichts ab und fragt nichts: Die Dateien fehlen dann
// einfach, Blitzdiktat wird trotzdem installiert, und die App holt die
// Einrichtung beim Start nach. (Als [Files]-Download würde ein Fehlschlag die
// gesamte Installation zurückrollen.)
procedure DownloadLocalAi();
begin
  if not (NeedLMStudio() or NeedGemma()) then
    Exit;
  LocalAiPage.Clear;
  if NeedLMStudio() then
    LocalAiPage.Add('{#LMStudioUrl}', '{#LMSetupName}', '{#LMStudioSha256}');
  if NeedGemma() then
    LocalAiPage.Add('{#GemmaUrl}', '{#GemmaFile}', '{#GemmaSha256}');
  LocalAiPage.Show;
  try
    try
      LocalAiPage.Download;
      Log('Lokale KI: Downloads abgeschlossen.');
    except
      if LocalAiPage.AbortedByUser then
        Log('Lokale KI: Download abgebrochen - Installation läuft ohne weiter.')
      else
        Log('Lokale KI: Download nicht gelungen (' + GetExceptionMessage +
            ') - Installation läuft ohne weiter.');
    end;
  finally
    LocalAiPage.Hide;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if LocalAiSelected() then
    DownloadLocalAi();
end;

// ── Text für die Seite "Bereit zur Installation" ────────────────────────────
// Die Aufgabenseite ist übersprungen; hier steht deshalb, was geladen wird und
// welche Bedingungen dafür gelten. Kurze Zeilen: das Feld bricht nicht um.
function LocalAiReadyText(Space, NewLine: String): String;
var
  LM, Gemma: Boolean;
begin
  Result := 'Lokale KI – Textverarbeitung ohne Internet und ohne OpenAI-Schlüssel:' + NewLine;
  if not LocalAiSelected() then
  begin
    if LocalAiNoRam then
      Result := Result + Space + 'Wird nicht eingerichtet: Für das Sprachmodell hat dieser Rechner' + NewLine +
                Space + 'zu wenig Arbeitsspeicher (rund 10 GB nötig). Die Textverarbeitung' + NewLine +
                Space + 'läuft mit einem OpenAI-Schlüssel (Einstellungen von Blitzdiktat).'
    else if LocalAiNoSpace then
      Result := Result + Space + 'Wird nicht eingerichtet: es sind weniger als ' + IntToStr(LocalAiNeedGB) + ' GB frei.' + NewLine +
                Space + 'Das lässt sich später in den Einstellungen von Blitzdiktat nachholen.'
    else
      Result := Result + Space + 'Wird von diesem Setup nicht verändert.';
    exit;
  end;
  LM := NeedLMStudio();
  Gemma := NeedGemma();
  if LM and Gemma then
    Result := Result + Space + 'LM Studio (0,7 GB) und das Sprachmodell Gemma 4 E2B (3,4 GB) werden' + NewLine +
              Space + 'heruntergeladen und eingerichtet – zusammen ca. 4,1 GB.'
  else if LM then
    Result := Result + Space + 'LM Studio wird heruntergeladen (ca. 0,7 GB) und eingerichtet.' + NewLine +
              Space + 'Das Sprachmodell Gemma 4 E2B ist schon vorhanden.'
  else if Gemma then
    Result := Result + Space + 'Das Sprachmodell Gemma 4 E2B wird heruntergeladen (ca. 3,4 GB).' + NewLine +
              Space + 'LM Studio ist schon installiert.'
  else
    Result := Result + Space + 'LM Studio und das Sprachmodell Gemma 4 E2B sind schon vorhanden.' + NewLine +
              Space + 'Es wird nichts heruntergeladen.';
  if LM then
    Result := Result + NewLine + NewLine + Space +
              'Für LM Studio gelten die Bedingungen des Herstellers: lmstudio.ai/terms';
  if Gemma then
  begin
    if not LM then
      Result := Result + NewLine;
    Result := Result + NewLine + Space + 'Für Gemma gilt die Lizenz Apache 2.0.';
  end;
end;

// ── Was gehört Blitzdiktat? (Merkdatei neben der Vorgabe) ───────────────────
function OwnershipFile(): String;
begin
  Result := ExpandConstant('{#MarkerDir}\lokale_ki_installiert.json');
end;

function Owns(Flag: String): Boolean;
var
  Content: AnsiString;
begin
  Result := LoadStringFromFile(OwnershipFile(), Content)
            and (Pos('"' + Flag + '": true', String(Content)) > 0);
end;

function BoolText(Value: Boolean): String;
begin
  if Value then Result := 'true' else Result := 'false';
end;

// Merkt sich, was dieses Setup installiert hat. Ein früheres "true" bleibt
// erhalten (bei Updates ist LM Studio dann schon da, gehört aber weiter uns).
// "Installiert" heißt: vorher nicht da UND jetzt da. Scheiterte der Download, gehört
// uns nichts – sonst entfernte die Deinstallation später ein LM Studio, das der
// Anwender inzwischen selbst installiert hat.
procedure RememberOwnership();
var
  OwnLM, OwnGemma: Boolean;
begin
  OwnLM := (not LMStudioPreExisting) and LMStudioInstalled();
  OwnGemma := (not GemmaPreExisting) and GemmaModelPresent();
  ForceDirectories(ExpandConstant('{#MarkerDir}'));
  SaveStringToFile(OwnershipFile(),
    '{"lmstudio": ' + BoolText(Owns('lmstudio') or OwnLM) +
    ', "gemma": ' + BoolText(Owns('gemma') or OwnGemma) +
    ', "lmstudio_data": ' + BoolText(Owns('lmstudio_data')
        or (OwnLM and (not LMStudioDataPreExisting))) + '}',
    False);
end;

// ── Deinstallation: lokale KI entfernen, soweit Blitzdiktat sie installiert hat
// Entfernt nur die eine Modelldatei, die das Setup geladen hat – nicht den Ordner samt
// allem, was der Anwender dort inzwischen selbst abgelegt hat (andere Fassungen des
// Modells, Bildanhang). Der Ordner verschwindet nur, wenn er danach leer ist.
procedure RemoveGemmaFile();
var
  GemmaDir, GemmaPath: String;
begin
  GemmaDir := ExpandConstant('{%USERPROFILE}\.lmstudio\models\lmstudio-community\gemma-4-E2B-it-GGUF');
  GemmaPath := GemmaDir + '\{#GemmaFile}';
  if FileExists(GemmaPath) and (not DeleteFile(GemmaPath)) then
    Log('Lokale KI: Die Modelldatei ließ sich nicht löschen (noch in Benutzung?).');
  RemoveDir(GemmaDir);
end;

procedure RemoveLocalAi();
var
  ResultCode: Integer;
  AppDir, Uninstaller, Question: String;
  OwnsLM, OwnsGemma, OwnsData, Keep: Boolean;
begin
  OwnsLM := Owns('lmstudio');
  OwnsGemma := Owns('gemma');
  OwnsData := Owns('lmstudio_data');
  if not (OwnsLM or OwnsGemma) then
  begin
    DeleteFile(OwnershipFile());
    exit;
  end;
  // Nie ungefragt: Der Anwender kann LM Studio und das Modell inzwischen selbst nutzen
  // (eigene Modelle, Chats). Vorgabe und stille Deinstallation: behalten. Das gilt auch,
  // wenn LM Studio schon vorher da war und nur das Modell vom Setup stammt.
  if OwnsLM and OwnsData then
    Question := 'Blitzdiktat hat LM Studio (lokale KI) mit installiert.' + #13#10#13#10 +
                'Soll LM Studio samt allen Sprachmodellen und Chats ebenfalls entfernt werden?'
  else if OwnsLM then
    Question := 'Blitzdiktat hat LM Studio (lokale KI) mit installiert.' + #13#10#13#10 +
                'Soll LM Studio ebenfalls entfernt werden? Sprachmodelle und Chats, die schon ' +
                'vorher da waren, bleiben erhalten.'
  else
    Question := 'Blitzdiktat hat das Sprachmodell Gemma 4 E2B (3,4 GB) für LM Studio heruntergeladen.' + #13#10#13#10 +
                'Soll das Modell ebenfalls entfernt werden? LM Studio selbst bleibt installiert.';
  Keep := UninstallSilent();
  if not Keep then
    Keep := SuppressibleMsgBox(Question, mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) <> IDYES;
  if Keep then
  begin
    Log('Lokale KI: bleibt erhalten (auf Wunsch oder stille Deinstallation).');
    DeleteFile(OwnershipFile());
    exit;
  end;
  if OwnsLM then
  begin
    Exec('taskkill.exe', '/f /im "LM Studio.exe"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec('taskkill.exe', '/f /im lms.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    AppDir := ExpandConstant('{localappdata}\Programs\LM Studio');
    Uninstaller := AppDir + '\Uninstall LM Studio.exe';
    // "_?=" lässt den Uninstaller an Ort und Stelle laufen, damit wir auf ihn warten können.
    if FileExists(Uninstaller) then
      Exec(Uninstaller, '/currentuser /S _?=' + AppDir, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    // Programm, Updater, Verknüpfungen, Autostart.
    DelTree(AppDir, True, True, True);
    DelTree(ExpandConstant('{localappdata}\lm-studio-updater'), True, True, True);
    // Modelle, Chats und Einstellungen nur, wenn der Datenordner erst durch uns entstand.
    if OwnsData then
    begin
      DelTree(ExpandConstant('{%USERPROFILE}\.lmstudio'), True, True, True);
      DelTree(ExpandConstant('{userappdata}\LM Studio'), True, True, True);
    end
    else if OwnsGemma then
      RemoveGemmaFile();
    DeleteFile(ExpandConstant('{userdesktop}\LM Studio.lnk'));
    DeleteFile(ExpandConstant('{userprograms}\LM Studio.lnk'));
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'electron.app.LM Studio');
    Log('Lokale KI: LM Studio und Zubehör entfernt.');
  end
  else
  begin
    // LM Studio war vorher da: nur die von uns geladene Modelldatei entfernen.
    RemoveGemmaFile();
    Log('Lokale KI: Modell entfernt (LM Studio bleibt, es war schon vorher installiert).');
  end;
  DeleteFile(OwnershipFile());
end;

// ── Nach dem Kopieren: LM Studio installieren, Vorgabe für die App ablegen ──
procedure SetUpLocalAi();
var
  SetupFile, MarkerFile: String;
  ResultCode: Integer;
begin
  // Die Kopie im Modellordner steht – das Original im Temp-Ordner gibt 3,4 GB frei.
  DeleteFile(ExpandConstant('{tmp}\{#GemmaFile}'));

  SetupFile := ExpandConstant('{#LMSetupDir}\{#LMSetupName}');
  if FileExists(SetupFile) then
  begin
#ifdef LokaleKiTest
    LMStudioTestDone := True;
#else
    if not LMStudioInstalled() then
    begin
      WizardForm.StatusLabel.Caption := 'Lokale KI wird eingerichtet …';
      WizardForm.FilenameLabel.Caption := '';
      // Als der angemeldete Benutzer (LM Studio installiert sich in das
      // Benutzerprofil), ohne sichtbares Fenster. Bewusst ohne Zeitlimit: Inno Setup
      // kann nur "warten bis beendet" oder "gar nicht warten"; ein Limit bräuchte
      // eigene Windows-Aufrufe (CreateProcess/WaitForSingleObject) mitten im Setup.
      // Die App hat für denselben Schritt ein Limit von 15 Minuten.
      if not ExecAsOriginalUser(SetupFile, '/S', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
        Log('LM Studio: Installer konnte nicht gestartet werden, Code ' + IntToStr(ResultCode))
      else
        Log('LM Studio: Installer beendet mit Code ' + IntToStr(ResultCode));
      // Der Anwender soll von LM Studio nichts bemerken: ein vom Installer
      // gestartetes Fenster schließen, die Desktop-Verknüpfung entfernen.
      // (Nur hier, wo LM Studio gerade erst neu installiert wurde.)
      Exec('taskkill.exe', '/f /im "LM Studio.exe"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      DeleteFile(ExpandConstant('{userdesktop}\LM Studio.lnk'));
    end;
    DeleteFile(SetupFile);
    RemoveDir(ExpandConstant('{#LMSetupDir}'));
#endif
  end;

  // Merken, was wir installiert haben – auch wenn danach etwas schiefgeht,
  // damit die Deinstallation nichts zurücklässt.
  RememberOwnership();

  if GemmaModelPresent() and LMStudioInstalled() then
  begin
    MarkerFile := ExpandConstant('{#MarkerDir}\lokale_ki_einrichten.json');
    ForceDirectories(ExpandConstant('{#MarkerDir}'));
    SaveStringToFile(MarkerFile,
      '{"provider": "custom", "base_url": "http://localhost:1234/v1", "model": "{#GemmaModelId}"}',
      False);
    Log('Lokale KI: Vorgabe für Blitzdiktat abgelegt.');
  end
  else
    Log('Lokale KI: LM Studio oder das Modell fehlt - nicht eingerichtet.');
end;

#ifdef AppExeName
// ── Blitzdiktat starten (nur im echten Setup, nicht im Installer-Test) ──────
// Bewusst kein [Run]-Eintrag: der liefe vor ssPostInstall, also bevor LM Studio
// installiert und die Vorgabe abgelegt ist.
procedure StartApp();
var
  ResultCode: Integer;
begin
  if WizardSilent() then
    exit;
  if ExecAsOriginalUser(ExpandConstant('{app}\{#AppExeName}'), '', '', SW_SHOWNORMAL, ewNoWait, ResultCode) then
    Log('Blitzdiktat gestartet.')
  else
    Log('Blitzdiktat konnte nicht gestartet werden, Code ' + IntToStr(ResultCode));
end;
#endif

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    if LocalAiSelected() then
      SetUpLocalAi()
    else
      Log('Lokale KI: Aufgabe nicht gewählt.');
#ifdef AppExeName
    // Erst jetzt: LM Studio ist installiert, die Vorgabe liegt bereit.
    StartApp();
#endif
  end;
end;
