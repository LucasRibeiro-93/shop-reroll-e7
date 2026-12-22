// Prévia da interface sem Python: abra secret_shop_bot/gui/ui/index.html?mock=<cena> no navegador.
// Cenas: inicio | verificado | falha | testando | confirmar | real | erro
"use strict";
(function () {
  const scene = (new URLSearchParams(location.search).get("mock") || "inicio");
  const now = new Date();
  const stamp = now.toISOString().slice(0, 10) + " 14:32";
  const ok = (label, message = "") => ({ label, status: "ok", message, hint: "" });
  const checksOk = [
    ok("Componentes instalados", "detecção: template"), ok("Janela do jogo encontrada", "'Epic Seven'"),
    ok("Escala do Windows em 100%"), ok("Área do jogo em 1280×720"), ok("Captura da tela", "printwindow"),
    ok("Jogo na tela do Secret Shop"), ok("Saldo lido na tela", "gold 41.250.000 · skystones 18.432"),
    ok("Teclas de atalho livres", "Ctrl+F12 · Ctrl+F11"), ok("Pisos definidos", "skystones 3.000 · gold 2.000.000"),
  ];
  const checksFail = checksOk.slice(0, 5).concat([
    { label: "Jogo na tela do Secret Shop", status: "fail", message: "tela não reconhecida", hint: "Abra o Secret Shop no jogo e feche diálogos abertos" },
    { label: "Saldo lido na tela", status: "warn", message: "não consegui ler o gold", hint: "Informe o saldo em Configurações → Avançado" },
  ]);
  const session = (mode, extra = {}) => Object.assign({
    mode, state: "Rodando", refreshes: 37, max: mode === "test" ? 50 : 200, skystones: 18321, gold: 40_970_000,
    skystones_spent: 111, gold_spent: mode === "test" ? 0 : 280_000, bought: { "Covenant Bookmarks": mode === "test" ? 0 : 1, "Mystic Medals": 0 },
    cancelled: 2, elapsed_s: 754, elapsed: "0h12m34s", summary: [], finished: false, dir: "runs/x", report: null,
    running: true, paused: false, stopping: false,
  }, extra);
  const base = {
    busy: false, active: null, active_text: "", verify: null, dry_done: null, next: "verify",
    banner: { kind: "warn", text: "Você ainda não rodou o teste sem gastar com esta configuração. Recomendado antes do modo real." },
    checks: [], image_seq: 0, has_image: false, session: null, confirm: null, close_prompt: false, closing: false,
    notice: null, tab: { name: "diagnostico", seq: 0 },
  };
  const scenes = {
    inicio: {},
    config: { tab: { name: "config", seq: 1 } },
    verificado: { verify: "ok", next: "test", checks: checksOk, image_seq: 1, has_image: true,
      banner: { kind: "ok", text: "Sistema pronto. Próximo passo: Teste sem gastar." } },
    falha: { verify: "fail", checks: checksFail, image_seq: 1, has_image: true,
      banner: { kind: "error", text: "Jogo na tela do Secret Shop: tela não reconhecida. Abra o Secret Shop no jogo e feche diálogos abertos." } },
    testando: { busy: true, active: "test", active_text: "Rodando…", verify: "ok", next: "test", checks: checksOk,
      session: session("test"), tab: { name: "sessao", seq: 1 } },
    confirmar: { busy: true, active: "real", active_text: "Confirmando…", verify: "ok", dry_done: stamp, next: "real",
      checks: checksOk, banner: { kind: "ok", text: `Teste sem gastar feito com esta configuração em ${stamp}.` },
      confirm: { dry_done: false, lines: [
        "Saldo agora: gold 41.250.000 (lido na tela) · skystones 18.432 (lido na tela)",
        "Refreshes: 200 (até 600 skystones)", "Para antes de deixar skystones abaixo de 3.000",
        "ATENÇÃO: sem piso de gold, o bot pode gastar até acabar",
        "Compra: Covenant Bookmarks (184.000 gold); Mystic Medals (280.000 gold)", "Parar a qualquer momento: botão Parar ou Ctrl+F12"] } },
    real: { busy: true, active: "real", active_text: "Rodando…", verify: "ok", dry_done: stamp, next: "real", checks: checksOk,
      banner: { kind: "ok", text: `Teste sem gastar feito com esta configuração em ${stamp}.` },
      session: session("real", { paused: true, state: "Pausado (Retomar ou Ctrl+F11)" }), tab: { name: "sessao", seq: 1 } },
    erro: { verify: "ok", dry_done: stamp, next: "real", checks: checksOk,
      banner: { kind: "error", text: "O bot parou por erro: tela inesperada (3 tentativas). Detalhes em Abrir relatório de erro." },
      session: session("real", { running: false, state: "Parou por erro", report: "runs/x/errors", finished: true,
        summary: ["Motivo: tela inesperada (3 tentativas)", "Refreshes: 37 · skystones gastos 111 · gold gasto 280.000",
                  "Comprados: Covenant Bookmarks ×1 (5 bookmarks)", "Tempo: 0h12m34s"] }), tab: { name: "sessao", seq: 1 } },
  };
  const state = Object.assign({}, base, scenes[scene] || {});
  const logs = [
    [1, 20, "13:47:02 INFO    pronto. Abra o jogo na tela do Secret Shop e clique em Verificar agora"],
    [2, 20, "13:47:10 INFO    verificando o sistema (nada é clicado)"],
    [3, 10, "13:47:10 DEBUG   DPI awareness: per-monitor v2"],
    [4, 30, "13:47:11 WARNING [aviso] Teste sem gastar: ainda não feito com esta configuração"],
    [5, 20, "13:47:11 INFO    [ok] Saldo lido na tela: gold 41.250.000 · skystones 18.432"],
    [6, 40, "13:52:40 ERROR   tela inesperada: diálogo desconhecido"],
  ];
  const thumb = (() => {
    const c = document.createElement("canvas"); c.width = 640; c.height = 360;
    const g = c.getContext("2d"); g.fillStyle = "#1b2433"; g.fillRect(0, 0, 640, 360);
    g.strokeStyle = "#34D399"; g.lineWidth = 3; g.strokeRect(80, 90, 220, 60); g.strokeRect(80, 230, 220, 60);
    g.strokeStyle = "#888"; g.strokeRect(340, 160, 220, 60);
    g.fillStyle = "#A7ABB5"; g.font = "16px sans-serif"; g.fillText("captura anotada (simulada)", 230, 30);
    return c.toDataURL("image/jpeg");
  })();
  window.MOCK_API = {
    initial: async () => ({
      version: "0.4.0",
      form: { test_refreshes: "5", real_refreshes: "200", min_skystones: "3000", min_gold: "", targets: ["Covenant Bookmarks", "Mystic Medals"],
              backend: "postmessage", gold: "", skystones: "" },
      targets: [{ name: "Covenant Bookmarks", price: 184000 }, { name: "Mystic Medals", price: 280000 }],
      backends: { postmessage: "Direto na janela (padrão)", mouse_borrow: "Usando o mouse por um instante" },
      keys: { panic: "Ctrl+F12", pause: "Ctrl+F11" },
    }),
    poll: async (since) => ({ logs: logs.filter(l => l[0] > since), state }),
    start: async () => ({ ok: true, error: "" }), confirm: async () => {}, pause: async () => {}, stop: async () => {},
    save: async () => ({ ok: true, error: "" }), open: async () => {}, close: async () => {}, copy: async () => true,
    image: async () => thumb,
    art: async () => (new URLSearchParams(location.search).has("semarte") ? null : "../../../arte/fundo.webp"),
  };
})();
