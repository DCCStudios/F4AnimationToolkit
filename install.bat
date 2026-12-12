@echo off
rem F4 Animation Toolkit: double click to install into Maya 2025. Run it again to update.
rem Uses the Python that ships with Maya (mayapy), so no Python of your own is needed.
setlocal
set "HERE=%~dp0"
set "PY="
if defined MAYA_LOCATION if exist "%MAYA_LOCATION%\bin\mayapy.exe" set "PY=%MAYA_LOCATION%\bin\mayapy.exe"
if not defined PY if exist "%ProgramFiles%\Autodesk\Maya2025\bin\mayapy.exe" set "PY=%ProgramFiles%\Autodesk\Maya2025\bin\mayapy.exe"
if not defined PY for /f "tokens=2,*" %%A in ('reg query "HKLM\SOFTWARE\Autodesk\Maya\2025\Setup\InstallPath" /v MAYA_INSTALL_LOCATION 2^>nul ^| find "MAYA_INSTALL_LOCATION"') do if exist "%%Bbin\mayapy.exe" set "PY=%%Bbin\mayapy.exe"
if not defined PY for %%P in (python.exe py.exe) do if not defined PY for /f "delims=" %%F in ('where %%P 2^>nul ^| find /i /v "WindowsApps"') do if not defined PY set "PY=%%F"
if not defined PY (
    echo Maya 2025 was not found in its usual place, and no Python is on the PATH.
    echo Install Maya 2025, or set MAYA_LOCATION to your Maya folder, then run this file again.
    echo You can also drag INSTALL_IN_MAYA.mel into Maya's viewport instead.
    pause
    exit /b 2
)
"%PY%" "%HERE%install.py" install %*
set "CODE=%ERRORLEVEL%"
echo.
pause
exit /b %CODE%
