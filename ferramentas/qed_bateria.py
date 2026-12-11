#!/usr/bin/env python3
"""QED Studio — bateria completa de testes neste computador (somente biblioteca padrão).

Roda em sequência e junta tudo num único .zip para enviar ao desenvolvedor:
  1. Diagnóstico (ambiente, instalação, testes automáticos, servidor, segurança, Lean, Mathlib)
  2. Verificação visual (todas as telas em 3 tamanhos de janela, com prints)
  3. Sala de Aula (código, conexão, status, recados, ajuda, trilha, segurança, carga de 40 alunos)
  4. (Windows) Janela própria: abre a janela do QED Studio com o motor WebView2 por alguns segundos

Uso:  python qed_bateria.py [--app CAMINHO\\lean_app.py] [--rapido] [--pular visual,sala,...]
No Windows, use "Bateria.bat". Leva de 10 a 25 minutos. Não mexe nos seus arquivos.
"""
import argparse, datetime, http.server, os, platform, shutil, subprocess, sys, tempfile, threading, time, zipfile

IS_WIN = os.name == "nt"
SO = "windows" if IS_WIN else "linux"
HERE = os.path.dirname(os.path.abspath(__file__))


def rodar(nome, args, pasta, limite):
    log = os.path.join(pasta, "log-%s.txt" % nome)
    print("\n" + "=" * 70 + "\n▶ %s (pode levar até %d min)\n" % (nome, limite // 60) + "=" * 70, flush=True)
    t = time.time()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    with open(log, "w", encoding="utf-8") as f:
        try:
            p = subprocess.Popen([sys.executable, "-X", "utf8"] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=env, cwd=pasta)
            fim = t + limite
            for line in p.stdout:
                f.write(line)
                print("   " + line.rstrip()[:160], flush=True)
                if time.time() > fim:
                    p.kill()
                    f.write("\n[bateria] tempo limite atingido\n")
                    break
            rc = p.wait(timeout=30)
        except Exception as e:
            f.write("\n[bateria] erro: %s\n" % e)
            rc = -1
    return rc, time.time() - t


def achar(nome):
    for d in (HERE, os.path.join(HERE, "ferramentas")):
        p = os.path.join(d, nome)
        if os.path.isfile(p):
            return p
    return None


def achar_lancador(app):
    cands = []
    if app:
        cands.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(app))), "QED Studio.exe"))
    cands += [os.path.join(os.environ.get("ProgramFiles", ""), "QED Studio", "QED Studio.exe"), os.path.join(HERE, "QED Studio.exe"),
              os.path.join(os.path.dirname(HERE), "QED Studio.exe")]
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def teste_janela(pasta, app):
    """Abre a janela própria (WebView2) por alguns segundos numa página de teste e confere se ela abriu."""
    linhas = ["# Janela própria (WebView2)", ""]
    exe = achar_lancador(app)
    if not exe:
        linhas.append("PULOU: não encontrei o QED Studio.exe (instalado ou portátil).")
        return "PULOU", linhas
    html = ("<!doctype html><meta charset=utf-8><title>teste</title><body style='font:24px sans-serif;background:#1b1a2b;color:#fff;display:grid;place-items:center;height:100vh;margin:0'>"
            "<div>QED Studio — teste da janela própria ✔<br><small id=s></small></div>"
            "<script>document.getElementById('s').textContent='JavaScript ok · '+navigator.userAgent.match(/Edg\\/[0-9.]+/);"
            "fetch('/ok?ua='+encodeURIComponent(navigator.userAgent))</script>").encode("utf-8")
    vistos = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            vistos.append(self.path)
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/" % srv.server_address[1]
    dados = tempfile.mkdtemp(prefix="qed-janela-")
    flag = os.path.join(dados, "qed-janela.ok")
    print("\n▶ Janela própria: uma janela do QED Studio vai abrir por ~8 segundos. Não precisa fazer nada.", flush=True)
    t = time.time()
    p = subprocess.Popen([exe, "--janela", url, dados])
    rc = None
    while time.time() - t < 30:
        rc = p.poll()
        if rc is not None or (os.path.exists(flag) and any(v.startswith("/ok") for v in vistos)):
            break
        time.sleep(0.2)
    abriu = os.path.exists(flag)
    js = [v for v in vistos if v.startswith("/ok")]
    tempo = time.time() - t
    if rc is None:
        time.sleep(5)
        p.terminate()
        try:
            p.wait(10)
        except Exception:
            p.kill()
    srv.shutdown()
    shutil.rmtree(dados, ignore_errors=True)
    motivo = {3: "WebView2 não encontrado neste Windows", 4: "WebView2 não respondeu ou falhou ao criar a janela"}.get(rc, "código de saída %s" % rc)
    linhas += ["- Lançador: %s" % exe, "- Janela criada: %s" % ("sim" if abriu else "não"),
               "- Página carregada e JavaScript rodou: %s" % ("sim" if js else "não"),
               "- Navegador interno: %s" % (js[0].split("ua=")[-1][:200] if js else "—"),
               "- Tempo até carregar: %.1f s" % tempo, "- Saída do processo: %s" % ("continuava aberto (ok)" if rc is None else motivo)]
    estado = "PASSOU" if abriu and js else "FALHOU"
    linhas.append("")
    linhas.append("**Resultado: %s**%s" % (estado, "" if estado == "PASSOU" else " — o app usa a janela do Edge como alternativa."))
    return estado, linhas


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Bateria completa de testes do QED Studio")
    ap.add_argument("--app", help="caminho do lean_app.py")
    ap.add_argument("--rapido", action="store_true", help="versões mais curtas do diagnóstico e do visual")
    ap.add_argument("--pular", default="", help="partes a pular, separadas por vírgula: diagnostico,visual,sala,janela")
    ap.add_argument("--saida", default="", help="onde criar a pasta do resultado (padrão: pasta atual)")
    a = ap.parse_args()
    pular = {x.strip() for x in a.pular.split(",") if x.strip()}
    carimbo = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    base = os.path.abspath(a.saida or os.getcwd())
    pasta = os.path.join(base, "qed-bateria-%s-%s" % (SO, carimbo))
    os.makedirs(pasta, exist_ok=True)
    extra = (["--app", a.app] if a.app else [])
    print("QED Studio — bateria completa (%s)\nResultado em: %s" % (platform.platform(), pasta))
    partes = []
    t0 = time.time()
    plano = [("diagnostico", "qed_diagnostico.py", (["--rapido"] if a.rapido else []), 1500),
             ("visual", "qed_visual.py", (["--rapido"] if a.rapido else []), 1800),
             ("sala", "qed_teste_sala.py", ["--local"], 600)]
    for nome, script, args, limite in plano:
        if nome in pular:
            partes.append((nome, "PULOU", 0, "pulado a pedido"))
            continue
        sp = achar(script)
        if not sp:
            partes.append((nome, "FALTOU", 0, "%s não está ao lado deste arquivo" % script))
            continue
        rc, dt = rodar(nome, [sp] + args + extra + ["--saida", pasta], pasta, limite)
        partes.append((nome, "OK" if rc == 0 else "COM FALHAS (código %s)" % rc, dt, ""))
    if IS_WIN and "janela" not in pular:
        try:
            est, linhas = teste_janela(pasta, a.app)
        except Exception as e:
            est, linhas = "FALHOU", ["# Janela própria", "", "erro: %s" % e]
        with open(os.path.join(pasta, "qed-janela-windows.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(linhas) + "\n")
        partes.append(("janela própria", est, 0, ""))
        print("   janela própria: %s" % est)
    resumo = ["# Bateria completa — QED Studio (%s)" % SO, "", "Gerado em %s · duração total %.0f min" % (
        datetime.datetime.now().strftime("%d/%m/%Y %H:%M"), (time.time() - t0) / 60), "", "| Parte | Resultado | Tempo |", "|---|---|---|"]
    resumo += ["| %s | %s | %s |" % (n, e, ("%.0f s" % d) if d else "—") for n, e, d, _ in partes]
    resumo += ["", "Arquivos desta pasta: relatórios .md de cada parte, logs (log-*.txt) e as capturas de tela (qed-visual-%s)." % SO,
               "", "## Para conferir com os olhos (o script não consegue)", "",
               "- [ ] A janela do QED Studio abre sem a barra do Edge (janela própria) e o ícone aparece na barra de tarefas.",
               "- [ ] Instalar a Mathlib pelo 🩺 Check-up mostra o progresso (⏳ tempo e GB) e termina.",
               "- [ ] Sala de Aula com DOIS computadores: rode Sala-Professor num e Sala-Aluno no outro (relatórios separados)."]
    with open(os.path.join(pasta, "RESUMO.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(resumo) + "\n")
    z = pasta + ".zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for r, _, fs in os.walk(pasta):
            for fn in fs:
                if fn.endswith(".zip") and "visual" in fn:
                    continue  # as capturas já estão na pasta; evita zip dentro de zip
                p = os.path.join(r, fn)
                zf.write(p, os.path.relpath(p, base))
    print("\n" + "=" * 70)
    for n, e, d, obs in partes:
        print("  %-16s %s %s" % (n, e, obs))
    print("=" * 70 + "\nPRONTO. Envie este arquivo ao desenvolvedor:\n  %s\n" % z)


if __name__ == "__main__":
    main()
