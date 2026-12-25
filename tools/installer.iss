; luiimu installer (Inno Setup 6). tools\installer.py builds it:
;   ISCC /DAppVersion=2.9.0 /DSourceDir=build\installer /DOutputDir=dist\installer tools\installer.iss
; SourceDir holds app\ (the program) and content\ (the bundled Wallpapers, Themes, Music).
;
; - Installs for the current user only (no admin prompt), so luiimu can update itself.
; - Program files are replaced on every install. The bundled pictures, themes and music
;   are added only where the file doesn't exist yet, and are never uninstalled: anything
;   you added or edited in Wallpapers, Themes or Music is never touched.
; - luiimu's in-app update runs this with /VERYSILENT /RELAUNCH=1.

#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z
#endif
#ifndef SourceDir
  #error Pass /DSourceDir=<folder with app\ and content\>
#endif
#ifndef OutputDir
  #define OutputDir "..\dist\installer"
#endif

[Setup]
AppId={{6F009591-849C-4103-B36A-C5997947F1EA}
AppName=luiimu
AppVersion={#AppVersion}
AppVerName=luiimu {#AppVersion}
AppPublisher=luiimu
AppPublisherURL=https://github.com/krowsingre/luiimu
AppUpdatesURL=https://github.com/krowsingre/luiimu/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\luiimu
DefaultGroupName=luiimu
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\luiimu.exe
UninstallDisplayName=luiimu
OutputDir={#OutputDir}
OutputBaseFilename=luiimu-setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; PyInstaller's support files: cleared so nothing from an older version is left behind.
; Only this folder; Wallpapers, Themes, Music and Logs are never deleted.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\content\*"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\luiimu"; Filename: "{app}\luiimu.exe"
Name: "{autodesktop}\luiimu"; Filename: "{app}\luiimu.exe"; Tasks: desktopicon

[Registry]
; Start with Windows is luiimu's own setting; this only removes its entry on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "luiimu"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\luiimu.exe"; Description: "Start luiimu"; Flags: nowait postinstall skipifsilent
Filename: "{app}\luiimu.exe"; Flags: nowait; Check: ShouldRelaunch

[Code]
{ The in-app update passes /RELAUNCH=1 so luiimu starts again after a silent install. }
function ShouldRelaunch: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;
