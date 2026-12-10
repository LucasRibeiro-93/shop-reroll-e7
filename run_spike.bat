@echo off
rem Fase 0: testa captura e input no jogo. Deixe o Epic Seven aberto na tela do Secret Shop.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
    ".venv\Scripts\python.exe" -m pip install -q -e ".[mss]" || goto :fail
)

echo.
echo === Spike da Fase 0 ===
echo  1. Aponte com o mouse, SEM CLICAR, quando a contagem pedir: primeiro um botao INOFENSIVO
echo     (ex.: "?"), depois o meio da lista de itens. Nunca aponte para Refresh ou Buy.
echo  2. Responda as perguntas s/N nesta janela (ainda com o teclado aqui).
echo  3. Depois disso nao precisa mais do teclado: siga as contagens regressivas
echo     (cobrir a janela do jogo, descobrir, fechar a ajuda que o clique abrir).
echo.
".venv\Scripts\python.exe" -m secret_shop_bot.tools.spike_input --occluded --click pick --scroll pick %*
set RC=%ERRORLEVEL%
echo.
if %RC%==0 (echo Pronto. Envie o report.txt da pasta runs\spike_* mostrada acima.) else (echo O spike terminou com erro %RC%.)
pause
exit /b %RC%

:fail
echo Falha ao preparar o ambiente Python.
pause
exit /b 1
