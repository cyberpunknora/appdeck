; Inno Setup script for AppDeck (per-user install, no admin rights required).
; Build: ISCC.exe /DMyAppVersion=1.0.0 installer\AppDeck.iss
; Or use tools\build_release.ps1 which builds exe, installer, zip and checksums.

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "AppDeck"
#define MyAppPublisher "cyberpunknora"
#define MyAppURL "https://github.com/cyberpunknora/appdeck"
#define MyAppExeName "AppDeck.exe"

[Setup]
AppId={{B5E4E5C2-6D9D-4D2E-9C49-2F6D7A1B8C33}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\release
OutputBaseFilename=AppDeck-Setup-{#MyAppVersion}-win64
SetupIconFile=..\assets\app.ico
LicenseFile=..\LICENSE
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
AppMutex=Local\AppDeckSingleInstance
AllowNoIcons=yes
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductVersion={#MyAppVersion}
VersionInfoDescription={#MyAppName} Setup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[CustomMessages]
english.DeleteUserData=Remove AppDeck user data (settings, profiles, cache) from %APPDATA%\AppDeck?
russian.DeleteUserData=Удалить пользовательские данные AppDeck (настройки, профили, кэш) из %APPDATA%\AppDeck?

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\AppDeck\AppDeck.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\AppDeck\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\AppDeck');
    if DirExists(DataDir) and not UninstallSilent then
    begin
      if MsgBox(ExpandConstant('{cm:DeleteUserData}'), mbConfirmation,
        MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
