@echo off
rem Captura a tela do jogo uma vez e mostra o que o detector enxerga. Não clica em nada.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -c "import cv2" 2>nul || ".venv\Scripts\python.exe" -m pip install -q -e ".[template,mss]" || goto :fail

".venv\Scripts\python.exe" main.py --check --mode template %*
pause
exit /b %ERRORLEVEL%

:fail
echo Falha ao preparar o ambiente Python.
pause
exit /b 1
