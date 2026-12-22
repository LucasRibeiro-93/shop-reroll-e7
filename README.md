# Secret Shop Bot (Epic Seven, PC)

Automatiza o refresh do Secret Shop no cliente oficial de PC do Epic Seven e compra **Covenant Bookmarks** e
**Mystic Medals** quando aparecem.

- Roda com o jogo **atrás de outras janelas**: o bot não move o seu mouse nem precisa de foco, então dá para
  continuar usando o PC.
- Para sozinho pelo número de refreshes, pelos pisos de skystones/gold, por tela inesperada ou pela tecla de pânico.
- Registra tudo: log, CSV de eventos e capturas de cada compra e de cada loja varrida.
- Tem uma interface com verificação do sistema, teste sem gastar e log ao vivo. Também roda pela linha de
  comando.

> **Aviso:** automação vai contra os Termos de Serviço do jogo e pode levar a punições na conta. O bot usa
> pausas e cliques aleatórios, mas isso não elimina o risco. Use por sua conta e risco. O software é
> fornecido "como está", sem garantia (veja [LICENSE](LICENSE)).

## Requisitos

| | |
|---|---|
| Sistema | Windows 10 ou 11, com o **Microsoft Edge WebView2** (já vem no Windows 11 e nos Windows 10 atualizados; veja Problemas comuns) |
| Idioma do jogo | **Inglês** (os templates reconhecem os textos em inglês) |
| Escala do Windows | **100%** (Configurações → Sistema → Tela → Escala) |
| Janela do jogo | Modo janela. O bot ajusta a área do jogo para 1280×720 sozinho (`window.auto_resize`) |

Não precisa instalar Python nem nada mais: o executável já leva tudo.

## Instalação

1. Baixe o `secret-shop-bot-vX.Y.Z-windows.zip` na página de [Releases](../../releases).
2. Extraia numa pasta sua, por exemplo `C:\Jogos\SecretShopBot`. Não rode de dentro do zip.
3. Para atualizar, extraia a versão nova **por cima** da mesma pasta: as suas configurações (`config.yaml`,
   `interface.json`) e os registros (`runs\`) continuam lá.

Na primeira vez, o Windows pode mostrar **"O Windows protegeu o computador"** (SmartScreen), porque o
executável não tem assinatura digital paga. Clique em **Mais informações** → **Executar assim mesmo**. Se o
antivírus colocar o arquivo em quarentena, é um falso positivo comum em programas que capturam a tela e enviam
cliques; o código é aberto e o executável é gerado pelo GitHub Actions a partir dele (veja
`.github/workflows/release.yml`). Se preferir, use a versão com Python (abaixo).

## Como usar

Abra o jogo na tela do **Secret Shop**, sem nenhum diálogo aberto. Ele pode ficar atrás de outras janelas,
mas **não minimizado**. Depois, dê dois cliques em **`SecretShopBot.exe`**.

A coluna da esquerda tem as três etapas, uma embaixo da outra, cada uma com o seu botão. O cartão com a
borda azul e a etiqueta **Próximo** é o passo recomendado; os outros mostram a situação da etapa ("Sistema
pronto", "Feito 14:32", "Rodando…"). Nenhuma etapa fica trancada. Embaixo das etapas aparecem os pisos em uso;
**Ajustar** abre a aba **Configurações**, onde ficam os refreshes, os pisos, os itens e o **Avançado** (envio de
cliques e saldo digitado à mão).

| Etapa (botão) | O que faz |
|---|---|
| **1 · Verificar sistema** (Verificar agora) | Confere tudo sem clicar no jogo: componentes, janela, escala do Windows, tamanho da área do jogo, captura, tela do Secret Shop, saldo, teclas de atalho e pisos. O resultado aparece na aba **Verificação**, com "O que fazer" embaixo de cada problema e uma imagem do que o bot enxerga (verde = alvo disponível). |
| **2 · Teste sem gastar** (Testar N refreshes) | Roda o loop completo sem gastar nada: abre os diálogos de compra e de refresh e clica em **Cancel**. Use poucos refreshes (3 a 5). |
| **3 · Rodar de verdade** (Rodar N refreshes) | **Gasta skystones e gold.** Mostra um resumo (saldo, limite, pisos, itens) e só começa depois da sua confirmação. |

Toda etapa refaz a verificação antes de começar. O modo real não é bloqueado sem o teste, mas a janela avisa
enquanto você não rodar um teste sem erro com a configuração atual. Mudar os itens ou o envio de cliques
conta como outra configuração.

Durante a sessão, a aba **Sessão** mostra o progresso, o tempo, o saldo, os gastos e os itens comprados, com os
botões **Pausar** e **Parar**. Fechar a janela com o bot rodando pergunta antes e para o bot com segurança. O
registro aparece ao vivo embaixo (**Detalhado** mostra tudo). Se o bot parar por erro,
**Abrir relatório de erro** abre a pasta com as capturas e os detalhes para análise.

Comece com poucos refreshes (10, depois 50) e confira os registros antes de sessões longas.

**Arte no topo (opcional):** se existir uma pasta `arte\` ao lado do programa com um `fundo.webp`, `fundo.gif`,
`fundo.png` ou `fundo.jpg` (até 12 MB), ele aparece animado no topo da coluna da esquerda. O programa não traz
nenhuma arte; use uma imagem sua.

### Com Python (a partir do código)

O `secret-shop-bot-vX.Y.Z.zip` da release traz o código e os arquivos `.bat`. Precisa do Python 3.11 ou mais
novo ([python.org](https://www.python.org/downloads/); na instalação, marque **Add python.exe to PATH**). Na
primeira execução, os `.bat` criam um ambiente Python na pasta `.venv` e baixam as dependências (numpy, OpenCV,
Pillow, PyYAML e, para a interface, pywebview), o que precisa de internet e leva alguns minutos.

O `run_gui.bat` abre a mesma interface do executável. Os outros rodam pela linha de comando, sem interface:

| Arquivo | O que faz |
|---|---|
| `run_check.bat` | Captura a tela uma vez e mostra o que o bot enxerga. Salva uma imagem anotada em `runs\`. **Não clica em nada.** |
| `run_dryrun.bat` | Teste sem gastar. |
| `run_bot.bat` | **Modo real.** Pergunta quantos refreshes fazer, mostra um resumo e só começa depois que você digitar `SIM`. |

### Teclas

Funcionam com qualquer janela em foco:

- **Ctrl+F12**: parar. Se houver um diálogo aberto, o bot clica em Cancel antes de parar.
- **Ctrl+F11**: pausar / retomar.
- **Ctrl+C** na janela do bot (linha de comando) também para.

### Saldo

O bot lê o gold e os skystones no topo da tela do jogo ao iniciar e confere de novo durante a sessão. Se a
leitura falhar, informe o saldo à mão: na interface, em **Avançado**; na linha de comando,
`run_bot.bat --gold 40000000 --skystones 20000`.

## Configuração (`config.yaml`)

Na primeira execução o bot cria o `config.yaml` copiando o `config.example.yaml`. As suas mudanças ficam no
`config.yaml`, que não vem no zip: extrair uma versão nova por cima da pasta não apaga as suas configurações.

Na interface, **Salvar como padrão** grava no `config.yaml` os refreshes do modo real, os pisos e o envio de
cliques, sem mexer no resto do arquivo (a versão anterior fica em `config.yaml.bak`). Os refreshes do teste e
os itens marcados ficam em `interface.json`. O saldo digitado à mão nunca é salvo.

Para editar à mão, o que normalmente vale a pena ajustar fica na seção `stop`:

```yaml
stop:
  max_refreshes:        # vazio = o bot pergunta ao iniciar; preenchido = vira a sugestão da pergunta
  min_skystones: 3000   # o bot nunca deixa os skystones caírem abaixo disso
  min_gold: 2000000     # nem o gold
  panic_key: Ctrl+F12
  pause_key: Ctrl+F11
```

- Se `min_skystones` ou `min_gold` ficar **vazio**, o bot roda mesmo assim, mas avisa que não há piso e que
  pode gastar até acabar.
- Os itens que o bot sabe comprar ficam em `targets`. Os ritmos e as pausas ficam em `humanize`.
- Uma chave escrita errado faz o bot recusar o arquivo e dizer qual é a chave. Isso evita que um erro de
  digitação volte para o valor padrão sem você perceber.

Os `.bat` aceitam os mesmos argumentos da linha de comando, por exemplo `run_bot.bat --max-refreshes 100` ou
`run_bot.bat --yes --max-refreshes 100` (sem nenhuma pergunta). Para ver todos:
`.venv\Scripts\python.exe main.py --help`.

## Registros

Cada sessão cria uma pasta `runs\AAAA-MM-DD_HHMMSS\` com:

- `bot.log`: o log completo;
- `events.csv`: um evento por linha (refresh, compra, saldo);
- `summary.txt`: o resumo final (refreshes, gastos, itens comprados);
- `purchases\` e `shops\`: capturas de cada compra e de cada loja varrida, para conferir depois que nada foi perdido;
- `errors\`: capturas e detalhes quando o bot para por erro.

## Problemas comuns

**A interface não abre**: veja o `gui_erro.txt` na pasta do bot. Se o executável sumir logo depois de
baixado, o antivírus o removeu (veja Instalação). Se a mensagem falar do **WebView2**, instale o "Evergreen
Bootstrapper" em [developer.microsoft.com/microsoft-edge/webview2](https://developer.microsoft.com/microsoft-edge/webview2/)
(é da Microsoft, gratuito, e é o mesmo componente que o Teams e o Outlook novos usam).

**"janela não encontrada"**: o título da janela precisa ser exatamente `Epic Seven`. Se for diferente, ajuste
`window.title` ou use `window.title_match: contains`.

**A captura veio preta**: o jogo está minimizado. Ele pode ficar atrás de outras janelas, mas não minimizado.

**A verificação não acha os alvos, ou a confiança está baixa**: confira o idioma (inglês), a escala do
Windows (100%) e se a área do jogo é 1280×720. Filtros que alteram a imagem **do jogo**, como NVIDIA Freestyle,
ReShade e Auto HDR do Windows 11, também atrapalham, porque o bot reconhece ícones e cores pelos pixels.

**HDR no monitor**: o bot captura a imagem que a própria janela do jogo desenha, antes da conversão para HDR.
Por isso o HDR do monitor, a Luz Noturna e os perfis de cor normalmente não afetam nada. Para confirmar no seu
PC, rode **Verificar sistema** com o HDR ligado e desligado e compare as confianças no log
(`alvo: ... confiança=0.9x`).

**O bot não clica, ou a lista não rola**: alguns PCs não aceitam cliques enviados direto para a janela. Tente
`input.backend: mouse_borrow` no `config.yaml`. Nesse modo, o bot usa o seu mouse por um instante quando ele fica
parado por `borrow_idle_ms`.

## Licença

[MIT](LICENSE).
