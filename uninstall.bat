@echo off
rem F4 Animation Toolkit: double click to remove what install.bat put into Maya 2025's scripts folder.
rem Your scenes, your toolkit settings and this folder are not touched.
setlocal
set "HERE=%~dp0"
set "PY="
if defined MAYA_LOCATION if exist "%MAYA_LOCATION%\bin\mayapy.exe" set "PY=%MAYA_LOCATION%\bin\mayapy.exe"
if not defined PY if exist "%ProgramFiles%\Autodesk\Maya2025\bin\mayapy.exe" set "PY=%ProgramFiles%\Autodesk\Maya2025\bin\mayapy.exe"
if not defined PY for /f "tokens=2,*" %%A in ('reg query "HKLM\SOFTWARE\Autodesk\Maya\2025\Setup\InstallPath" /v MAYA_INSTALL_LOCATION 2^>nul ^| find "MAYA_INSTALL_LOCATION"') do if exist "%%Bbin\mayapy.exe" set "PY=%%Bbin\mayapy.exe"
if not defined PY for %%P in (python.exe py.exe) do if not defined PY for /f "delims=" %%F in ('where %%P 2^>nul ^| find /i /v "WindowsApps"') do if not defined PY set "PY=%%F"
if not defined PY (
    echo Maya 2025 was not found in its usual place, and no Python is on the PATH.
    echo Set MAYA_LOCATION to your Maya folder, then run this file again.
    pause
    exit /b 2
)
echo Close Maya first, so every file can be removed.
"%PY%" "%HERE%install.py" uninstall %*
set "CODE=%ERRORLEVEL%"
echo.
pause
exit /b %CODE%
