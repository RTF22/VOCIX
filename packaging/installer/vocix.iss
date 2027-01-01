; Installer für VOCIX (Inno Setup 6).
;
;   python scripts/version_info.py        -> Version und Zahlenversion
;   ISCC /DAppVersion=1.6.0 /DNumericVersion=1.6.0.0 packaging\installer\vocix.iss
;
; Erwartet den fertigen Build in dist\VOCIX und schreibt dist\VOCIX-Setup.exe.

#ifndef AppVersion
  #error AppVersion fehlt
#endif
#ifndef NumericVersion
  #error NumericVersion fehlt
#endif
#ifndef DistDir
  #define DistDir "..\..\dist"
#endif

[Setup]
; Nie ändern: Daran erkennt Setup eine vorhandene Installation (siehe vocix/install_info.py)
AppId={{92500733-206C-4134-A803-CF95D60EB29B}
AppName=VOCIX
AppVersion={#AppVersion}
AppVerName=VOCIX {#AppVersion}
AppPublisher=RTF22
AppPublisherURL=https://vocix.de
AppSupportURL=https://github.com/RTF22/VOCIX/issues
AppUpdatesURL=https://github.com/RTF22/VOCIX/releases
AppCopyright=Copyright (c) 2026 RTF22
VersionInfoVersion={#NumericVersion}
VersionInfoTextVersion={#AppVersion}
VersionInfoProductName=VOCIX
VersionInfoProductTextVersion={#AppVersion}
VersionInfoDescription=VOCIX Setup
VersionInfoCompany=RTF22
VersionInfoOriginalFileName=VOCIX-Setup.exe

; Ohne Adminrechte in den Ordner des Nutzers. VOCIX legt Modelle, .env und Log im
; Programmordner ab, und der eingebaute Updater tauscht dort Dateien aus.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\VOCIX
DisableDirPage=yes
DisableProgramGroupPage=yes
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

; Setup und Deinstallation bitten darum, ein laufendes VOCIX zu beenden
AppMutex=VOCIX-SingleInstance-Mutex-v1

ShowLanguageDialog=no
LanguageDetectionMethod=uilanguage
WizardStyle=modern
SetupIconFile=..\..\logo\vocix.ico
UninstallDisplayName=VOCIX
UninstallDisplayIcon={app}\VOCIX.exe

Compression=lzma2/max
SolidCompression=yes
OutputDir={#DistDir}
OutputBaseFilename=VOCIX-Setup

[Languages]
; Die erste Sprache gilt, wenn keine passt
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[CustomMessages]
en.StartWithWindows=Start with Windows
de.StartWithWindows=Mit Windows starten
en.DeleteUserData=Also delete settings, snippets, history and API keys?
de.DeleteUserData=Auch Einstellungen, Snippets, Verlauf und API-Keys löschen?

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked
Name: "autostart"; Description: "{cm:StartWithWindows}"; Flags: unchecked

[InstallDelete]
; Programmdateien der vorigen Version, sonst blieben Altdateien liegen
Type: filesandordirs; Name: "{app}\_internal"
; Arbeitsordner eines abgebrochenen Updates
Type: filesandordirs; Name: "{app}\update-new"
Type: filesandordirs; Name: "{app}\update-old"
Type: filesandordirs; Name: "{app}\update-trash"
; Häkchen bei einer erneuten Installation entfernt
Type: files; Name: "{userstartup}\VOCIX.lnk"; Tasks: not autostart

[Files]
Source: "{#DistDir}\VOCIX\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\VOCIX"; Filename: "{app}\VOCIX.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\VOCIX"; Filename: "{app}\VOCIX.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userstartup}\VOCIX"; Filename: "{app}\VOCIX.exe"; WorkingDir: "{app}"; Tasks: autostart

[Run]
Filename: "{app}\VOCIX.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,VOCIX}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Nur bekannte Namen, nie den ganzen Ordner. Nach einem Update aus VOCIX heraus
; stehen die neuen Programmdateien nicht im Protokoll des Installers.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\update-new"
Type: filesandordirs; Name: "{app}\update-old"
Type: filesandordirs; Name: "{app}\update-trash"
Type: files; Name: "{app}\vocix.log*"
Type: files; Name: "{app}\.env.example"
Type: files; Name: "{app}\VOCIX.exe"
Type: dirifempty; Name: "{app}"

[Code]
// Einstellungen bleiben, außer der Nutzer will sie ausdrücklich löschen. Ohne
// Oberfläche (winget, /SILENT) wird nicht gefragt und nichts davon gelöscht.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep <> usPostUninstall) or UninstallSilent then
    exit;
  if MsgBox(CustomMessage('DeleteUserData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    exit;
  DelTree(ExpandConstant('{userappdata}\VOCIX'), True, True, True);
  DeleteFile(ExpandConstant('{app}\.env'));
  RemoveDir(ExpandConstant('{app}'));
end;
