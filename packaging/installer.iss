; RETIRED as the visible installer 2026-12-30: Caleb rejected the
; wizard look ("incredibly cheap and old fashioned"). The launcher
; (native_ui/launcher_app.py, puck_dynasty_setup.spec) is the face
; now; CI no longer builds this. Kept one release as repair
; fallback only -- delete after launcher Setup ships clean.
; Puck Dynasty polished per-user installer (Inno Setup 6).
; Launcher-style flow (Caleb 2026-12-30): branded welcome banner
; (logo/name/version, packaging/make_wizard_images.py), a What's
; New page generated from the real CHANGELOG entry for this
; version (packaging/make_whats_new.py -> whats_new.txt), clean
; options, plain progress, and a finish page offering Launch /
; View patch notes / Releases page with the update behaviour
; explained. Installs to %LOCALAPPDATA%\Programs\PuckDynasty, no
; admin prompt, Start Menu + optional desktop shortcut, proper
; uninstaller. Careers/settings live in %LOCALAPPDATA%\PuckDynasty
; and survive updates, reinstalls and uninstall (opt-in delete).
; Build (CI, windows): python packaging\make_wizard_images.py
;   (wizard art + whats_new.txt) then
;   ISCC.exe /DAppVersion=0.26.114 packaging\installer.iss
; Code signing: set SIGNTOOL + cert in CI secrets; unsigned builds
; trigger SmartScreen "unknown publisher" until an OV/EV cert (or
; Azure Trusted Signing) is wired -- see packaging/README.md.

#ifndef AppVersion
  #define AppVersion "0.26.114"
#endif
#define AppName "Puck Dynasty"
#define AppExe "PuckDynasty.exe"
#define SourceDir "..\dist\PuckDynasty"
#define RepoUrl "https://github.com/calebgilbert98-jpg/HOCKEY-MANAGER"

[Setup]
AppId={{8F3A2C41-6D7B-4E9A-B51C-9D2E7A4C6F01}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Puck Dynasty
AppPublisherURL={#RepoUrl}
AppSupportURL={#RepoUrl}/issues
AppUpdatesURL={#RepoUrl}/releases
AppComments=Hockey franchise manager. Updates are checked in-game (Updates & Community on the main menu); saved careers and settings are preserved through updates.
DefaultDirName={localappdata}\Programs\PuckDynasty
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Puck-Dynasty-Setup-v{#AppVersion}
SetupIconFile=..\puck_dynasty_icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppVersion}
#if FileExists(AddBackslash(SourcePath) + "wizard_image.bmp")
WizardImageFile=wizard_image.bmp
#endif
#if FileExists(AddBackslash(SourcePath) + "wizard_small.bmp")
WizardSmallImageFile=wizard_small.bmp
#endif
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
WizardSizePercent=110
; What's New page (generated from CHANGELOG.md for this version).
; Committed copy keeps a bare local ISCC run working; CI regenerates
; it via make_wizard_images.py before compiling.
InfoBeforeFile=whats_new.txt
LicenseFile=..\LICENSE.txt
CloseApplications=yes
RestartApplications=no
; Upgrades over an existing install in place (same AppId).
UsePreviousAppDir=yes
UsePreviousTasks=yes

[Messages]
WelcomeLabel1=Welcome to Puck Dynasty
WelcomeLabel2=This will install Puck Dynasty version {#AppVersion} on your computer.%n%nNo administrator account is needed, and your saved careers and settings are kept through updates and reinstalls.%n%nClick Next to see what's new in this version.
InfoBeforeLabel=What's new in this version -- the same patch notes you'll find in-game under Updates && Community. Click Next when you're ready.
InfoBeforeClickLabel=Click Next to continue with the installation.
SelectTasksLabel2=Choose the shortcuts you'd like, then click Next.
InstallingLabel=Installing Puck Dynasty -- this only takes a moment.
FinishedHeadingLabel=Puck Dynasty is ready
FinishedLabel=Puck Dynasty version {#AppVersion} has been installed.%n%nUpdates: the game checks for new versions when it launches and offers them in plain language -- you can also check any time from Updates && Community on the main menu. Updating never touches your saved careers or settings.%n%nClick Finish to close Setup.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Comment: "Puck Dynasty hockey manager"
Name: "{group}\{#AppName} Patch Notes"; Filename: "{app}\_internal\CHANGELOG.md"; Comment: "What changed in every version"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName} now"; Flags: nowait postinstall skipifsilent
Filename: "{app}\_internal\CHANGELOG.md"; Description: "View patch notes for this version"; Flags: shellexec nowait postinstall skipifsilent unchecked
Filename: "{#RepoUrl}/releases"; Description: "Open the releases page (all versions & downloads)"; Flags: shellexec nowait postinstall skipifsilent unchecked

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
