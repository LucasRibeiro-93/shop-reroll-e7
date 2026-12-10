@echo off
rem MODO REAL: gasta skystones e gold. O saldo inicial e lido no topo da tela do jogo (deixe o Secret Shop
rem aberto, sem dialogo). Se a leitura falhar, use --gold N --skystones N.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -c "import cv2" 2>nul || ".venv\Scripts\python.exe" -m pip install -q -e ".[template,mss]" || goto :fail

echo Deixe o jogo aberto na tela do Secret Shop (pode ficar atras de outras janelas, sem minimizar).
echo Ctrl+F12 = parar   Ctrl+F11 = pausar/retomar   (funcionam com qualquer janela em foco)
echo.
".venv\Scripts\python.exe" main.py --mode template %*
pause
exit /b %ERRORLEVEL%

:fail
echo Falha ao preparar o ambiente Python.
pause
exit /b 1
