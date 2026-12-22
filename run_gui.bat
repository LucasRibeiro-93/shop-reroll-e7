@echo off
rem Interface grafica: verificar o sistema, testar sem gastar e rodar, com o log ao vivo.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -c "import cv2, webview" 2>nul || ".venv\Scripts\python.exe" -m pip install -q -e ".[template,mss,gui]" || goto :fail

start "" ".venv\Scripts\pythonw.exe" -m secret_shop_bot.gui %*
exit /b 0

:fail
echo Falha ao preparar o ambiente Python.
pause
exit /b 1
