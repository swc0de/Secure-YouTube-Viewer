@echo off
rem Build a standalone, console-less SecureYouTubeViewer.exe with PyInstaller.
rem VLC itself is NOT bundled: the .exe uses the VLC installed on the PC
rem (python-vlc finds it through the registry), so install VLC (64-bit) first.
setlocal
cd /d "%~dp0"

python -m pip install --upgrade -r requirements.txt || goto :error

python -m PyInstaller --noconfirm --clean ^
  --onefile --windowed ^
  --name SecureYouTubeViewer ^
  --hidden-import vlc ^
  --hidden-import PIL._tkinter_finder ^
  --collect-submodules yt_dlp ^
  --collect-all yt_dlp_ejs ^
  --collect-all customtkinter ^
  --hidden-import socks ^
  main.pyw || goto :error

rem PyInstaller leaves a .spec file and build\ folder; they hold no user data.
echo.
echo Built dist\SecureYouTubeViewer.exe
exit /b 0

:error
echo Build failed.
exit /b 1
