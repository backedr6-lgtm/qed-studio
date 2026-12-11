#!/usr/bin/env python3
"""QED Studio — teste completo da Sala de Aula (somente biblioteca padrão do Python 3.8+).

Três modos:
    python qed_teste_sala.py --local
        Num computador só: sobe um "professor" e um "aluno" (dois QED Studio separados), testa o código,
        a conexão, os status, recados, pedido de ajuda, troca de trilha, fim da aula, segurança e
        uma carga de 40 alunos simulados. Leva uns 2 minutos.

    python qed_teste_sala.py --professor            (no computador do professor)
    python qed_teste_sala.py --aluno K7Q2-ZX9M-4PAB (em OUTRO computador, na mesma rede)
        Teste real entre dois computadores. O professor abre uma sala de teste e mostra um código;
        o aluno digita o código e o script do aluno faz uma aula inteira simulada (~2 min),
        conferindo cada resposta do professor. Cada lado grava o seu relatório.

Nada é instalado e seus arquivos/configurações não são tocados (pastas temporárias).
No Windows, use os arquivos Sala-Local.bat, Sala-Professor.bat e Sala-Aluno.bat.
"""
import argparse, datetime, importlib.util, json, os, platform, random, socket, statistics, subprocess, sys, tempfile, threading, time, traceback
import urllib.error, urllib.request

IS_WIN = os.name == "nt"
T0 = time.time()
ROWS, EXTRA, TIMES = [], [], {}
SO = "windows" if IS_WIN else "linux"


def reg(fase, item, estado, detalhe=""):
    ROWS.append((fase, item, estado, str(detalhe).strip()))
    mark = {"PASSOU": "✔", "FALHOU": "✖", "PULOU": "○", "AVISO": "⚠", "INFO": "•"}.get(estado, "?")
    try:
        print("  %s %s — %s %s" % (mark, item, estado, ("(" + str(detalhe).strip().splitlines()[0][:120] + ")") if str(detalhe).strip() else ""))
    except Exception:
        pass


def check(fase, item, cond, ok="", bad=""):
    reg(fase, item, "PASSOU" if cond else "FALHOU", ok if cond else bad)
    return cond


def stats(xs):
    if not xs:
        return "—"
    xs = sorted(xs)
    p95 = xs[min(len(xs) - 1, int(len(xs) * 0.95))]
    return "n=%d · mediana %.0f ms · p95 %.0f ms · máx %.0f ms" % (len(xs), statistics.median(xs) * 1000, p95 * 1000, xs[-1] * 1000)


def achar_app(arg):
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [arg, os.path.join(here, "lean_app.py"), os.path.join(here, "..", "lean_app.py"), os.path.join(here, "app", "lean_app.py"),
             os.path.join(os.environ.get("ProgramFiles", ""), "QED Studio", "app", "lean_app.py"), "/usr/lib/qed-studio/lean_app.py"]
    for c in cands:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


_N = [0]


def carregar(app_path, tag):
    """Carrega uma cópia independente do app (cada uma com a sua turma, porta e pasta)."""
    _N[0] += 1
    spec = importlib.util.spec_from_file_location("qed_%s_%d" % (tag, _N[0]), app_path)
    a = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(a)
    a.ARGS = a.default_args(project=tempfile.mkdtemp(prefix="qed-%s-" % tag))
    a.seed_workspace()
    return a


def subir(a, faixa=True):
    """Sobe o servidor do app. faixa=True tenta 8877–8892 (portas que cabem no código da aula)."""
    srv = None
    if faixa:
        for p in range(a.CODE_PORT_BASE, a.CODE_PORT_BASE + 16):
            try:
                srv = a.ThreadingHTTPServer(("127.0.0.1", p), a.H)
                break
            except OSError:
                continue
    if srv is None:
        srv = a.ThreadingHTTPServer(("127.0.0.1", 0), a.H)
    a.SRV = srv
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % srv.server_address[1]


def call(base, path, body=None, headers=None, timeout=20):
    h = {"content-type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=h)
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}"), time.time() - t
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}"), time.time() - t
        except Exception:
            return e.code, {}, time.time() - t


def sem_proxy():
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))


def info_rede(a, fase="0 Rede"):
    ips = a.lan_ips()
    reg(fase, "Endereços nas redes locais", "INFO" if ips else "AVISO", "%d adaptador(es)%s" % (len(ips), "" if ips else ": sem rede local"))
    EXTRA.append(("Rede deste computador", "Adaptadores (do mais provável ao menos): %s\nEscolhido para a sala: %s" % (
        ", ".join(_mascarar(i) for i in ips) or "nenhum", _mascarar(a.get_lan_ip()))))
    if IS_WIN:
        for titulo, cmd in (("Perfil da rede (Windows)", ["powershell", "-NoProfile", "-Command",
                              "Get-NetConnectionProfile | Select-Object InterfaceAlias,NetworkCategory | Format-Table -HideTableHeaders | Out-String"]),
                            ("Firewall (Windows)", ["netsh", "advfirewall", "show", "allprofiles", "state"])):
            try:
                o = subprocess.run(cmd, capture_output=True, text=True, timeout=20, creationflags=0x08000000).stdout.strip()
            except Exception as e:
                o = "não consegui ler (%s)" % e
            EXTRA.append((titulo, o[:1500]))
            if titulo.startswith("Perfil"):
                pub = "Public" in o
                reg(fase, "Tipo de rede do Windows", "AVISO" if pub else "PASSOU",
                    "rede PÚBLICA: o Windows bloqueia alunos chegando a este PC (marque como Rede privada)" if pub else (o.replace("\n", " ")[:120] or "?"))
    return ips


def _mascarar(ip):
    """Relatórios não precisam do endereço inteiro: mostra só o tipo de rede e o final."""
    try:
        a = ip.split(".")
        return "%s.x.x.%s" % (a[0], a[3])
    except Exception:
        return "?"


# =====================================================================================
# Modo --local
# =====================================================================================
def modo_local(app_path):
    print("\n== 1 Código da aula ==")
    P = carregar(app_path, "professor")
    A = carregar(app_path, "aluno")
    F = "1 Código"
    ok = True
    for ip, port in (("192.168.15.42", 8877), ("10.20.3.250", 8884), ("172.20.0.9", 8892), ("127.0.0.1", 8880)):
        c = P.make_session_code(ip=ip, port=port)
        x = [int(v) for v in ip.split(".")]
        ok &= P.code_address(c) == ((x[2] << 8) | x[3], port) and P.code_address(c.lower().replace("-", "")) == P.code_address(c)
    check(F, "O código guarda o caminho até o professor (4 redes de exemplo)", ok, "ida e volta corretas", "o endereço lido do código não confere")
    cs = {P.make_session_code(ip="192.168.0.10", port=8877) for _ in range(300)}
    check(F, "Códigos não se repetem (300 gerados)", len(cs) == 300, "300 diferentes", "%d repetidos" % (300 - len(cs)))
    check(F, "Formato XXXX-XXXX-XXXX sem 0/O/1/I", all(len(c) == 14 and not set(c) & set("01OI") for c in cs))
    check(F, "Aceita o código digitado sem traços e em minúsculas", P.norm_code(" " + next(iter(cs)).lower().replace("-", "") + " ") == next(iter(cs)))

    print("\n== 0 Rede deste computador ==")
    info_rede(P)

    print("\n== 2 Professor e aluno (dois QED Studio) ==")
    F = "2 Sala"
    bp = subir(P)
    ba = subir(A, faixa=False)
    porta_ok = 0 <= P.SRV.server_address[1] - P.CODE_PORT_BASE < 16
    reg(F, "Porta do professor dentro de 8877–8892", "PASSOU" if porta_ok else "AVISO",
        "porta %d" % P.SRV.server_address[1] if porta_ok else "todas ocupadas: usando outra porta só para este teste")
    if not porta_ok:
        P.CODE_PORT_BASE = A.CODE_PORT_BASE = P.SRV.server_address[1]
    trilha = {"n": "Trilha de teste", "e": "🧪", "m": [{"id": "qt_m%d" % i, "t": "Missão %d" % (i + 1), "k": "code",
                                                       "start": "theorem t%d : True := by\n  sorry\n" % i, "sol": "theorem t%d : True := by\n  trivial\n" % i} for i in range(3)]}
    st, r, dt = call(bp, "/api/session/create", {"title": "Aula de teste", "teacher": "Prof. Teste", "track": trilha})
    if not check(F, "Professor abre a sala", st == 200 and r.get("code"), "%.0f ms" % (dt * 1000), str(r)):
        return
    code = r["code"]
    nc = call(bp, "/api/class/netcheck", {})[1]
    check(F, "Teste de rede do professor", nc.get("listener") and nc.get("self_reach"), json.dumps(nc, ensure_ascii=False), json.dumps(nc, ensure_ascii=False))
    t = time.time()
    st, r, _ = call(ba, "/api/class/beat", {"code": code, "payload": {"student_id": "a1", "name": "Aluno Teste", "where": "teste"}})
    TIMES["aluno encontra o professor pelo código (s)"] = round(time.time() - t, 2)
    check(F, "Aluno entra só com o código", r.get("ok") and r.get("title") == "Aula de teste", "%.2f s" % (time.time() - t), str(r))
    via = A.RESOLVED.get(code, "")
    reg(F, "Caminho usado", "INFO", "este computador (atalho local)" if via.startswith("127.") else "pela rede local")
    # caminho pela rede, sem o atalho local
    orig = A.teacher_candidates
    A.teacher_candidates = lambda c: [h for h in orig(c) if not h.startswith("127.")]
    A.RESOLVED.clear()
    t = time.time()
    st, r, _ = call(ba, "/api/class/beat", {"code": code, "payload": {"student_id": "a1", "name": "Aluno Teste"}})
    lan_ok = bool(r.get("ok"))
    reg(F, "Aluno entra pela rede local (sem atalho)", "PASSOU" if lan_ok else ("AVISO" if not nc.get("lan_ip_ok") else "FALHOU"),
        "%.2f s" % (time.time() - t) if lan_ok else (r.get("error") or str(r))[:160])
    A.teacher_candidates = orig
    A.RESOLVED.clear()
    st, r, _ = call(ba, "/api/session/fetch", {"code": code})
    check(F, "Aluno recebe a trilha", (r.get("track") or {}).get("n") == "Trilha de teste", "", str(r)[:200])

    falhas_sinal = []

    def beat(sid, name, **k):
        p = {"student_id": sid, "name": name}
        p.update(k)
        st, r, dt = call(ba, "/api/class/beat", {"code": code, "payload": p})
        if not r.get("ok"):
            falhas_sinal.append("%s: HTTP %s %s" % (name, st, str(r)[:200]))
        return r

    beat("a2", "Com erro", fail_streak=4, last_error="linha 2: type mismatch")
    beat("a3", "Parado", idle_s=400)
    beat("a4", "Minimizado", hidden=True)
    beat("a5", "Ajuda", help=True, help_at=1234, help_text="travei")
    beat("a6", "Sumiu")
    if falhas_sinal:
        reg(F, "Sinais dos alunos simulados", "FALHOU", " | ".join(falhas_sinal)[:900])
    with P.SESSIONS_LOCK:
        rec = P.ACTIVE_SESSIONS[code]["students"].get("a6")
        if rec:
            rec["last_seen"] -= 120
    s = call(bp, "/api/class/state?code=" + code)[1]
    got = {u["name"]: u["status"] for u in s.get("students", [])}
    esp = {"Aluno Teste": "ativo", "Com erro": "dificuldade", "Parado": "parado", "Minimizado": "fora", "Ajuda": "ajuda", "Sumiu": "offline"}
    check(F, "Painel mostra o status certo de 6 alunos", got == esp, ", ".join("%s=%s" % kv for kv in got.items()), "esperado %s, veio %s" % (esp, got))
    call(bp, "/api/class/ack", {"code": code, "sid": "a5"})
    r = beat("a5", "Ajuda", help=True, help_at=1234, last_msg=0)
    check(F, "“Vou ajudar” chega ao aluno", r.get("help_ack") and any(m.get("kind") == "ack" for m in r.get("msgs", [])), "", str(r)[:200])
    call(bp, "/api/class/message", {"code": code, "text": "recado de teste"})
    r = beat("a1", "Aluno Teste", last_msg=0)
    check(F, "Recado para a turma chega", any(m.get("text") == "recado de teste" for m in r.get("msgs", [])), "", str(r)[:200])
    call(bp, "/api/class/track", {"code": code, "track": dict(trilha, n="Trilha nova")})
    r = beat("a1", "Aluno Teste", last_msg=99)
    st, f, _ = call(ba, "/api/session/fetch", {"code": code})
    check(F, "Troca de trilha chega (revisão + trilha nova)", r.get("rev") == 2 and (f.get("track") or {}).get("n") == "Trilha nova", "", "rev=%s trilha=%s" % (r.get("rev"), (f.get("track") or {}).get("n")))
    r = beat("a1", "Aluno Teste", done_ids=["qt_m0", "qt_m1", "qt_m2"])
    ev = [e["x"] for u in call(bp, "/api/class/state?code=" + code)[1]["students"] if u["name"] == "Aluno Teste" for e in u["events"]]
    check(F, "Linha do tempo registra missões concluídas", sum("concluiu" in x for x in ev) == 3, "%d eventos" % len(ev), str(ev))
    r = call(ba, "/api/class/beat", {"code": "ABCD-EFGH-JKLM", "payload": {"student_id": "z"}})[1]
    check(F, "Código errado não entra", bool(r.get("error")) and not r.get("ok"), r.get("error", "")[:90])

    print("\n== 3 Segurança ==")
    F = "3 Segurança"
    lan = P.get_lan_ip()
    if not lan.startswith("127.") and P.SRV_LAN is not None:
        st, r, _ = call("http://%s:%d" % (lan, P.SRV.server_address[1]), "/api/class/state?code=" + code)
        check(F, "Painel do professor NÃO abre pela rede", st == 403, "HTTP %s" % st, "HTTP %s: o painel ficou acessível pela rede!" % st)
        st, r, _ = call("http://%s:%d" % (lan, P.SRV.server_address[1]), "/api/class/message", {"code": code, "text": "invasor"})
        check(F, "Ninguém pela rede manda recado em nome do professor", st == 403, "HTTP %s" % st, "HTTP %s" % st)
    else:
        reg(F, "Testes pela rede local", "PULOU", "sem rede local neste computador")
    st, r, _ = call(bp, "/api/class/ping", {"code": code, "packet": P.encrypt_session_packet("ERRADO-COD", {"name": "x"})})
    check(F, "Pacote cifrado com outro código é recusado", st == 403, "HTTP %s" % st, "HTTP %s" % st)
    st, r, _ = call(bp, "/api/class/ping", {"code": code, "packet": "QEDSESS:lixo"})
    check(F, "Pacote adulterado é recusado", st == 403, "HTTP %s" % st, "HTTP %s" % st)

    print("\n== 4 Carga: 40 alunos por 30 s ==")
    F = "4 Carga"
    lat, erros, stop = [], [], time.time() + 30
    lock = threading.Lock()

    def aluno(i):
        nome = "Carga %02d" % i
        while time.time() < stop:
            pkt = P.encrypt_session_packet(code, {"student_id": "c%d" % i, "name": nome, "where": "🎯 Missão · %d" % random.randint(1, 3),
                                                  "errs": random.randint(0, 2), "idle_s": random.randint(0, 200)})
            st, r, dt = call(bp, "/api/class/ping", {"code": code, "packet": pkt}, timeout=10)
            with lock:
                (lat if st == 200 else erros).append(dt if st == 200 else st)
            time.sleep(2 + random.random())
    ths = [threading.Thread(target=aluno, args=(i,), daemon=True) for i in range(40)]
    for th in ths:
        th.start()
    painel = []
    while time.time() < stop:
        st, r, dt = call(bp, "/api/class/state?code=" + code)
        painel.append(dt)
        time.sleep(2)
    for th in ths:
        th.join(15)
    n = len(call(bp, "/api/class/state?code=" + code)[1].get("students", []))
    check(F, "40 alunos ao mesmo tempo, sem erros", not erros and n >= 46, "%d sinais recebidos" % len(lat), "%d erros: %s" % (len(erros), erros[:8]))
    reg(F, "Tempo de resposta ao aluno", "PASSOU" if lat and max(lat) < 2 else "AVISO", stats(lat))
    reg(F, "Tempo de atualização do painel (2 s)", "PASSOU" if painel and max(painel) < 1.5 else "AVISO", stats(painel))
    TIMES["sinal do aluno: mediana (ms)"] = round(statistics.median(lat) * 1000) if lat else None

    print("\n== 5 Fim da aula ==")
    F = "5 Fim"
    call(bp, "/api/session/close", {"code": code, "archive": False})
    A.RESOLVED[code] = "127.0.0.1:%d" % P.SRV.server_address[1]
    r = call(ba, "/api/class/beat", {"code": code, "payload": {"student_id": "a1", "name": "Aluno Teste"}})[1]
    check(F, "Aluno é avisado que a aula acabou", r.get("ended"), r.get("error", ""), str(r))
    st, r, _ = call(bp, "/api/class/state?code=" + code)
    check(F, "Sala fechada some do painel", st == 404, "HTTP %s" % st)


# =====================================================================================
# Modo --professor
# =====================================================================================
def modo_professor(app_path, minutos, abrir):
    P = carregar(app_path, "professor")
    print("\n== Rede ==")
    info_rede(P)
    bp = subir(P)
    port = P.SRV.server_address[1]
    if not 0 <= port - P.CODE_PORT_BASE < 16:
        reg("1 Sala", "Porta livre entre 8877 e 8892", "FALHOU", "feche o QED Studio e rode de novo")
        return
    trilha = {"n": "Trilha do teste de rede", "e": "🛰", "m": [{"id": "qr_m%d" % i, "t": "Missão de rede %d" % (i + 1), "k": "code",
                                                               "start": "theorem r%d : True := by\n  sorry\n" % i, "sol": "theorem r%d : True := by\n  trivial\n" % i} for i in range(3)]}
    st, r, _ = call(bp, "/api/session/create", {"title": "Teste de rede QED", "teacher": "Script do professor", "track": trilha})
    code = r.get("code")
    if not check("1 Sala", "Sala de teste aberta", bool(code), "porta %d" % port, str(r)):
        return
    nc = call(bp, "/api/class/netcheck", {})[1]
    for k, t in (("lan_ip_ok", "Conectado a uma rede local"), ("listener", "Recebendo alunos pela rede"), ("self_reach", "O código leva até este computador")):
        check("1 Sala", t, nc.get(k))
    print("\n" + "=" * 64)
    print("   CÓDIGO DA AULA DE TESTE:   %s" % code)
    print("   No outro computador (mesma rede), rode o teste do aluno com este código.")
    print("   Este script espera até %d min. Para terminar antes: Enter." % minutos)
    if IS_WIN:
        print("   Se o Windows perguntar sobre o Firewall, permita em Redes privadas.")
    print("=" * 64 + "\n")
    if abrir:
        import webbrowser
        webbrowser.open(bp)
        print("Abri o QED Studio desta sala de teste no navegador: clique em 🎓 Sala → Professor → Ao vivo para ver o aluno ao vivo.\n")
    parar = threading.Event()

    def enter():
        try:
            input()
        except Exception:
            return
        parar.set()
    threading.Thread(target=enter, daemon=True).start()
    vistos, acoes, status_vistos, beats = {}, [], {}, {}
    trocou = False
    fim = time.time() + minutos * 60
    while time.time() < fim and not parar.is_set():
        s = call(bp, "/api/class/state?code=" + code)[1]
        agora = time.time()
        for u in s.get("students", []):
            sid = u["student_id"]
            if sid not in vistos:
                vistos[sid] = agora
                print("  👋 entrou: %s" % u["name"])
                call(bp, "/api/class/message", {"code": code, "text": "TESTE-MSG-1", "to": sid})
                acoes.append((agora, "recado TESTE-MSG-1 para %s" % u["name"]))
            status_vistos.setdefault(sid, [])
            if not status_vistos[sid] or status_vistos[sid][-1] != u["status"]:
                status_vistos[sid].append(u["status"])
                print("  • %s: %s · %s" % (u["name"], u["status"], u.get("where", "")))
            beats.setdefault(sid, set()).add(u.get("updated_at"))
            if u["status"] == "ajuda":
                call(bp, "/api/class/ack", {"code": code, "sid": sid})
                acoes.append((agora, "👀 vou ajudar → %s" % u["name"]))
                print("  👀 respondi o pedido de ajuda de %s" % u["name"])
            if not trocou and agora - vistos[sid] > 25:
                call(bp, "/api/class/track", {"code": code, "track": dict(trilha, n="Trilha do teste (versão 2)")})
                trocou = True
                acoes.append((agora, "trilha trocada para a versão 2"))
                print("  🧭 troquei a trilha (versão 2)")
        if vistos and all(any("FIM-DO-TESTE" in (u.get("where") or "") for u in s.get("students", []) if u["student_id"] == sid) for sid in vistos):
            print("  🏁 o aluno terminou o roteiro")
            time.sleep(2)
            break
        time.sleep(1)
    s = call(bp, "/api/class/state?code=" + code)[1]
    F = "2 Alunos"
    check(F, "Pelo menos um aluno entrou de outro computador", bool(vistos), "%d aluno(s)" % len(vistos),
          "ninguém entrou: confira a mesma rede, o código e o Firewall (rede Privada)")
    for u in s.get("students", []):
        sid = u["student_id"]
        reg(F, "Aluno “%s”" % u["name"], "INFO", "status vistos: %s · sinais: %d · versão %s" % (" → ".join(status_vistos.get(sid, [])), len(beats.get(sid, ())), u.get("app_version")))
        EXTRA.append(("Linha do tempo de %s" % u["name"], "\n".join("%s %s %s" % (e["at"], e["i"], e["x"]) for e in u.get("events", []))))
    want = {"ativo", "dificuldade", "parado", "ajuda"}
    seen = set(x for v in status_vistos.values() for x in v)
    if vistos:
        check(F, "O painel viu os status do roteiro (ativo, dificuldade, parado, ajuda)", want <= seen, ", ".join(sorted(seen)), "faltaram: %s" % ", ".join(sorted(want - seen)))
    EXTRA.append(("Ações do script do professor", "\n".join("%s  %s" % (time.strftime("%H:%M:%S", time.localtime(t)), a) for t, a in acoes) or "nenhuma"))
    call(bp, "/api/session/close", {"code": code, "archive": False})


# =====================================================================================
# Modo --aluno
# =====================================================================================
def modo_aluno(app_path, code):
    A = carregar(app_path, "aluno")
    ba = subir(A, faixa=False)
    code = A.norm_code(code)
    print("\n== Rede ==")
    info_rede(A)
    F = "1 Conexão"
    if not check(F, "Código no formato da versão 5.1", A.code_address(code) is not None, code, "código inválido ou de versão antiga: %s" % code):
        return
    cands = A.teacher_candidates(code)
    reg(F, "Caminhos possíveis até o professor", "INFO" if cands else "FALHOU", "%d" % len(cands))
    achou = None
    for h in cands:
        t = time.time()
        pr = A.probe_teacher(h, code, timeout=4)
        dt = time.time() - t
        tipo = "este computador" if h.startswith("127.") else "rede local"
        reg(F, "Tentativa (%s)" % tipo, "PASSOU" if pr is True else "INFO", "respondeu em %.0f ms" % (dt * 1000) if pr is True else ("aula encerrada" if pr == "ended" else "sem resposta (%.1f s)" % dt))
        if pr is True and not achou:
            achou = h
    if not check(F, "Encontrou o computador do professor", achou, "", "não encontrei: mesma rede? Firewall do professor em rede Privada? Código certo?"):
        return
    F = "2 Aula"
    sid = "aluno-%s" % platform.node()[:20]
    nome = "Aluno %s" % platform.node()[:20]
    estado = {"last_msg": 0, "rev": None, "msgs": [], "rtt": []}

    def beat(**k):
        p = {"student_id": sid, "name": nome, "last_msg": estado["last_msg"], "where": "🎯 Missão · teste", "view": "missao"}
        p.update(k)
        st, r, dt = call(ba, "/api/class/beat", {"code": code, "payload": p}, timeout=15)
        if r.get("ok"):
            estado["rtt"].append(dt)
            for m in r.get("msgs", []):
                estado["last_msg"] = max(estado["last_msg"], m["id"])
                estado["msgs"].append(m)
                print("  📣 recado: %s" % m["text"])
            if estado["rev"] is None:
                estado["rev"] = r.get("rev")
        return r

    r = beat()
    if not check(F, "Entrou na aula", r.get("ok"), r.get("title", ""), r.get("error", str(r))):
        return
    st, f, _ = call(ba, "/api/session/fetch", {"code": code})
    check(F, "Recebeu a trilha", bool(f.get("track")), (f.get("track") or {}).get("n", ""), f.get("error", ""))

    def esperar(cond, segs, passo=3, **k):
        fim = time.time() + segs
        while time.time() < fim:
            r = beat(**k)
            if cond(r):
                return r
            time.sleep(passo)
        return None
    print("  … ativo por alguns segundos")
    r = esperar(lambda r: any(m["text"] == "TESTE-MSG-1" for m in estado["msgs"]), 30)
    check(F, "Recado do professor chegou", r is not None, "", "TESTE-MSG-1 não chegou em 30 s")
    print("  … simulando dificuldade (erros seguidos)")
    for _ in range(3):
        beat(fail_streak=4, errs=1, last_error="linha 2: type mismatch (teste)", stuck_s=30)
        time.sleep(3)
    print("  … pedindo ajuda")
    ha = int(time.time() * 1000)
    r = esperar(lambda r: r.get("help_ack"), 60, help=True, help_at=ha, help_text="teste de ajuda")
    check(F, "Professor respondeu o pedido de ajuda", r is not None, "", "sem resposta em 60 s")
    print("  … parado")
    for _ in range(3):
        beat(idle_s=400)
        time.sleep(3)
    print("  … esperando a troca de trilha")
    rev0 = estado["rev"]
    r = esperar(lambda r: r.get("rev") and r.get("rev") != rev0, 60)
    ok = r is not None
    if ok:
        f = call(ba, "/api/session/fetch", {"code": code})[1]
        ok = "versão 2" in ((f.get("track") or {}).get("n") or "")
    check(F, "Trilha nova chegou", ok, "", "a revisão da trilha não mudou em 60 s")
    beat(done_ids=["qr_m0", "qr_m1", "qr_m2"])
    beat(where="FIM-DO-TESTE")
    reg(F, "Tempo de cada sinal (ida e volta)", "PASSOU" if estado["rtt"] and max(estado["rtt"]) < 3 else "AVISO", stats(estado["rtt"]))
    TIMES["sinal do aluno: mediana (ms)"] = round(statistics.median(estado["rtt"]) * 1000) if estado["rtt"] else None


# =====================================================================================
def escrever(pasta, modo, app_path, versao):
    nome = {"local": "qed-sala-local", "professor": "qed-sala-professor", "aluno": "qed-sala-aluno"}[modo] + "-%s.md" % SO
    caminho = os.path.join(pasta, nome)
    n = {k: sum(1 for r in ROWS if r[2] == k) for k in ("PASSOU", "FALHOU", "AVISO", "PULOU")}
    L = ["# Teste da Sala de Aula (%s) — QED Studio %s (%s)" % (modo, versao, SO), "",
         "Gerado em %s · duração %.0fs" % (datetime.datetime.now().strftime("%d/%m/%Y %H:%M"), time.time() - T0), "",
         "**Resumo:** %d passaram · %d falharam · %d avisos · %d pulados" % (n["PASSOU"], n["FALHOU"], n["AVISO"], n["PULOU"]), ""]
    prob = [r for r in ROWS if r[2] in ("FALHOU", "AVISO")]
    if prob:
        L += ["## Problemas encontrados", ""] + ["- **%s** — %s: %s _%s_" % (r[2], r[0], r[1], r[3][:300]) for r in prob] + [""]
    L += ["## Todos os itens", "", "| Fase | Item | Resultado | Detalhe |", "|---|---|---|---|"]
    L += ["| %s | %s | %s | %s |" % (r[0], r[1], r[2], r[3].replace("|", "/").replace("\n", " ")[:300]) for r in ROWS]
    if TIMES:
        L += ["", "## Tempos", ""] + ["- %s: %s" % kv for kv in TIMES.items()]
    L += ["", "## Ambiente", "", "- **Sistema:** %s" % platform.platform(), "- **Python:** %s" % sys.version.split()[0], "- **App:** %s" % app_path]
    for t, b in EXTRA:
        L += ["", "### " + t, "", "```", b or "", "```"]
    with open(caminho, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return caminho, n


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Teste da Sala de Aula do QED Studio")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--local", action="store_true", help="teste completo num computador só")
    g.add_argument("--professor", action="store_true", help="computador do professor (teste entre dois computadores)")
    g.add_argument("--aluno", metavar="CODIGO", help="computador do aluno, com o código mostrado pelo professor")
    ap.add_argument("--app", help="caminho do lean_app.py")
    ap.add_argument("--saida", default="", help="pasta do relatório (padrão: pasta atual)")
    ap.add_argument("--minutos", type=int, default=15, help="(professor) quanto tempo esperar pelos alunos")
    ap.add_argument("--abrir", action="store_true", help="(professor) abre o painel desta sala de teste no navegador")
    a = ap.parse_args()
    app_path = achar_app(a.app)
    if not app_path:
        print("lean_app.py não encontrado. Use --app CAMINHO.")
        sys.exit(2)
    sem_proxy()
    tmp = tempfile.mkdtemp(prefix="qed-sala-teste-")
    if IS_WIN:
        os.environ["APPDATA"] = os.path.join(tmp, "appdata")
        os.environ["LOCALAPPDATA"] = os.path.join(tmp, "localappdata")
    else:
        os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "config")
    modo = "local" if a.local else "professor" if a.professor else "aluno"
    versao = "?"
    try:
        versao = carregar(app_path, "versao").APP_VERSION
    except Exception as e:
        print("Não consegui carregar o app: %s" % e)
        sys.exit(2)
    print("QED Studio %s — teste da Sala de Aula (%s)\nApp: %s" % (versao, modo, app_path))
    try:
        if modo == "local":
            modo_local(app_path)
        elif modo == "professor":
            modo_professor(app_path, a.minutos, a.abrir)
        else:
            modo_aluno(app_path, a.aluno)
    except KeyboardInterrupt:
        reg("—", "Interrompido pelo usuário", "AVISO")
    except Exception:
        reg("—", "O teste parou com um erro", "FALHOU", traceback.format_exc()[-1200:])
        EXTRA.append(("Erro", traceback.format_exc()))
    caminho, n = escrever(os.path.abspath(a.saida or os.getcwd()), modo, app_path, versao)
    print("\n== Resumo: %d passaram · %d falharam · %d avisos ==\nRelatório: %s\nEnvie esse arquivo ao desenvolvedor." % (n["PASSOU"], n["FALHOU"], n["AVISO"], caminho))
    os._exit(1 if n["FALHOU"] else 0)


if __name__ == "__main__":
    main()
