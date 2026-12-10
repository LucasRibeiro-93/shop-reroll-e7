# Secret Shop Bot (Epic Seven, PC)

Automatiza o refresh do Secret Shop no cliente oficial de PC do Epic Seven e compra **Covenant Bookmarks** e
**Mystic Medals** quando aparecem.

- Roda com o jogo **atrás de outras janelas**: o bot não move o seu mouse nem precisa de foco, então dá para
  continuar usando o PC.
- Para sozinho pelo número de refreshes, pelos pisos de skystones/gold, por tela inesperada ou pela tecla de pânico.
- Registra tudo: log, CSV de eventos e capturas de cada compra e de cada loja varrida.

> **Aviso:** automação vai contra os Termos de Serviço do jogo e pode levar a punições na conta. O bot usa
> pausas e cliques aleatórios, mas isso não elimina o risco. Use por sua conta e risco. O software é
> fornecido "como está", sem garantia (veja [LICENSE](LICENSE)).

## Requisitos

| | |
|---|---|
| Sistema | Windows 10 ou 11 |
| Python | 3.11 ou mais novo ([python.org](https://www.python.org/downloads/); na instalação, marque **Add python.exe to PATH**) |
| Idioma do jogo | **Inglês** (os templates reconhecem os textos em inglês) |
| Escala do Windows | **100%** (Configurações → Sistema → Tela → Escala) |
| Janela do jogo | Modo janela. O bot ajusta a área do jogo para 1280×720 sozinho (`window.auto_resize`) |

Na primeira execução, os arquivos `.bat` criam um ambiente Python na pasta `.venv` e baixam as dependências
(numpy, OpenCV, Pillow, PyYAML). Isso precisa de internet e leva alguns minutos só nessa primeira vez.

## Instalação

1. Baixe o `secret-shop-bot-vX.Y.Z.zip` na página de [Releases](../../releases) (não o "Source code").
2. Extraia numa pasta sua, por exemplo `C:\Jogos\secret-shop-bot`. Evite rodar de dentro do zip.

## Como usar

Abra o jogo na tela do **Secret Shop**, sem nenhum diálogo aberto. Ele pode ficar atrás de outras janelas,
mas **não minimizado**. Depois, siga esta ordem:

| Passo | Arquivo | O que faz |
|---|---|---|
| 1 | `run_check.bat` | Captura a tela uma vez e mostra o que o bot enxerga (tela, alvos, confiança). Salva uma imagem anotada em `runs\`. **Não clica em nada.** |
| 2 | `run_dryrun.bat` | Roda o loop completo sem gastar nada: abre os diálogos de compra e de refresh e clica em **Cancel**. |
| 3 | `run_bot.bat` | **Modo real: gasta skystones e gold.** Mostra um resumo e só começa depois que você digitar `SIM`. |

Ao iniciar, o bot pergunta **quantos refreshes fazer** nesta sessão. Comece com poucos (10, depois 50) e confira
os registros antes de sessões longas.

### Teclas

Funcionam com qualquer janela em foco:

- **Ctrl+F12**: parar. Se houver um diálogo aberto, o bot clica em Cancel antes de parar.
- **Ctrl+F11**: pausar / retomar.
- **Ctrl+C** na janela do bot também para.

### Saldo

O bot lê o gold e os skystones no topo da tela do jogo ao iniciar e confere de novo durante a sessão. Se a
leitura falhar, informe o saldo à mão: `run_bot.bat --gold 40000000 --skystones 20000`.

## Configuração (`config.yaml`)

O que normalmente vale a pena ajustar fica na seção `stop`:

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
- Os itens comprados ficam em `targets`. Os ritmos e as pausas ficam em `humanize`.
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

**"janela não encontrada"**: o título da janela precisa ser exatamente `Epic Seven`. Se for diferente, ajuste
`window.title` ou use `window.title_match: contains`.

**A captura veio preta**: o jogo está minimizado. Ele pode ficar atrás de outras janelas, mas não minimizado.

**O `run_check.bat` não acha os alvos, ou a confiança está baixa**: confira o idioma (inglês), a escala do
Windows (100%) e se a área do jogo é 1280×720. Filtros que alteram a imagem **do jogo**, como NVIDIA Freestyle,
ReShade e Auto HDR do Windows 11, também atrapalham, porque o bot reconhece ícones e cores pelos pixels.

**HDR no monitor**: o bot captura a imagem que a própria janela do jogo desenha, antes da conversão para HDR.
Por isso o HDR do monitor, a Luz Noturna e os perfis de cor normalmente não afetam nada. Para confirmar no seu
PC, rode o `run_check.bat` com o HDR ligado e desligado e compare as confianças no log
(`alvo: ... confiança=0.9x`).

**O bot não clica, ou a lista não rola**: alguns PCs não aceitam cliques enviados direto para a janela. Tente
`input.backend: mouse_borrow` no `config.yaml`. Nesse modo, o bot usa o seu mouse por um instante quando ele fica
parado por `borrow_idle_ms`.

## Licença

[MIT](LICENSE).
