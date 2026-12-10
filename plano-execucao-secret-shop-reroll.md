# Plano de Execução — Automação do Secret Shop (Epic Seven, cliente PC)

## 0. Decisões já tomadas

| Tema | Decisão |
|---|---|
| Plataforma | Cliente oficial de PC (Windows), janela visível em tamanho fixo (referência: área cliente ~1280×720) |
| Uso do PC | O usuário continua usando o PC (outro monitor). O bot **não pode** tomar o mouse nem exigir foco |
| Detecção | Híbrida e parametrizável: `template`, `ocr` ou `hybrid`. Cada modo só carrega (e só exige instalar) as próprias dependências |
| Parada | Limite de refreshes, piso de skystones/gold, tecla de pânico e parada por tela inesperada |
| Linguagem | Python 3.11+ (ecossistema maduro para captura de tela, visão computacional e Win32) |

> Aviso: automação vai contra os Termos de Serviço do jogo. A randomização reduz padrões detectáveis, mas não elimina o risco à conta.

---

## 1. Arquitetura

```
secret_shop_bot/
├── config.yaml              # toda a parametrização
├── main.py                  # entrada + loop principal (máquina de estados)
├── core/
│   ├── window.py            # localizar a janela "Epic Seven", validar tamanho, DPI awareness
│   ├── capture.py           # backends de captura: printwindow | wgc | mss
│   ├── input.py             # backends de entrada: postmessage | mouse_borrow (fallback)
│   ├── humanize.py          # delays, jitter de clique, pausas longas
│   ├── hotkey.py            # tecla de pânico via RegisterHotKey (ctypes, sem dependência)
│   └── audit.py             # contadores, CSV de eventos, screenshots com timestamp
├── vision/
│   ├── base.py              # interface Detector + fábrica com import tardio
│   ├── template.py          # OpenCV (importado só se modo = template/hybrid)
│   ├── ocr.py               # RapidOCR ou Tesseract (importado só se modo = ocr/hybrid)
│   └── hybrid.py            # combina os dois (estratégia configurável)
├── tools/
│   ├── calibrate.py         # recorta templates e define ROIs a partir de prints
│   └── spike_input.py       # testa se o jogo aceita PostMessage (Fase 0)
├── assets/templates/        # ícones e textos recortados (Mystic, Covenant, botões, diálogos)
└── tests/fixtures/          # as 9 imagens enviadas viram casos de teste offline
```

### 1.1 Dependências por modo (instalação opcional via extras)

| Extra | Pacotes | Quando é necessário |
|---|---|---|
| núcleo (sempre) | `numpy`, `Pillow`, `PyYAML`, `pywin32` (ou só `ctypes`) | captura, input, logs |
| `[template]` | `opencv-python` | `detection.mode: template` ou `hybrid` |
| `[ocr]` | `rapidocr-onnxruntime` (só pip) **ou** `pytesseract` + binário do Tesseract | `detection.mode: ocr` ou `hybrid` |

`pip install .[template]`, `pip install .[ocr]` ou `pip install .[template,ocr]`.
Os imports de `cv2` e do OCR ficam **dentro** da fábrica de detectores. Se o modo escolhido pedir um pacote ausente, o programa para logo na inicialização com uma mensagem clara (ex.: "modo hybrid requer opencv-python: pip install .[template]").

---

## 2. Interação sem "sequestrar" o mouse

### 2.1 Backend principal: `postmessage`
- Envia `WM_LBUTTONDOWN` / `WM_LBUTTONUP` com coordenadas relativas à **área cliente** direto para o HWND da janela. O cursor não se move e a janela não precisa de foco.
- Scroll da lista: `WM_MOUSEWHEEL` no ponto da lista **ou** arraste simulado (`LBUTTONDOWN` → vários `WM_MOUSEMOVE` com `MK_LBUTTON` → `LBUTTONUP`). O spike decide qual dos dois o jogo aceita.
- **Risco:** muitos jogos leem input por Raw Input/DirectInput e ignoram mensagens da janela. Por isso a **Fase 0** existe.

### 2.2 Fallback: `mouse_borrow` (só se o PostMessage falhar)
- Usa `SendInput` real, mas **"pegando o mouse emprestado"**: espera o usuário ficar ocioso (`GetLastInputInfo` > X ms), salva a posição do cursor, ativa a janela, clica com trajetória Bézier curta, devolve o foco e restaura o cursor. Cada operação leva ~150–300 ms.
- Se o usuário mexer no mouse durante a operação, a ação é abortada e repetida depois.
- Ainda há interferência mínima, por isso é só plano B. Fallback aprovado pelo usuário. **Emulador está descartado.**

### 2.3 Coordenadas
- `SetProcessDpiAwareness(2)` na inicialização (evita deslocamento com escala do Windows ≠ 100%).
- Todas as posições são guardadas **normalizadas (0–1) em relação à área cliente**, calibradas em 1280×720. Na inicialização, o bot valida o tamanho da área cliente. Se for diferente, pode redimensionar via `SetWindowPos` (configurável) ou abortar.

---

## 3. Captura de tela

| Backend | Funciona com a janela atrás de outras? | Observação |
|---|---|---|
| `printwindow` (`PW_RENDERFULLCONTENT`) | Sim | Preferido; alguns jogos retornam preto, e o spike verifica isso |
| `wgc` (Windows Graphics Capture) | Sim | Robusto para janelas aceleradas; dependência extra opcional |
| `mss` | Não (captura a região da tela) | Simples; ok porque a janela fica visível |

Nenhum backend funciona com a janela **minimizada** (o jogo para de renderizar).

---

## 4. Reconhecimento da loja

### 4.1 Regiões de interesse (ROIs, normalizadas)
- **Cabeçalho:** texto "Secret Shop", gold e skystones.
- **Lista de itens:** de x≈0,33 a x≈0,98 e de y≈0,13 a y≈1,0. Cada linha tem ícone do vendedor, ícone do item, categoria/nome, preço e botão `1/1 Buy`.
- **Botão Refresh:** canto inferior esquerdo.
- **Diálogos:** "Buy / Would you like to purchase this product?" (imagem 5) e "Use Skystone to refresh?" (imagem 9).

### 4.2 Detector `template` (OpenCV)
- Templates recortados das suas imagens:
  - ícone **Mystic Medals** com "50";
  - ícone **Covenant Bookmarks** com "5";
  - texto de cada nome;
  - botão Buy ativo;
  - título "Secret Shop";
  - os dois diálogos.
- `cv2.matchTemplate` com `TM_CCOEFF_NORMED` em cor, limiar configurável (inicial 0,88), com supressão de duplicatas.
- Item encontrado em `(x, y)`: a linha é derivada por offset calibrado, e o botão Buy fica na mesma linha, à direita.
- **Estado comprado** (imagens 4 e 8): a linha inteira fica escurecida e o botão vira `0/1`. É detectado pela saturação/brilho médio (HSV) do botão. Verde saturado indica disponível, abaixo do limiar indica comprado. Não precisa de OCR.

### 4.3 Detector `ocr`
- Lê o texto de cada linha. Casa "Mystic Medals" / "Covenant Bookmarks" por similaridade (tolerância a erros de OCR, ex.: razão de Levenshtein ≥ 0,85).
- Lê `1/1` vs `0/1` e também gold e skystones do cabeçalho.
- Mais lento (~100–400 ms por captura) e sensível a fonte e fundo. Por isso o texto é recortado por linha antes do OCR.

### 4.4 Detector `hybrid` (estratégia configurável)
- `confirm` (padrão): o template acha candidatos (rápido) e o OCR confirma o nome. Exige os dois.
- `either`: aceita se qualquer um dos dois detectar. Maior recall, maior risco de falso positivo.
- A **verificação no diálogo de compra** (seção 5.2) é a última barreira contra compra errada em qualquer modo.

### 4.5 Leitura de gold/skystones (para o piso)
- Com OCR: leitura direta do cabeçalho.
- Só com template: **contabilidade interna**. O valor inicial vem do OCR, ou de templates de dígitos 0–9 (opção leve com OpenCV), ou é informado no `config.yaml`. Depois, o bot desconta 3 skystones por refresh e o preço de cada compra. Divergências são logadas sempre que houver leitura real disponível.

### 4.6 Rolagem e fim de lista
- O jogo volta a lista para o topo sozinho após cada refresh (confirmado). O bot só força o topo (scroll para cima até não mudar) na primeira iteração e depois de uma recuperação de erro.
- Varre: captura → detecta → rola uma quantidade **parcial e aleatória** (~55–75% da altura visível, com sobreposição para nenhuma linha ficar cortada) → repete.
- **Medição da rolagem:** segue trechos da coluna de ícones dos itens entre as capturas. Comparar a região inteira falhava quando várias linhas eram parecidas (mesmo preço, mesmo botão Buy): linhas se repetem a cada ~144px, e uma rolagem de 216px foi lida como 72px (6 de 136 iterações na sessão de 2026-11-13). A comparação de região ficou só como reserva.
- **Linha comprada sob a barra do topo:** ao rolar, a linha 0/1 de um alvo pode ficar meio escondida, com a moeda do preço fora da tela. Ícone de alvo sem moeda só conta como notificação se estiver **fora** da coluna de ícones da lista (x≈559). Isso vale para Mystic e Covenant. Além disso, uma "notificação" parada por 4s é ignorada com aviso, porque as reais animam e somem.
- **Fim da lista:** duas capturas consecutivas da ROI da lista praticamente idênticas (diferença média de pixels abaixo do limiar). Isso independe de quantos itens a loja tem.
- Linhas cortadas na borda são ignoradas naquele quadro e vistas inteiras no próximo, graças à sobreposição.

---

## 5. Máquina de estados

```
INIT ─► VALIDATE_SCREEN ─► ITERATION_START (delay inicial aleatório)
                               │
                               ▼
                         SCROLL_TO_TOP
                               │
                               ▼
         ┌───────────────► SCAN_VIEW ──── alvo disponível ───► BUY_FLOW ─┐
         │                     │                                         │
         │                fim da lista? ◄────────────────────────────────┘ (reescaneia a mesma tela)
         │              não │       │ sim
         └── SCROLL_DOWN ◄──┘       ▼
                            CHECK_STOP_CONDITIONS ──► STOP (resumo final)
                                    │
                                    ▼
                             REFRESH_FLOW ──► ITERATION_START
```

### 5.1 Em todo passo
- Antes de cada clique, confere que a tela esperada está presente (título "Secret Shop" ou o diálogo certo).
- Se não estiver: até N novas tentativas com espera. Persistindo, vai para **STOP por tela inesperada** com screenshot, beep/notificação e log. Casos típicos: desconexão, manutenção, popup de evento, "gold insuficiente".

### 5.2 BUY_FLOW
1. Screenshot "antes" (linha destacada com retângulo).
2. Clique randomizado no `Buy` da linha.
3. Aguarda o diálogo de compra (imagem 5), com timeout.
4. **Verifica o conteúdo do diálogo:** ícone/nome tem que ser o item esperado e o preço tem que bater (Mystic 280.000 / Covenant 184.000). Se não bater, clica em **Cancel** e registra o alerta.
5. Screenshot do diálogo e clique no `Buy` do diálogo.
6. Aguarda o diálogo fechar e confere a linha em estado **0/1 escurecido** (e queda de gold, se legível). Após a compra, o jogo mostra o item comprado como **notificação** no topo da tela. Ela nunca conta como linha da loja: toda linha detectada precisa ter a moeda do preço na posição fixa relativa ao ícone (`row.price_coin_search` no `layout.yaml`). A notificação é animada e o brilho dela cobre as linhas do topo (a linha comprada pode nem ser detectada durante a animação). Por isso, a verificação 0/1 só acontece depois que `notification_visible()` volta a ser falso **e** duas capturas seguidas da lista ficam praticamente iguais. Há timeout; se estourar, é tratado como tela inesperada.
7. Screenshot "depois", incrementa o contador do item e grava o evento no CSV.
8. Se a confirmação falhar: re-tenta a verificação. Se o botão ainda estiver `1/1`, tenta comprar de novo no máximo 1 vez, e depois para com alerta.

### 5.3 REFRESH_FLOW
1. Se `audit.save_every_shop: true`, salva as capturas da loja inteira já varrida, como prova de que os itens não estavam lá.
2. Clique randomizado em `Refresh`.
3. Aguarda o diálogo "Use Skystone to refresh?" (imagem 9) e clica em **Confirm**.
4. Aguarda a lista mudar em relação à captura anterior e registra `refresh_count += 1` e `skystones_spent += 3`.

### 5.4 Condições de parada (checadas a cada iteração)
- `refresh_count >= stop.max_refreshes`. O número de refreshes é **perguntado ao iniciar** cada sessão (dry-run e real), para não precisar editar o arquivo a cada vez. `--max-refreshes N` evita a pergunta; um valor em `stop.max_refreshes` no `config.yaml` vira a sugestão da pergunta (Enter aceita) e é o usado com `--yes`, que não pergunta nada e exige um dos dois.
- `skystones < stop.min_skystones` ou `gold < stop.min_gold` (incluindo o custo da próxima ação). Os pisos ficam no `config.yaml`. Um piso vazio **não impede** a execução: o bot roda sem aquele piso, mas avisa no log ao iniciar e, no modo real, também na tela de confirmação ("SIM").
- tecla de pânico (`Ctrl+F12` = parar, `Ctrl+F11` = pausar/retomar), registrada via `RegisterHotKey`, que funciona sem foco no jogo. `F12` sozinho já estava ocupado por outro programa no PC do usuário. Se a parada chega com um diálogo aberto, o bot clica em **Cancel** antes de parar.
- a lista não rola a partir do topo (uma loja sempre tem mais linhas do que cabem na tela). O bot tenta de novo e, persistindo, para com screenshot em vez de pular linhas. Antes de cada wheel, o bot envia um `WM_MOUSEMOVE` para a lista, porque o jogo rola o que está sob a última posição conhecida do ponteiro.
- compra não confirmada (linha não ficou 0/1): o bot para com alerta. É mais conservador que re-tentar.

Saldo: lido no topo da tela por templates de dígitos 0–9 com OpenCV (`vision/balance.py`, templates em `assets/templates/digits/`, cortados pelo `calibrate` a partir de `balance_sources` no `layout.yaml`). Na partida, o valor lido preenche `stop.initial_gold` / `stop.initial_skystones`; `--gold` / `--skystones` têm prioridade, e o `config.yaml` só é usado se a leitura falhar. Durante a sessão, o bot desconta `stop.refresh_cost` (3) por refresh e o `expected_price` do item por compra confirmada, e no modo real relê a tela após cada varredura: o saldo contabilizado acompanha a leitura só para baixo (leitura maior é logada e ignorada), então um erro de leitura nunca faz o bot passar de um piso.
- tela inesperada persistente

---

## 6. Randomização (comportamento humano)

| Elemento | Estratégia (valores iniciais, todos configuráveis) |
|---|---|
| Ponto do clique | Distribuição normal truncada dentro dos 60% centrais do botão; nunca o mesmo pixel |
| Duração do clique | 60–140 ms entre down e up |
| Delay inicial por iteração | Uniforme em 1,5–3,5 s, com cauda ocasional maior |
| Delay entre ações | Log-normal (mediana ~450 ms, raramente > 1,5 s) |
| Scroll | Quantidade e número de "passos" variáveis |
| Pausas longas | A cada 25–60 refreshes (sorteado), pausa de 1–5 min |
| "Hesitação" | ~5% das iterações com uma rolagem extra para cima/baixo antes do refresh |
| Teto de ritmo | Mínimo de X s por refresh, para não ficar mais rápido que um humano |

---

## 7. Auditoria e registros

- **Pasta por sessão:** `runs/2026-11-13_190500/`
  - `events.csv`: `timestamp, iteração, refresh_nº, evento, item, confiança_template, confiança_ocr, gold, skystones, arquivo_screenshot`
  - `purchases/`: `2026-11-13_19-07-42_covenant_before.png`, `..._dialog.png`, `..._after.png`, com **timestamp e contadores desenhados na imagem** (Pillow)
  - `shops/` (opcional): capturas JPEG de cada loja varrida antes do refresh, para conferir depois que nada foi perdido
  - `errors/`: screenshots de toda tela inesperada
  - `bot.log`: log detalhado
- **Status ao vivo no console:** refreshes, skystones gastos, gold gasto, Covenant comprados (bookmarks), Mystic comprados (medalhas), tempo de execução e média de refreshes por item.
- **Resumo final** ao parar, com o motivo da parada.

---

## 8. Exemplo de `config.yaml`

```yaml
window:
  title: "Epic Seven"
  client_size: [1280, 720]
  auto_resize: true

capture:
  backend: printwindow        # printwindow | wgc | mss

input:
  backend: postmessage        # postmessage | mouse_borrow
  scroll_method: wheel        # wheel | drag  (definido na Fase 0)
  borrow_idle_ms: 1500        # só para mouse_borrow

detection:
  mode: hybrid                # template | ocr | hybrid
  hybrid_strategy: confirm    # confirm | either
  template_threshold: 0.88
  ocr_engine: rapidocr        # rapidocr | tesseract
  ocr_similarity: 0.85

targets:
  - name: Covenant Bookmarks
    template: covenant_icon.png
    expected_price: 184000
  - name: Mystic Medals
    template: mystic_icon.png
    expected_price: 280000

humanize:
  iteration_delay_s: [1.5, 3.5]
  action_delay_median_ms: 450
  long_break_every: [25, 60]
  long_break_s: [60, 300]

stop:
  max_refreshes:               # vazio = perguntado ao iniciar; preenchido = sugestão da pergunta
  min_skystones: 3000          # vazio = sem piso (roda, mas avisa)
  min_gold: 2000000            # vazio = sem piso (roda, mas avisa)
  panic_key: Ctrl+F12
  pause_key: Ctrl+F11
  unexpected_screen_retries: 3

audit:
  save_purchases: true
  save_every_shop: true
  shop_jpeg_quality: 70

dry_run: false                # true = detecta e loga, mas não confirma compras/refresh
```

---

## 9. Fases de implementação

| Fase | Entrega | Critério de aceite |
|---|---|---|
| **0. Spike de viabilidade** | `spike_input.py` + teste dos backends de captura | Confirmar se o jogo aceita PostMessage (testar num elemento inofensivo: botão "?" e scroll da lista, **nunca** em Refresh/Buy) e qual captura não retorna preto. Define `input.backend` e `capture.backend`. **Resultado (2026-11-13):** `printwindow` funciona com a janela coberta (`mss` não). PostMessage funciona para **clique** (o "?" abriu a ajuda com o mouse parado), **wheel** (para baixo e para cima) e **drag**. A distância por passo de wheel varia (50–70px) e a lista para no fim, então cada rolagem é medida pelo deslocamento real da imagem, nunca assumida. `input.backend: postmessage`; `mouse_borrow` não é necessário |
| **1. Janela e captura** | `window.py`, `capture.py`, DPI awareness | Captura estável da área cliente com a janela sem foco |
| **2. Calibração** | `calibrate.py` | Recortar templates e ROIs a partir de prints reais do seu cliente |
| **3. Detecção offline** | `vision/*` + testes com as 9 imagens | 100% de acerto nas fixtures nos 3 modos: item, posição, estado 1/1 ou 0/1 e diálogos |
| **4. Fluxos com dry-run** | `input.py`, `BUY_FLOW`, `REFRESH_FLOW` | Em dry-run, abre o diálogo de compra e clica em **Cancel**; varre a lista até o fim corretamente |
| **5. Loop, parada e hotkeys** | máquina de estados, `hotkey.py` | Todas as condições de parada testadas, incluindo pânico no meio de um fluxo |
| **6. Auditoria** | `audit.py` | CSV, screenshots com timestamp e resumo final conferem com o que aconteceu |
| **7. Execução supervisionada** | — | Rodar com 10 refreshes (resposta à pergunta inicial), depois 50, conferindo os registros, antes de liberar sessões longas |

---

## 10. Riscos e mitigação

| Risco | Mitigação |
|---|---|
| Jogo ignora PostMessage | Fase 0 decide; fallback `mouse_borrow` (emulador descartado) |
| Captura preta em segundo plano | Testar `printwindow`, `wgc` e `mss` na Fase 0 |
| Compra do item errado | Verificação de ícone, nome e preço no diálogo antes de confirmar; senão, Cancel |
| Item visto, mas compra não efetivada | Verificação pós-compra (0/1 + gold) com re-tentativa e alerta |
| Item perdido na rolagem | Scroll com sobreposição + detecção de fim por diferença de imagem + `save_every_shop` para auditoria |
| Popups, desconexão, manutenção | Validação de tela antes de cada clique e STOP com screenshot |
| Escala do Windows / redimensionamento | DPI awareness, coordenadas normalizadas, validação do tamanho do cliente |
| Atualização visual do jogo | Recalibrar com `calibrate.py`; a detecção híbrida dá redundância |
| Detecção de automação | Randomização, teto de ritmo, pausas longas e limites de sessão (risco residual permanece) |

---

## 11. Pontos validados com o usuário (2026-11-13)

1. **Lista volta ao topo após refresh:** sim. O topo só é forçado na primeira iteração e após erro (seção 4.6).
2. **Fallback de input:** `mouse_borrow` é aceitável. Emulador **nunca**.
3. **Idioma do cliente:** sempre inglês. Templates de texto e OCR assumem inglês.
4. **Escala do Windows:** 100% (96 DPI medido na janela do jogo). Área cliente atual medida: 1283×722 (o bot ajusta para 1280×720 com `auto_resize`).
5. **Limites iniciais:** `max_refreshes: 10`, `min_skystones: 5000`, `min_gold: 5000000`.
6. **Refreshes e pisos (2026-12-10):** a quantidade de refreshes passa a ser perguntada no início de cada sessão, em vez de fixa no arquivo. Os pisos de skystones e gold continuam no `config.yaml`; se ficarem vazios, o bot roda mesmo assim, mas alerta o usuário.