; SurveyPlatform per-user installer (Inno Setup 6).
; Built by installer\build_installer.py, which stages the files and passes
; AppVersion and StageDir. Compile by hand only after a --stage-only run:
;   ISCC /DAppVersion=dev /DStageDir=<repo>\installer\build\stage installer\SurveyPlatform.iss
;
; Installs to %LOCALAPPDATA%\Programs\SurveyPlatform (no admin rights):
;   python\   private Python with the bundled packages
;   app\      the SurveyPlatform code and built EXEs (the launcher writes its settings here)

#ifndef AppVersion
  #define AppVersion "dev"
#endif
#ifndef StageDir
  #define StageDir "build\stage"
#endif

[Setup]
; Never change the AppId: upgrades find the existing install by it.
AppId={{B028636A-AEE2-4C4D-9FC5-AD6621CA4FB1}
AppName=Survey Platform
AppVersion={#AppVersion}
AppPublisher=Normington Petts
DefaultDirName={autopf}\SurveyPlatform
DefaultGroupName=Survey Platform
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=SurveyPlatform-Setup-{#AppVersion}
SetupIconFile={#StageDir}\app\pipelines\common\icons\launcher.ico
UninstallDisplayIcon={app}\app\pipelines\common\icons\launcher.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
InfoAfterFile=AFTER_INSTALL.txt

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; An upgrade replaces the runtime and code outright, so removed files and old
; packages do not linger. Settings files in app\ are not touched.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app\pipelines"
Type: filesandordirs; Name: "{app}\app\docs"
Type: files; Name: "{app}\app\*.py"

[Files]
Source: "{#StageDir}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; Lets the packaged EXEs (and the launcher EXE) find the private Python for the
; steps that run from source. See survey_launcher_core.python_command.
Root: HKCU; Subkey: "Environment"; ValueType: string; ValueName: "SURVEY_PLATFORM_PYTHON"; \
  ValueData: "{app}\python\pythonw.exe"; Flags: uninsdeletevalue

[Icons]
Name: "{group}\Survey Launcher"; Filename: "{app}\python\pythonw.exe"; \
  Parameters: """{app}\app\survey_ops_lite.py"""; WorkingDir: "{app}\app"; \
  IconFilename: "{app}\app\pipelines\common\icons\launcher.ico"
Name: "{group}\Setup guide"; Filename: "{app}\app\docs\SETUP_GUIDE.md"
Name: "{group}\Uninstall Survey Platform"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Survey Launcher"; Filename: "{app}\python\pythonw.exe"; \
  Parameters: """{app}\app\survey_ops_lite.py"""; WorkingDir: "{app}\app"; \
  IconFilename: "{app}\app\pipelines\common\icons\launcher.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\survey_ops_lite.py"""; \
  WorkingDir: "{app}\app"; Description: "Open the Survey Launcher"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Files the apps create at runtime (caches, settings) so uninstall leaves nothing behind.
Type: filesandordirs; Name: "{app}"
