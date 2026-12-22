# Plano — Interface gráfica do Secret Shop Bot

> **0.4.0:** a interface em Tkinter (fases A–D abaixo) foi substituída por uma página HTML numa janela nativa
> (pywebview + Edge WebView2), seguindo a proposta de UX. A lógica de tela saiu do `app.py` para o
> `gui/controller.py` (Python puro, testado sem janela); `gui/webapp.py` cria a janela e expõe a API; a página
> fica em `gui/ui/` (HTML/CSS/JS escritos à mão, fontes OFL e ícones Material Symbols locais, sem internet).
> Mantido: verificação antes de toda etapa, modo real só avisado (sem cadeados), Pausar/Parar, salvar como
> padrão, pergunta ao fechar com o bot rodando. Prévia sem Python: `gui/ui/index.html?mock=<cena>` (cenas em
> `tests/ui_mock.js`). Arte opcional e só local em `arte/` (fora do git e da release).

## Decisões

| Tema | Decisão |
|---|---|
| Biblioteca | **Tkinter + sv-ttk** (tema Windows 11). O sv-ttk (MIT, ~100 KB, Python puro) vai copiado dentro do projeto: o usuário não instala nada a mais |
| Threads | Interface na thread principal; o bot numa thread de trabalho. Parar/pausar usam o `Control` (thread-safe); Ctrl+F12/Ctrl+F11 continuam valendo |
| Logs ao vivo | `logging.Handler` → `queue.Queue` → leitura pela interface a cada ~100 ms (`after()`) |
| Dry-run antes do real | **Não bloqueia.** Sem um dry-run limpo com a mesma configuração, a interface mostra um aviso e a confirmação do modo real repete o aviso ("Rodar mesmo assim" / "Fazer o teste primeiro") |
| Linha de comando | Continua funcionando igual (`.bat`, `--yes`, testes) |

## Fluxo do usuário

1. **Verificar sistema** (não clica): componentes, janela, escala 100%, tamanho 1280×720, captura, tela do
   Secret Shop, saldo, teclas, pisos e situação do dry-run. Cada falha vem com o que fazer. Mostra a
   imagem anotada do que o bot enxerga.
2. **Teste sem gastar (dry-run)**: poucos refreshes, cancelando os diálogos; resumo no fim.
3. **Rodar de verdade**: confirmação com saldo, pisos, limite e alvos (e o aviso de dry-run, se faltar).

## Fases

### Fase A — separar a lógica das perguntas do terminal ✅
- `secret_shop_bot/session.py`: `preflight()` → `Preflight` (lista de `CheckItem` ok/aviso/falha com dica),
  `check_frame()` → `CheckResult` (com imagem anotada), `run_session()` → `Summary` (aceita `Control` e
  `on_status` de fora; levanta `SessionError` se não puder começar), `open_game()` para o `--snapshot`.
- Registro do dry-run: `runs/.dry_run_ok.json` guarda, por *fingerprint* da configuração (seções window,
  capture, input, detection, targets), quando houve o último dry-run limpo com pelo menos 1 refresh.
  Limites, pisos e saldo não entram no fingerprint.
- `Runner`: `on_status(Status)` a cada iteração e no fim; `Summary.session_dir`.
- `main.py` usa o `session.py`; a confirmação do modo real avisa quando falta o dry-run.
- Verificação nova: escala do Windows (`GetDpiForWindow`).

### Fase B — a interface (`secret_shop_bot/gui/`) ✅
- `app.py` (janela e etapas), `worker.py` (thread do bot + fila de eventos), `log_view.py`
  (log colorido, filtro Normal/Detalhado, rolar sozinho, copiar), `model.py` (regras sem Tk: leitura do
  formulário, configuração da sessão, o que impede cada tipo de execução), `vendor/sv_ttk/`.
- `python -m secret_shop_bot.gui` e `run_gui.bat` (usa `pythonw`, prepara o `.venv` como os outros `.bat`).
- Fechar a janela com o bot rodando: pergunta, pede parada e espera a thread (o `cleanup()` cancela diálogos).

### Fase C — salvar configuração ✅
- Valores da interface valem para a sessão. "Salvar como padrão" grava:
  - no `config.yaml` (vale também para os `.bat`): `stop.max_refreshes`, `stop.min_skystones`,
    `stop.min_gold`, `input.backend`. Edição pontual das linhas (`config_edit.py`), sem dependência nova:
    comentários, alinhamento, CRLF e BOM ficam como estavam; o resultado é validado pelo carregador normal
    antes de substituir o arquivo, e a versão anterior fica em `config.yaml.bak`;
  - no `interface.json` (só da interface): refreshes do teste e itens marcados. Os itens não vão para o
    `config.yaml` porque desmarcar um apagaria a definição dele (ícone, preço).
- O saldo digitado à mão nunca é salvo.

### Fase D — acabamento ✅
- README: `run_gui.bat` como caminho principal (3 etapas, aba Sessão, salvar como padrão); os `.bat` de linha
  de comando ficam como alternativa. Problema comum "a interface não abre".
- `run_gui.bat` confere o tkinter antes de abrir (sem console, uma falha passaria em silêncio).
- `config.yaml` sai do repositório e do zip: vai o `config.example.yaml`, copiado para `config.yaml` na
  primeira execução (`config.ensure_config`). Extrair uma versão nova por cima não apaga as configurações.
- `.exe` via PyInstaller: feito na 0.3.0 (`packaging/SecretShopBot.spec`, `build_exe.bat`, zip "windows" na release).

## Testes
- `session` e `Runner.on_status` com o `tests/fakegame.py` (sem jogo, sem interface).
- `worker`: sessão falsa → fila recebe log, status e fim; `stop()` encerra a thread.
- Manual: verificar → dry-run de 3 refreshes → real de 1–2 refreshes.

## Cuidados
- `enable_dpi_awareness()` antes de criar o Tk.
- Nada de captura/detecção na thread da interface (verificação também roda no worker).
- Teclas globais sempre liberadas no `finally`, senão a segunda sessão falha com "tecla já em uso".
