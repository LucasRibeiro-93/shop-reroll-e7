@echo off
rem DRY-RUN do loop completo (pergunta quantos refreshes ao iniciar). Abre o diálogo de compra de cada alvo e clica
rem em Cancel; abre o diálogo de refresh e clica em Cancel. Não gasta gold nem skystones.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -c "import cv2" 2>nul || ".venv\Scripts\python.exe" -m pip install -q -e ".[template,mss]" || goto :fail

echo Deixe o jogo aberto na tela do Secret Shop (pode ficar atras de outras janelas, sem minimizar).
echo Voce pode continuar usando o PC: o bot nao mexe no seu mouse. Ctrl+F12 para, Ctrl+F11 pausa.
echo.
".venv\Scripts\python.exe" main.py --dry-run --mode template %*
pause
exit /b %ERRORLEVEL%

:fail
echo Falha ao preparar o ambiente Python.
pause
exit /b 1
