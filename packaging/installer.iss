; Puck Dynasty polished per-user installer (Inno Setup 6).
; Steam-style: installs to %LOCALAPPDATA%\Programs\PuckDynasty, no
; admin prompt, Start Menu + optional desktop shortcut, proper
; uninstaller. Careers/settings live in %LOCALAPPDATA%\PuckDynasty
; and survive updates, reinstalls and uninstall (opt-in delete).
; Build (CI, windows): ISCC.exe /DAppVersion=0.26.78 packaging\installer.iss
; Code signing: set SIGNTOOL + cert in CI secrets; unsigned builds
; trigger SmartScreen "unknown publisher" until an OV/EV cert (or
; Azure Trusted Signing) is wired -- see packaging/README.md.

#ifndef AppVersion
  #define AppVersion "0.26.77"
#endif
#define AppName "Puck Dynasty"
#define AppExe "PuckDynasty.exe"
#define SourceDir "..\dist\PuckDynasty"

[Setup]
AppId={{8F3A2C41-6D7B-4E9A-B51C-PUCKDYNASTY01}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Puck Dynasty
DefaultDirName={localappdata}\Programs\PuckDynasty
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Puck-Dynasty-Setup-v{#AppVersion}
SetupIconFile=..\puck_dynasty_icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
#if FileExists("wizard_image.bmp")
WizardImageFile=wizard_image.bmp
#endif
#if FileExists("wizard_small.bmp")
WizardSmallImageFile=wizard_small.bmp
#endif
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE.txt
CloseApplications=yes
RestartApplications=no
; Upgrades over an existing install in place (same AppId).
UsePreviousAppDir=yes
UsePreviousTasks=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
; Never overwrite/delete user data that older builds kept in-app.
Source: "{#SourceDir}\VERSION"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Comment: "Puck Dynasty hockey manager"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Rollback backup + staged files go; careers stay unless user opts in
; via the prompt in CurUninstallStepChanged below.
Type: filesandordirs; Name: "{app}\.rollback"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\PuckDynasty');
    if DirExists(DataDir) and
       (MsgBox('Also delete your saved careers and settings?' + #13#10 +
               DataDir, mbConfirmation, MB_YESNO) = IDYES) then
      DelTree(DataDir, True, True, True);
  end;
end;
