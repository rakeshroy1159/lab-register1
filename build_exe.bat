@echo off
REM Builds "Lab Register.exe" from lab_register.py.
REM Keep this file in the same folder as lab_register.py, then double-click it.

cd /d "%~dp0"

echo Installing required packages...
python -m pip install --upgrade PySide6 cryptography pyinstaller
if errorlevel 1 goto failed

echo Building Lab Register.exe (this can take a few minutes)...
python -m PyInstaller --onefile --windowed --noconfirm --name "Lab Register" lab_register.py
if errorlevel 1 goto failed

if exist "dist\Lab Register.exe" (
    echo.
    echo Done. Your application is at: dist\Lab Register.exe
    echo Double-click it to open Lab Register. No browser is needed.
) else (
    goto failed
)
goto end

:failed
echo.
echo Build failed. Read the messages above, then try again.

:end
pause
