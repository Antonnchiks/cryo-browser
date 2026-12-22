@echo off
chcp 65001 >nul
REM Сборка Браузера Крио для Windows 10/11 у себя на компьютере.
REM Нужен Python 3.10-3.13 с python.org (при установке отметьте "Add Python to PATH").
cd /d "%~dp0"

echo [1/4] Создаю виртуальное окружение...
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat

echo [2/4] Ставлю зависимости (несколько минут, около 400 МБ)...
python -m pip install --upgrade pip >nul
pip install -r windows\requirements.txt || goto :err

echo [3/4] Собираю программу...
pyinstaller --noconfirm --clean --windowed --name CryoBrowser ^
  --icon cryo_browser\icon.ico ^
  --paths cryo_browser ^
  --add-data "cryo_browser\icon.png;cryo_browser" ^
  --add-data "cryo_browser\icon.png;." ^
  --add-data "cryo_browser\icon.ico;cryo_browser" ^
  --hidden-import cryptography ^
  windows\cryo_launcher.py || goto :err

echo [4/4] Самопроверка собранной программы...
set TESTFILE=%TEMP%\cryo_selftest.txt
if exist "%TESTFILE%" del "%TESTFILE%"
dist\CryoBrowser\CryoBrowser.exe --selftest "%TESTFILE%"
if exist "%TESTFILE%" type "%TESTFILE%"
findstr /C:"SELFTEST OK" "%TESTFILE%" >nul || goto :err

echo.
echo Готово! Программа: dist\CryoBrowser\CryoBrowser.exe
echo Для установщика откройте windows\cryo.iss в Inno Setup (jrsoftware.org) и нажмите Compile.
pause
exit /b 0
:err
echo.
echo ОШИБКА. Покажите текст выше разработчику.
pause
exit /b 1
