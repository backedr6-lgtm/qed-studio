#!/usr/bin/env python3
"""QED Studio — diagnóstico automático (somente biblioteca padrão do Python 3.8+).

Roda uma bateria de testes neste computador e grava um relatório em Markdown para você enviar ao desenvolvedor.
NÃO altera seus arquivos: usa uma pasta de trabalho temporária e não instala nada.

Uso:
    python qed_diagnostico.py                 (procura o app instalado ou ao lado deste arquivo)
    python qed_diagnostico.py --app CAMINHO\\lean_app.py
    python qed_diagnostico.py --rapido        (pula os testes mais demorados do Lean/Mathlib)
No Windows com o QED Studio instalado, use o arquivo "Diagnostico.bat" (usa o Python que vem junto do programa).
"""
import argparse, ctypes, datetime, importlib.util, json, os, platform, re, shutil, socket, subprocess, sys, tempfile, threading, time, traceback
import urllib.error, urllib.request

IS_WIN = os.name == "nt"
T0 = time.time()
ROWS = []          # (fase, item, estado, detalhe)
EXTRA = []         # blocos de texto para o relatório
TIMES = {}


def reg(fase, item, estado, detalhe=""):
    ROWS.append((fase, item, estado, str(detalhe).strip()))
    mark = {"PASSOU": "✔", "FALHOU": "✖", "PULOU": "○", "AVISO": "⚠"}.get(estado, "?")
    try:
        print("  %s %s — %s %s" % (mark, item, estado, ("(" + str(detalhe).strip().splitlines()[0][:110] + ")") if detalhe else ""))
    except Exception:
        pass


def titulo(t):
    print("\n== %s ==" % t)


def sh(cmd, timeout=60, shell=False, env=None):
    """Executa um comando e devolve (código, saída). Nunca levanta exceção."""
    try:
        kw = {}
        if IS_WIN:
            kw["creationflags"] = 0x08000000
        p = subprocess.run(cmd, shell=shell, capture_output=True, timeout=timeout, env=env, **kw)
        out = (p.stdout or b"") + (p.stderr or b"")
        return p.returncode, out.decode("utf-8", "replace").strip()
    except subprocess.TimeoutExpired:
        return -1, "(tempo esgotado após %ss)" % timeout
    except Exception as e:
        return -2, "(não executou: %s)" % e


def http(base, path, body=None, headers=None, timeout=60, method=None):
    h = {}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["content-type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(base + path, data=data, headers=h, method=method)
    try:  # sem proxy: o app é local (127.0.0.1) e um proxy da rede atrapalharia o teste
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return -1, str(e).encode()


def jhttp(base, path, body=None, **kw):
    code, raw = http(base, path, body, **kw)
    try:
        return code, json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return code, {"_raw": raw[:300].decode("utf-8", "replace")}


# --------------------------------------------------------------------------------------------- fases
def fase_ambiente(app_dir):
    titulo("Fase 0 — Ambiente")
    F = "0 Ambiente"
    info = {
        "Sistema": platform.platform(), "Arquitetura": platform.machine(), "Python": "%s (%s)" % (sys.version.split()[0], sys.executable),
        "Usuário": os.environ.get("USERNAME") or os.environ.get("USER") or "?", "Home": os.path.expanduser("~"),
        "Idioma": os.environ.get("LANG") or os.environ.get("LC_ALL") or "", "Pasta do app": app_dir,
    }
    try:
        if IS_WIN:
            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = MS(); m.l = ctypes.sizeof(MS); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            info["RAM"] = "%.1f GB total, %.1f GB livre" % (m.tp / 2**30, m.ap / 2**30)
        else:
            mi = dict(l.split(":", 1) for l in open("/proc/meminfo").read().splitlines() if ":" in l)
            info["RAM"] = "%.1f GB total, %.1f GB disponível" % (int(mi["MemTotal"].split()[0]) / 2**20, int(mi["MemAvailable"].split()[0]) / 2**20)
    except Exception:
        pass
    try:
        du = shutil.disk_usage(os.path.expanduser("~"))
        info["Disco (home)"] = "%.1f GB livres de %.1f GB" % (du.free / 2**30, du.total / 2**30)
        if du.free < 8 * 2**30:
            reg(F, "Espaço em disco", "AVISO", "menos de 8 GB livres; o Mathlib precisa de ~6 GB")
        else:
            reg(F, "Espaço em disco", "PASSOU", info["Disco (home)"])
    except Exception:
        pass
    nome = info["Usuário"] + info["Home"]
    info["Nome com acento/espaço"] = "sim" if (re.search(r"[^\x00-\x7f]", nome) or " " in nome) else "não"
    for nome_cmd, args in (("git", ["--version"]), ("curl", ["--version"]), ("lean", ["--version"]), ("lake", ["--version"]), ("elan", ["--version"]), ("ollama", ["--version"]), ("node", ["--version"])):
        exe = shutil.which(nome_cmd)
        info[nome_cmd] = (sh([exe] + args, 15)[1].splitlines() or ["?"])[0] if exe else "não encontrado"
    nav = []
    cand = ["msedge", "chrome", "google-chrome", "chromium", "chromium-browser", "firefox", "microsoft-edge"]
    if IS_WIN:
        for e in ("ProgramFiles(x86)", "ProgramFiles"):
            for r in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                p = os.path.join(os.environ.get(e, ""), r)
                if os.path.isfile(p):
                    nav.append(p)
    nav += [shutil.which(c) for c in cand if shutil.which(c)]
    info["Navegadores"] = ", ".join(sorted(set(nav))) or "nenhum encontrado"
    reg(F, "Navegador para a janela do app", "PASSOU" if nav else "AVISO", info["Navegadores"] if nav else "sem Edge/Chrome/Chromium: o app abre no navegador padrão")
    if IS_WIN:
        wv = []
        for e in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            base = os.path.join(os.environ.get(e, ""), "Microsoft", "EdgeWebView", "Application")
            try:
                for v in os.listdir(base):
                    if os.path.isfile(os.path.join(base, v, "EBWebView", "x64", "EmbeddedBrowserWebView.dll")):
                        wv.append(v)
            except OSError:
                pass
        info["WebView2"] = ", ".join(sorted(wv)) or "não encontrado"
        reg(F, "Motor da janela própria (WebView2)", "PASSOU" if wv else "AVISO",
            "versão " + info["WebView2"] if wv else "sem WebView2: o app abre na janela do Edge (instale o 'WebView2 Runtime' da Microsoft)")
    else:
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            try:
                gi.require_version("WebKit2", "4.1")
            except ValueError:
                gi.require_version("WebKit2", "4.0")
            from gi.repository import WebKit2  # noqa
            info["Janela própria (GTK/WebKit)"] = "sim"
            reg(F, "Motor da janela própria (GTK/WebKit)", "PASSOU", "python3-gi + WebKit2GTK")
        except Exception as e:
            info["Janela própria (GTK/WebKit)"] = "não (%s)" % e
            reg(F, "Motor da janela própria (GTK/WebKit)", "AVISO",
                "abre no navegador; para a janela própria: sudo apt install python3-gi gir1.2-webkit2-4.1")
        info["Sessão gráfica"] = os.environ.get("XDG_SESSION_TYPE", "?") + " / " + os.environ.get("DESKTOP_SESSION", "?")
    info["Proxy"] = ", ".join("%s=%s" % (k, os.environ[k]) for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy") if os.environ.get(k)) or "nenhum"
    if IS_WIN:
        c, out = sh(["powershell", "-NoProfile", "-Command",
                     "Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct | Select-Object -ExpandProperty displayName"], 25)
        info["Antivírus"] = out.replace("\n", ", ") if c == 0 and out else "não identificado"
    for host in ("github.com", "pypi.org"):
        try:
            socket.create_connection((host, 443), timeout=6).close()
            info["Internet (%s)" % host] = "sim"
        except Exception as e:
            info["Internet (%s)" % host] = "não (%s)" % e
    reg(F, "Internet", "PASSOU" if info.get("Internet (github.com)") == "sim" else "AVISO", "github.com: " + info.get("Internet (github.com)", "?"))
    EXTRA.append(("Ambiente", "\n".join("- **%s:** %s" % (k, v) for k, v in info.items())))
    return info


def fase_instalacao(app_path):
    titulo("Fase 1 — Instalação")
    F = "1 Instalação"
    if IS_WIN:
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        d = os.path.join(pf, "QED Studio")
        if not os.path.isdir(d):
            reg(F, "Pasta em Arquivos de Programas", "PULOU", "o programa não está instalado em " + d + " (versão portátil ou execução a partir do código)")
        else:
            for f in ("QED Studio.exe", r"runtime\python.exe", r"app\lean_app.py", "installed.flag", "Desinstalar.exe"):
                reg(F, "Arquivo " + f, "PASSOU" if os.path.exists(os.path.join(d, f)) else "FALHOU", os.path.join(d, f))
            try:
                import winreg
                k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\QEDStudio", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
                vals = {n: winreg.QueryValueEx(k, n)[0] for n in ("DisplayName", "DisplayVersion", "InstallLocation", "UninstallString")}
                reg(F, "Entrada em Aplicativos instalados", "PASSOU", json.dumps(vals, ensure_ascii=False))
            except Exception as e:
                reg(F, "Entrada em Aplicativos instalados", "FALHOU", e)
            sm = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs\QED Studio")
            reg(F, "Atalho no Menu Iniciar", "PASSOU" if os.path.exists(os.path.join(sm, "QED Studio.lnk")) else "FALHOU", sm)
            reg(F, "Atalho de desinstalação", "PASSOU" if os.path.exists(os.path.join(sm, "Desinstalar QED Studio.lnk")) else "FALHOU", sm)
            desk = os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop", "QED Studio.lnk")
            reg(F, "Atalho na Área de Trabalho", "PASSOU" if os.path.exists(desk) else "AVISO", desk)
    else:
        for f in ("/usr/bin/qed-studio", "/usr/lib/qed-studio/lean_app.py", "/usr/share/applications/qed-studio.desktop"):
            reg(F, "Arquivo " + f, "PASSOU" if os.path.exists(f) else "PULOU", "não instalado via .deb" if not os.path.exists(f) else "")
        c, out = sh(["dpkg", "-s", "qed-studio"], 15)
        reg(F, "Pacote .deb registrado", "PASSOU" if c == 0 else "PULOU", (re.search(r"Version: .*", out) or [out[:80]])[0] if c == 0 else "dpkg não encontrou o pacote")


def _conta_oleans(proj, limite=3000):
    root = os.path.join(proj, ".lake", "packages", "mathlib", ".lake", "build", "lib", "lean", "Mathlib")
    n, pilha = 0, [root]
    while pilha and n < limite:
        d = pilha.pop()
        try:
            for e in os.scandir(d):
                if e.is_dir(follow_symlinks=False):
                    pilha.append(e.path)
                elif e.name.endswith(".olean"):
                    n += 1
        except OSError:
            pass
    return n


def fase_mathlib_real():
    """Só leitura: a instalação REAL da Mathlib deste usuário (pastas, cache, toolchains e o registro das tentativas)."""
    F = "5 Mathlib (sua instalação)"
    home = os.path.expanduser("~")
    real_cfg = {}
    try:
        base_cfg = os.environ.get("APPDATA") if IS_WIN else os.path.join(home, ".config")
        with open(os.path.join(base_cfg or home, "qed-studio", "config.json"), encoding="utf-8") as f:
            real_cfg = json.load(f)
    except Exception:
        pass
    ws = real_cfg.get("workspace") or os.path.join(home, "lean-projetos")
    bases = [ws, os.path.join(home, "lean-projetos")]
    if IS_WIN:
        drive = os.environ.get("SystemDrive", "C:") + "\\"
        bases += [os.path.join(drive, "QED"), os.path.join(os.environ.get("PUBLIC", drive + "Users\\Public"), "QED")]
    vistos, achou_bom = [], False
    for b in dict.fromkeys(bases):
        if not os.path.isdir(b):
            continue
        for nome in ["."] + sorted(os.listdir(b)):
            p = os.path.normpath(os.path.join(b, nome))
            if p in vistos or not (os.path.isfile(os.path.join(p, "lakefile.toml")) or os.path.isfile(os.path.join(p, "lakefile.lean"))):
                continue
            vistos.append(p)
            tem_pkg = os.path.isdir(os.path.join(p, ".lake", "packages", "mathlib", "Mathlib"))
            n = _conta_oleans(p)
            auto = os.path.isfile(os.path.join(p, ".lake", "build", "lib", "lean", "AutoMathlib.olean"))
            try:
                tc = open(os.path.join(p, "lean-toolchain"), encoding="utf-8").read().strip()
            except OSError:
                tc = "?"
            perig = (" ESPAÇO/ACENTO NO CAMINHO" if (" " in p or any(ord(c) > 127 for c in p)) else "")
            ok = tem_pkg and n >= 2500 and auto
            achou_bom |= ok
            reg(F, "Pasta %s" % p, "PASSOU" if ok else "AVISO",
                "código da Mathlib: %s · arquivos compilados: %s · AutoMathlib: %s · toolchain %s%s" % (
                    "sim" if tem_pkg else "NÃO", ("%d+" % n) if n >= 3000 else n, "sim" if auto else "não", tc, perig))
    if not vistos:
        reg(F, "Pasta da Mathlib", "AVISO", "nenhuma pasta de projeto Lean encontrada em " + ", ".join(dict.fromkeys(bases)))
    elif not achou_bom:
        reg(F, "Alguma pasta da Mathlib completa", "FALHOU", "nenhuma pasta tem o cache completo + AutoMathlib")
    rc, out = sh(["elan", "toolchain", "list"], timeout=30)
    EXTRA.append(("Toolchains do Lean instalados (elan)", "```\n" + (out or "?")[:1500] + "\n```"))
    if IS_WIN:
        rc, out = sh(["reg", "query", r"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem", "/v", "LongPathsEnabled"], timeout=15)
        lp = "0x1" in (out or "")
        reg(F, "Caminhos longos do Windows (LongPathsEnabled)", "PASSOU" if lp else "INFO", "ativado" if lp else "desativado (normalmente não atrapalha com a pasta C:\\QED)")
        reg(F, "Nome de usuário com espaço ou acento", "AVISO" if (" " in home or any(ord(c) > 127 for c in home)) else "PASSOU",
            home if (" " in home or any(ord(c) > 127 for c in home)) else "")
    # registros das tentativas (arquivos de log do app real)
    raiz = os.path.join(os.environ.get("QED_DIAG_REAL_LOCALAPPDATA") or os.environ.get("LOCALAPPDATA") or "", "qed-studio") if IS_WIN else os.path.join(home, ".cache", "qed-studio")
    logs = []
    try:
        logs = sorted([os.path.join(raiz, f) for f in os.listdir(raiz) if f.startswith("tarefa-") and f.endswith(".log")], key=os.path.getmtime, reverse=True)
    except OSError:
        pass
    for lf in logs[:3]:
        try:
            linhas = open(lf, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        EXTRA.append(("Registro da tarefa: %s (%s)" % (os.path.basename(lf), datetime.datetime.fromtimestamp(os.path.getmtime(lf)).strftime("%d/%m %H:%M")),
                      "```\n" + "\n".join(linhas[:3] + ["…"] + linhas[-150:] if len(linhas) > 160 else linhas) + "\n```"))
    dbg = os.path.join(raiz, "debug.log")
    try:
        linhas = [l for l in open(dbg, encoding="utf-8", errors="replace").read().splitlines() if re.search(r"mathlib|tarefa|cache|lake", l, re.I)]
        EXTRA.append(("debug.log do app (linhas sobre Mathlib/tarefas, últimas 60)", "```\n" + "\n".join(linhas[-60:]) + "\n```"))
    except OSError:
        reg(F, "debug.log do app", "INFO", "não encontrado em " + raiz)
    if not logs:
        reg(F, "Registro das tentativas de instalar a Mathlib", "INFO", "nenhum ainda (o registro completo existe a partir da 5.1.2)")


def fase_testes_automaticos(app_dir):
    titulo("Fase 3 — Testes automáticos do app")
    F = "3 Testes automáticos"
    t = os.path.join(app_dir, "test_lean_app.py")
    if not os.path.isfile(t):
        reg(F, "Suíte de testes", "PULOU", "test_lean_app.py não encontrado ao lado do app")
        return
    t0 = time.time()
    env = dict(os.environ)
    elan = os.path.join(os.path.expanduser("~"), ".elan")  # os testes trocam o HOME; o elan precisa continuar achando as ferramentas
    if not env.get("ELAN_HOME") and os.path.isdir(elan):
        env["ELAN_HOME"] = elan
    c, out = sh([sys.executable, "-I", t], 300, env=env)
    TIMES["Testes automáticos (s)"] = round(time.time() - t0, 1)
    m = re.search(r"Ran (\d+) tests?.*?\n.*?(OK|FAILED)[^\n]*", out, re.S)
    ok = c == 0
    reg(F, "Suíte de testes", "PASSOU" if ok else "FALHOU", (m.group(0).replace("\n", " ") if m else out[-300:]))
    if not ok:
        EXTRA.append(("Saída dos testes automáticos (final)", "```\n" + out[-3500:] + "\n```"))


def fase_servidor(app, app_dir, rapido):
    titulo("Fases 2 e 4–8 — Servidor local, Lean, segurança")
    ws = tempfile.mkdtemp(prefix="Minhas Provas ção ")  # nome com espaço e acento, de propósito
    app.ARGS = app.default_args(project=ws)
    try:
        app.add_elan_path()
    except Exception:
        pass
    try:
        app.seed_workspace()
    except Exception as e:
        reg("2 Servidor", "Criar pasta de trabalho de exemplo", "FALHOU", e)
    srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
    app.SRV = srv
    port = srv.server_address[1]
    base = "http://127.0.0.1:%d" % port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    F = "2 Servidor"
    code, raw = http(base, "/")
    html = raw.decode("utf-8", "replace")
    reg(F, "GET / (página inicial)", "PASSOU" if code == 200 and "QED Studio" in html else "FALHOU", "HTTP %s, %d KB" % (code, len(raw) // 1024))
    sobras = sorted(set(re.findall(r"__[A-Z_]{4,}__", html)))
    reg(F, "Página sem marcadores não substituídos", "PASSOU" if not sobras else "FALHOU", ", ".join(sobras))
    reg(F, "Versão visível na página", "PASSOU" if ("v" + app.APP_VERSION) in html else "FALHOU", "esperado v" + app.APP_VERSION)
    c, st = jhttp(base, "/api/status")
    reg(F, "GET /api/status", "PASSOU" if c == 200 and st.get("app") == "qed-studio" else "FALHOU", {k: st.get(k) for k in ("version", "lean", "mathlib_ready", "ram_gb")})
    ts = []
    for _ in range(6):
        t1 = time.time()
        jhttp(base, "/api/status")
        ts.append(time.time() - t1)
    TIMES["/api/status: 1ª e média das seguintes (ms)"] = "%.0f / %.0f" % (ts[0] * 1000, sum(ts[1:]) / 5 * 1000)
    reg(F, "Status responde rápido (a tela pergunta a cada poucos segundos)", "PASSOU" if max(ts[1:]) < 0.5 else "AVISO",
        "1ª %.0f ms, seguintes até %.0f ms" % (ts[0] * 1000, max(ts[1:]) * 1000))
    EXTRA.append(("Resposta de /api/status", "```json\n" + json.dumps(st, indent=1, ensure_ascii=False)[:2500] + "\n```"))
    reg(F, "Servidor escuta só em 127.0.0.1", "PASSOU" if srv.server_address[0] == "127.0.0.1" else "FALHOU", str(srv.server_address))
    c, dbg = jhttp(base, "/api/debug")
    if c == 200:
        EXTRA.append(("Informações de depuração do app (/api/debug)", "```json\n" + json.dumps({k: dbg.get(k) for k in ("env", "last")}, indent=1, ensure_ascii=False)[:4000] + "\n```\nÚltimas linhas do log:\n```\n" + "\n".join((dbg.get("log") or [])[-25:]) + "\n```"))
    c, stt = jhttp(base, "/api/selftest", {})
    reg(F, "Autoteste interno (/api/selftest)", "PASSOU" if c == 200 and not stt.get("error") else "AVISO", json.dumps(stt, ensure_ascii=False)[:300])

    # ---- segurança
    F = "8 Segurança"
    c, _ = http(base, "/api/check", {"code": "x", "scratch": True}, headers={"Origin": "http://evil.test"})
    reg(F, "POST com Origin de outro site é recusado", "PASSOU" if c == 403 else "FALHOU", "HTTP %s (esperado 403)" % c)
    c, _ = http(base, "/api/status", headers={"Host": "evil.test"})
    reg(F, "Host estranho é recusado", "PASSOU" if c in (400, 403) else "FALHOU", "HTTP %s (esperado 400/403)" % c)
    c, _ = http(base, "/api/quit", {}, headers={"content-type": "text/plain"})
    reg(F, "POST sem JSON (CSRF simples) é recusado", "PASSOU" if c in (400, 403, 415) else "FALHOU", "HTTP %s" % c)
    prot = None
    for cand in ("lean-toolchain", "lakefile.toml", ".lake/x.lean"):
        c, _ = jhttp(base, "/api/file", {"path": cand, "content": "x"})
        if c == 403:
            prot = cand
            break
    reg(F, "Arquivo crítico não pode ser gravado", "PASSOU" if prot else "FALHOU", "403 em " + prot if prot else "nenhum dos nomes críticos foi recusado")
    c, d = jhttp(base, "/api/file", {"path": "../fora.lean", "content": "x"})
    reg(F, "Caminho fora da pasta de trabalho é recusado", "PASSOU" if c >= 400 or d.get("error") else "FALHOU", "HTTP %s %s" % (c, str(d)[:80]))

    # ---- Lean
    F = "4 Lean"
    lean = shutil.which("lean")
    if not lean:
        reg(F, "Lean instalado", "PULOU", "lean não encontrado no PATH (instale pelo botão 🩺 Check-up e rode de novo)")
        _fim_servidor(srv, ws)
        return
    c, out = sh([lean, "--version"], 30)
    reg(F, "lean --version", "PASSOU" if c == 0 else "FALHOU", out.splitlines()[0] if out else "")
    http(base, "/api/prefs", {"fast_check": True})

    def verificar(nome, codigo, rot=None):
        jhttp(base, "/api/file", {"path": nome, "content": codigo})
        t = time.time()
        c, d = jhttp(base, "/api/check", {"path": nome, "code": codigo}, timeout=600)
        return time.time() - t, d

    certo = "theorem diag_ok (p : Prop) (hp : p) : p := by\n  exact hp\n"
    erro = "theorem diag_erro : 1 = 2 := by\n  rfl\n"
    sorry_ = "theorem diag_sorry (p : Prop) : p := by\n  sorry\n"
    t, d = verificar("diag_ok.lean", certo)
    TIMES["1ª verificação, arquivo simples (s)"] = round(t, 2)
    reg(F, "Arquivo correto dá ✔", "PASSOU" if d.get("ok") and not d.get("error") else "FALHOU", "%.2fs, motor=%s %s" % (t, d.get("engine"), str(d.get("error") or "")[:120]))
    t, d = verificar("diag_erro.lean", erro)
    msgs = d.get("messages") or d.get("msgs") or []
    reg(F, "Arquivo com erro dá ✖ e marca a linha", "PASSOU" if (not d.get("ok")) and msgs else "FALHOU", "%.2fs, %d mensagem(ns)" % (t, len(msgs)))
    t, d = verificar("diag_sorry.lean", sorry_)
    msgs = d.get("messages") or d.get("msgs") or []
    reg(F, "Arquivo com sorry gera aviso", "PASSOU" if any("sorry" in json.dumps(m, ensure_ascii=False) for m in msgs) else "FALHOU", "%d mensagem(ns)" % len(msgs))
    tempos = []
    for i in range(5):
        t, _ = verificar("diag_ok.lean", certo + "\n-- edição %d\n" % i)
        tempos.append(t)
    TIMES["Verificação após edição (média de 5, s)"] = round(sum(tempos) / len(tempos), 3)
    reg(F, "Edições seguintes são rápidas", "PASSOU" if sum(tempos) / len(tempos) < 2.0 else "AVISO", "média %.3fs (máx %.3fs)" % (sum(tempos) / len(tempos), max(tempos)))
    # resultado parcial
    lento = "theorem diag_a : 1 = 2 := by\n  rfl\n\n#eval IO.sleep 3000\n\ntheorem diag_c (p : Prop) (hp : p) : p := by\n  exact hp\n"
    jhttp(base, "/api/file", {"path": "diag_lento.lean", "content": lento})
    res = {}
    th = threading.Thread(target=lambda: res.update(t=time.time(), d=jhttp(base, "/api/check", {"path": "diag_lento.lean", "code": lento}, timeout=600)[1]))
    t1 = time.time(); th.start(); visto = None
    while th.is_alive() and time.time() - t1 < 90:
        c, p = jhttp(base, "/api/check/partial", {"path": "diag_lento.lean"})
        if p.get("messages"):
            visto = time.time() - t1
            break
        time.sleep(0.15)
    th.join(120)
    total = time.time() - t1
    if visto is not None and visto < total - 1:
        reg(F, "Erro aparece antes do fim da verificação (parcial)", "PASSOU", "erro visível em %.1fs; verificação completa em %.1fs" % (visto, total))
    else:
        reg(F, "Erro aparece antes do fim da verificação (parcial)", "FALHOU" if visto is None else "AVISO", "visto=%s total=%.1fs" % (visto, total))
    # arquivo com acento no caminho
    t, d = verificar("pasta ção/teste ã.lean", certo)
    reg(F, "Arquivo em subpasta com espaço e acento", "PASSOU" if d.get("ok") else "FALHOU", str(d.get("error") or "")[:150])

    # ---- Mathlib
    F = "4 Mathlib"
    c, st = jhttp(base, "/api/status")
    if rapido:
        reg(F, "Testes com Mathlib", "PULOU", "modo --rapido")
    elif not st.get("mathlib_ready"):
        reg(F, "Mathlib pronto", "PULOU", "Mathlib não instalado (use 🩺 Check-up → Instalar Mathlib e rode de novo)")
    else:
        ml = "-- sem import: o app usa o Mathlib automático, como os alunos\ntheorem diag_ml (a b : ℝ) (h : 0 ≤ a) (h2 : 0 ≤ b) : 0 ≤ a * b + a := by\n  have := mul_nonneg h h2\n  positivity\n"
        t, d = verificar("diag_mathlib.lean", ml)
        TIMES["1ª verificação com Mathlib (s)"] = round(t, 1)
        reg(F, "Arquivo com Mathlib automático dá ✔", "PASSOU" if d.get("ok") else "FALHOU", "%.1fs, motor=%s %s" % (t, d.get("engine"), str(d.get("error") or d.get("messages") or "")[:200]))
        t, d = verificar("diag_mathlib.lean", ml + "\n-- x\n")
        TIMES["2ª verificação com Mathlib (s)"] = round(t, 2)
        reg(F, "2ª verificação com Mathlib é rápida", "PASSOU" if t < 5 else "AVISO", "%.2fs" % t)

    # ---- limites
    F = "8 Segurança"
    t = time.time()
    cods = [http(base, "/api/status")[0] for _ in range(300)]
    lim = sum(1 for c in cods if c == 429)
    reg(F, "Limite de requisições (300 seguidas)", "PASSOU" if set(cods) <= {200, 429} else "AVISO", "%d de 300 limitadas (429) em %.1fs" % (lim, time.time() - t))
    _fim_servidor(srv, ws)


def _fim_servidor(srv, ws):
    try:
        srv.shutdown()
    except Exception:
        pass


def processos_lean():
    if IS_WIN:
        c, out = sh(["tasklist", "/FO", "CSV", "/NH"], 20)
        return sum(1 for l in out.splitlines() if l.lower().startswith('"lean') or l.lower().startswith('"lake'))
    c, out = sh(["ps", "-eo", "comm"], 20)
    return sum(1 for l in out.splitlines() if l.strip() in ("lean", "lake"))


def fase_abertura_real(lancador):
    titulo("Fase 2b — Abrir o programa de verdade (--abrir)")
    F = "2 Abertura real"
    if not lancador or not os.path.exists(lancador):
        reg(F, "Abrir o programa", "PULOU", "executável/atalho não encontrado")
        return
    t0 = time.time()
    try:
        p = subprocess.Popen([lancador], cwd=os.path.dirname(lancador))
    except Exception as e:
        reg(F, "Abrir o programa", "FALHOU", e)
        return
    base = None
    for _ in range(120):
        time.sleep(0.5)
        for port in range(8877, 8887):
            c, st = jhttp("http://127.0.0.1:%d" % port, "/api/status", timeout=2)
            if c == 200 and st.get("app") == "qed-studio":
                base = "http://127.0.0.1:%d" % port
                break
        if base:
            break
    if not base:
        reg(F, "Servidor respondeu após abrir", "FALHOU", "nada respondeu em 60 s nas portas 8877–8886")
        return
    TIMES["Tempo até o servidor responder (s)"] = round(time.time() - t0, 1)
    reg(F, "Servidor respondeu após abrir", "PASSOU", "%.1fs em %s" % (time.time() - t0, base))
    EXTRA.append(("Pergunta manual", "A janela do programa apareceu e mostrava a versão no topo? Anote aqui: ______"))
    jhttp(base, "/api/quit", {})
    time.sleep(4)
    reg(F, "Programa encerra pelo botão Sair", "PASSOU" if jhttp(base, "/api/status", timeout=2)[0] != 200 else "FALHOU", "")


# --------------------------------------------------------------------------------------------- principal
def achar_app(arg):
    aqui = os.path.dirname(os.path.abspath(__file__))
    cands = [arg, os.path.join(aqui, "lean_app.py"), os.path.join(aqui, "app", "lean_app.py"), os.path.join(aqui, "..", "app", "lean_app.py"),
             os.path.join(os.environ.get("ProgramFiles", ""), "QED Studio", "app", "lean_app.py"), "/usr/lib/qed-studio/lean_app.py"]
    for c in cands:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Diagnóstico do QED Studio")
    ap.add_argument("--app", help="caminho do lean_app.py")
    ap.add_argument("--rapido", action="store_true", help="pula os testes mais demorados")
    ap.add_argument("--abrir", action="store_true", help="também abre o programa instalado (aparece uma janela) e fecha em seguida")
    ap.add_argument("--saida", default="", help="pasta onde gravar o relatório (padrão: pasta atual)")
    a = ap.parse_args()
    app_path = achar_app(a.app)
    print("QED Studio — diagnóstico (%s)" % datetime.datetime.now().strftime("%d/%m/%Y %H:%M"))
    if not app_path:
        print("lean_app.py não encontrado. Use --app CAMINHO.")
        sys.exit(2)
    app_dir = os.path.dirname(app_path)
    print("App: %s" % app_path)
    # isola o cache/configuração do app para não mexer nos dados reais do usuário
    tmp_home = tempfile.mkdtemp(prefix="qeddiag-home-")
    real_home = os.path.expanduser("~")
    elan_bin = os.path.join(real_home, ".elan", "bin")
    if os.path.isdir(elan_bin):
        os.environ["PATH"] = elan_bin + os.pathsep + os.environ.get("PATH", "")
    if IS_WIN:
        os.environ["QED_DIAG_REAL_LOCALAPPDATA"] = os.environ.get("LOCALAPPDATA", "")
    else:
        os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp_home, ".config")
    spec = importlib.util.spec_from_file_location("lean_app", app_path)
    app = importlib.util.module_from_spec(spec)
    antes = processos_lean()
    try:
        spec.loader.exec_module(app)
    except Exception:
        reg("0 Ambiente", "Importar o lean_app.py", "FALHOU", traceback.format_exc()[-600:])
        app = None
    versao = getattr(app, "APP_VERSION", "?") if app else "?"
    fase_ambiente(app_dir)
    fase_instalacao(app_path)
    try:
        fase_mathlib_real()
    except Exception:
        reg("5 Mathlib (sua instalação)", "Leitura da instalação", "FALHOU", traceback.format_exc()[-600:])
    fase_testes_automaticos(app_dir)
    if app:
        try:
            fase_servidor(app, app_dir, a.rapido)
        except Exception:
            reg("2 Servidor", "Execução dos testes do servidor", "FALHOU", traceback.format_exc()[-800:])
    if a.abrir:
        lanc = os.path.join(os.environ.get("ProgramFiles", ""), "QED Studio", "QED Studio.exe") if IS_WIN else shutil.which("qed-studio")
        fase_abertura_real(lanc)
    try:
        if app:
            app.final_cleanup()
    except Exception:
        pass
    time.sleep(2)
    depois = processos_lean()
    reg("9 Robustez", "Nenhum processo lean/lake sobrando ao final", "PASSOU" if depois <= antes else "AVISO", "antes=%d depois=%d" % (antes, depois))
    TIMES["Duração total do diagnóstico (s)"] = round(time.time() - T0, 1)

    cont = {k: sum(1 for r in ROWS if r[2] == k) for k in ("PASSOU", "FALHOU", "AVISO", "PULOU")}
    so = "windows" if IS_WIN else "linux"
    nome = os.path.join(a.saida or os.getcwd(), "qed-relatorio-%s.md" % so)
    L = ["# Relatório de diagnóstico — QED Studio %s (%s)" % (versao, so), "",
         "Gerado em %s · duração %.0fs" % (datetime.datetime.now().strftime("%d/%m/%Y %H:%M"), time.time() - T0), "",
         "**Resumo:** %d passaram · %d falharam · %d avisos · %d pulados" % (cont["PASSOU"], cont["FALHOU"], cont["AVISO"], cont["PULOU"]), ""]
    prob = [r for r in ROWS if r[2] in ("FALHOU", "AVISO")]
    if prob:
        L += ["## Problemas encontrados", ""]
        for f, i, e, d in prob:
            L.append("- **%s** — %s: %s _%s_" % (e, f, i, d.replace("\n", " ")[:300]))
        L.append("")
    L += ["## Todos os itens", "", "| Fase | Item | Resultado | Detalhe |", "|---|---|---|---|"]
    for f, i, e, d in ROWS:
        L.append("| %s | %s | %s | %s |" % (f, i, e, d.replace("|", "/").replace("\n", " ")[:220]))
    L += ["", "## Tempos medidos", ""] + ["- %s: %s" % kv for kv in TIMES.items()]
    for t, c in EXTRA:
        L += ["", "## " + t, "", c]
    L += ["", "## Confirmar manualmente (o script não consegue ver a tela)", "",
          "- [ ] A janela do programa abriu sem janela de console preta piscando e mostra `v%s` no topo." % versao,
          "- [ ] 🩺 Check-up: botões Instalar Lean / Mathlib respondem; ⚙ Configurações abre as 4 abas sem sobreposição.",
          "- [ ] Trocar de arquivo não deixa marcas vermelhas/amarelas do arquivo anterior.",
          "- [ ] Modo Projetor (Alt+P) alinha o resultado do `#eval` e sai com ✕.",
          "- [ ] Aventura: uma missão de cada tipo funciona e a de código com `sorry` não conta.",
          "- [ ] Sala de Aula: abrir uma sala, entrar como aluno de OUTRO computador da mesma rede (a aula deve aparecer sozinha na lista) e ver o aluno no painel ao vivo.",
          "- [ ] (Windows) O Firewall só perguntou algo ao abrir uma sala de aula."]
    with open(nome, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    shutil.rmtree(tmp_home, ignore_errors=True)
    print("\n== Resumo: %(PASSOU)d passaram · %(FALHOU)d falharam · %(AVISO)d avisos · %(PULOU)d pulados ==" % cont)
    print("Relatório gravado em:\n  %s\nEnvie esse arquivo ao desenvolvedor." % nome)
    os._exit(0)


if __name__ == "__main__":
    main()
