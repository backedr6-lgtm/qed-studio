#!/usr/bin/env python3
"""QED Studio — verificação visual automática (somente biblioteca padrão do Python 3.8+).

Abre o QED Studio num Chrome/Edge/Chromium SEM janela (modo "headless"), percorre as telas principais, tira prints,
mede problemas de layout (conteúdo cortado, diálogos sobrepostos, erros de JavaScript) e grava tudo numa pasta
com um relatório e um arquivo index.html para você olhar os prints. No fim cria um .zip para enviar ao desenvolvedor.

Não instala nada e não altera seus arquivos: usa pasta de trabalho, perfil do navegador e configuração temporários.

Uso:
    python qed_visual.py                      (procura o app instalado ou ao lado deste arquivo)
    python qed_visual.py --app CAMINHO\\lean_app.py --navegador CAMINHO\\msedge.exe --saida PASTA
    python qed_visual.py --rapido             (só o tamanho grande, sem repetir em janelas menores)
No Windows com o QED Studio instalado, use "Visual.bat".
"""
import argparse, base64, datetime, hashlib, html, importlib.util, json, os, platform, shutil, socket, struct, subprocess, sys, tempfile, threading, time, traceback, zipfile
import urllib.request

IS_WIN = os.name == "nt"
SHOTS = []      # {"file","titulo","tag","notas":[...]}
ERROS_JS = []
GERAL = []      # observações gerais


# ------------------------------------------------------------------ WebSocket mínimo (RFC 6455) + CDP
class WS:
    def __init__(self, host, port, path, timeout=60):
        self.s = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                        % (path, host, port, key)).encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = self.s.recv(4096)
            if not d:
                raise IOError("conexão fechada no handshake")
            buf += d
        head, self.buf = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise IOError("handshake recusado: " + head[:120].decode("latin1"))

    def _read(self, n):
        while len(self.buf) < n:
            d = self.s.recv(1 << 20)
            if not d:
                raise IOError("conexão fechada")
            self.buf += d
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, text):
        data = text.encode("utf-8")
        hdr = bytearray([0x81])
        n = len(data)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        self.s.sendall(bytes(hdr) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        msg = b""
        while True:
            b1, b2 = self._read(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            if op == 8:
                raise IOError("o navegador fechou a conexão")
            if op == 9:  # ping
                self.s.sendall(bytes([0x8A, 0x80 | len(payload)]) + b"\0\0\0\0" + payload if len(payload) < 126 else b"")
                continue
            msg += payload
            if b1 & 0x80:
                return msg.decode("utf-8", "replace")


class CDP:
    def __init__(self, ws):
        self.ws, self.n = ws, 0

    def call(self, method, timeout=90, **params):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        t0 = time.time()
        while True:
            if time.time() - t0 > timeout:
                raise TimeoutError(method)
            m = json.loads(self.ws.recv())
            if m.get("id") == mid:
                if "error" in m:
                    raise RuntimeError("%s: %s" % (method, m["error"].get("message")))
                return m.get("result", {})
            self.evento(m)

    def evento(self, m):
        meth, p = m.get("method"), m.get("params") or {}
        if meth == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            ERROS_JS.append("exceção: " + (d.get("exception", {}).get("description") or d.get("text") or "?")[:300])
        elif meth == "Runtime.consoleAPICalled" and p.get("type") == "error":
            ERROS_JS.append("console.error: " + " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300])
        elif meth == "Log.entryAdded" and (p.get("entry") or {}).get("level") == "error":
            e = p["entry"]
            if not any(x in (e.get("text", "") + e.get("url", "")) for x in ("403", "favicon")):
                ERROS_JS.append("log: " + e.get("text", "")[:200] + " " + e.get("url", "")[:100])

    def drain(self, secs=0.05):
        self.ws.s.settimeout(secs)
        try:
            while True:
                self.evento(json.loads(self.ws.recv()))
        except (socket.timeout, TimeoutError):
            pass
        finally:
            self.ws.s.settimeout(90)

    def ev(self, js, timeout=90):
        r = self.call("Runtime.evaluate", timeout=timeout, expression=js, awaitPromise=True, returnByValue=True)
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            raise RuntimeError("JS: " + (d.get("exception", {}).get("description") or d.get("text") or "?")[:300])
        return (r.get("result") or {}).get("value")

    def espera(self, cond_js, secs=30, passo=0.2):
        t0 = time.time()
        while time.time() - t0 < secs:
            try:
                if self.ev("!!(" + cond_js + ")"):
                    return True
            except Exception:
                pass
            time.sleep(passo)
        return False

    def tecla(self, key, code, ctrl=False, alt=False, text=""):
        mod = (2 if ctrl else 0) | (1 if alt else 0)
        self.call("Input.dispatchKeyEvent", type="keyDown", key=key, code=code, modifiers=mod, text=text, windowsVirtualKeyCode=ord(key.upper()) if len(key) == 1 else 0)
        self.call("Input.dispatchKeyEvent", type="keyUp", key=key, code=code, modifiers=mod)


LAYOUT_JS = r"""(()=>{const out=[],vw=innerWidth,vh=innerHeight;
const de=document.documentElement; if(de.scrollWidth>vw+2) out.push('a página é mais larga que a janela ('+de.scrollWidth+' > '+vw+' px)');
const abertos=[...document.querySelectorAll('dialog[open]')]; if(abertos.length>1) out.push('diálogos sobrepostos: '+abertos.map(d=>d.id||'?').join(', '));
for(const d of abertos){const r=d.getBoundingClientRect(); if(r.right>vw+2||r.left<-2||r.top<-2||r.bottom>vh+2) out.push('diálogo "'+(d.id||'?')+'" passa da janela ('+Math.round(r.left)+','+Math.round(r.top)+' → '+Math.round(r.right)+','+Math.round(r.bottom)+' em '+vw+'x'+vh+')')}
const top=document.getElementById('top'); if(top&&top.scrollWidth>top.clientWidth+2) out.push('a barra do topo tem conteúdo cortado ('+top.scrollWidth+' > '+top.clientWidth+' px)');
if(top){const fora=[...top.querySelectorAll('*')].filter(e=>e.offsetParent&&e.children.length===0&&e.getBoundingClientRect().width>0&&e.getBoundingClientRect().right>vw+1).map(e=>(e.textContent||e.id||'?').trim().slice(0,18)); if(fora.length) out.push('itens da barra do topo passam da borda direita: '+fora.slice(0,5).join(' | '))}
let cort=[]; document.querySelectorAll('button,.tab,.mode,label').forEach(b=>{if(b.offsetParent&&b.clientWidth>0&&b.scrollWidth>b.clientWidth+3&&getComputedStyle(b).overflow!=='visible')cort.push((b.textContent||b.id||'?').trim().slice(0,24))});
if(cort.length) out.push('texto cortado em '+cort.length+' botão(ões): '+cort.slice(0,6).join(' | '));
if((document.body.innerText||'').trim().length<40) out.push('a tela parece vazia');
const nao=[...document.querySelectorAll('*')].filter(e=>e.offsetParent&&/□|�/.test(e.childNodes.length===1&&e.firstChild.nodeType===3?e.textContent:'')).length; if(nao) out.push(nao+' elemento(s) com caractere quebrado (□/�)');
return out})()"""


# ------------------------------------------------------------------ navegador
def achar_navegador(arg):
    c = [arg] if arg else []
    if IS_WIN:
        for e in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            for r in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                c.append(os.path.join(os.environ.get(e, ""), r))
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "msedge", "chrome", "brave-browser"):
        if shutil.which(n):
            c.append(shutil.which(n))
    for p in c:
        if p and os.path.isfile(p):
            return p
    return None


def abrir_navegador(exe, perfil, env, w, h):
    args = [exe, "--headless=new", "--disable-gpu", "--remote-debugging-port=0", "--user-data-dir=" + perfil, "--no-first-run", "--no-default-browser-check",
            "--disable-extensions", "--hide-scrollbars", "--window-size=%d,%d" % (w, h), "--force-color-profile=srgb", "about:blank"]
    if not IS_WIN and hasattr(os, "geteuid") and os.geteuid() == 0:
        args += ["--no-sandbox", "--disable-dev-shm-usage"]
    kw = {"creationflags": 0x08000000} if IS_WIN else {}
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **kw)
    f = os.path.join(perfil, "DevToolsActivePort")
    for _ in range(150):
        if os.path.isfile(f) and len(open(f).read().split()) >= 2:
            break
        if proc.poll() is not None:
            raise RuntimeError("o navegador fechou ao iniciar (código %s)" % proc.returncode)
        time.sleep(0.2)
    else:
        raise RuntimeError("o navegador não abriu a porta de depuração em 30 s")
    port = int(open(f).read().split()[0])
    alvo = None
    for _ in range(50):
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:%d/json/list" % port, timeout=5) as r:
                for t in json.load(r):
                    if t.get("type") == "page":
                        alvo = t
                        break
        except Exception:
            pass
        if alvo:
            break
        time.sleep(0.2)
    if not alvo:
        raise RuntimeError("nenhuma aba encontrada no navegador")
    path = "/" + alvo["webSocketDebuggerUrl"].split("://", 1)[1].split("/", 1)[1]
    return proc, CDP(WS("127.0.0.1", port, path))


# ------------------------------------------------------------------ roteiro
class Sessao:
    def __init__(self, cdp, pasta, base, tem_lean):
        self.c, self.pasta, self.base, self.lean = cdp, pasta, base, tem_lean
        self.n = 0
        self.tag = ""

    def viewport(self, w, h):
        self.c.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
        time.sleep(0.4)

    def shot(self, nome, titulo, espera=0.5, layout=True, notas=None):
        time.sleep(espera)
        self.c.drain()
        self.n += 1
        arq = "%02d_%s_%s.png" % (self.n, self.tag, nome)
        r = self.c.call("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        with open(os.path.join(self.pasta, arq), "wb") as f:
            f.write(base64.b64decode(r["data"]))
        n = list(notas or [])
        if layout:
            try:
                n += [x for x in (self.c.ev(LAYOUT_JS) or [])]
            except Exception as e:
                n.append("não consegui medir o layout: %s" % e)
        SHOTS.append({"file": arq, "titulo": titulo, "tag": self.tag, "notas": n})
        print("  %s %s%s" % ("⚠" if n else "✔", arq, ("  → " + "; ".join(n)[:140]) if n else ""))

    def ev(self, js, t=90):
        try:
            return self.c.ev(js, t)
        except Exception as e:
            GERAL.append("[%s] falha ao executar passo: %s" % (self.tag, str(e)[:200]))
            return None


SRC_EDIT = ("-- Bem-vindo! O Lean verifica este arquivo sozinho.\ntheorem soma_comm (a b : Nat) : a + b = b + a := by\n  omega\n\n#eval 2 + 2\n\n"
            "theorem falta (p q : Prop) (hp : p) : p ∧ q := by\n  constructor\n  · exact hp\n  · sorry\n\ntheorem erro (n : Nat) : n + 0 = n + 1 := by\n  rfl\n")
SRC_LIMPO = "theorem limpo (p : Prop) (hp : p) : p := by\n  exact hp\n"

MEAS_PROJ = """(()=>{const g=[...$('gut').children];const gTop=i=>g[i-1].getBoundingClientRect().top;const cl=$('cl').getBoundingClientRect().top;return {LH:LH,delta:Math.round(cl-gTop(CURL))}})()"""


def roteiro(S, completo, tem_lean):
    c = S.c
    S.viewport(S.w, S.h)
    c.call("Page.navigate", url=S.base)
    c.espera("document.readyState==='complete' && typeof closeDialogs==='function'", 40)
    time.sleep(1.2)
    S.shot("inicio", "Tela inicial ao abrir (com o Check-up, se estiver ligado)", 0.6)
    if S.ev("$('preflight').open"):
        S.ev("document.getElementById('pf_cfg')&&document.getElementById('pf_cfg').click()")
        S.shot("cfg_pelo_checkup", "Configurações aberta a partir do Check-up (não pode haver dois diálogos sobrepostos)", 0.8)
    S.ev("closeDialogs()")
    time.sleep(0.5)
    S.ev("applyTheme('aurora')")
    S.ev("openPreflight()")
    S.shot("checkup", "Check-up (🩺): ✔ ⚠ ○ coerentes com o que está instalado", 0.9)
    S.ev("closeDialogs()")
    S.ev("openAbout()")
    S.shot("sobre", "Janela Sobre: logo, versão, autor, botão copiar informações", 0.5)
    S.ev("closeDialogs()")
    S.ev("document.getElementById('cfg').click()")
    S.shot("cfg_lean", "Configurações — aba Lean & Mathlib", 0.9)
    for t, nome in (("ct_ai", "IA & Manuais"), ("ct_ui", "Aparência & Oficina"), ("ct_ws", "Workspace")):
        S.ev("document.querySelector('.ctabs [data-ct=%s]').click()" % t)
        S.shot("cfg_" + t, "Configurações — aba " + nome, 0.4)
    S.ev("document.getElementById('c_x').click()")
    # editor com erro / aviso
    S.ev("(async()=>{await api('/api/file',{path:'visual.lean',content:%s});await api('/api/file',{path:'limpo.lean',content:%s});await loadTree();await openFile('visual.lean')})()" % (json.dumps(SRC_EDIT), json.dumps(SRC_LIMPO)))
    if tem_lean:
        ok = c.espera("LASTMSG.length>=2", 120)
        S.shot("editor_problemas", "Editor: erro vermelho (linha do 'rfl'), aviso amarelo (sorry), contador e lista de Problemas", 0.6,
               None if ok else ["a verificação automática não terminou em 120 s"])
        if ok:
            st = S.ev("({err:errL.size,warn:warnL.size,np:document.getElementById('np').textContent,msgs:LASTMSG.length})") or {}
            if not st.get("err") or not st.get("warn"):
                GERAL.append("[%s] esperava ao menos 1 erro e 1 aviso marcados; veio %s" % (S.tag, st))
        # troca de arquivo: nada do arquivo anterior pode ficar
        S.ev("openFile('limpo.lean')")
        time.sleep(0.15)
        res = S.ev("({last:LASTMSG.length,err:errL.size,warn:warnL.size,prob:document.querySelectorAll('#p_prob .pb').length,np:document.getElementById('np').textContent})") or {}
        limpo = res and not res.get("last") and not res.get("err") and not res.get("warn") and not res.get("prob")
        S.shot("troca_de_arquivo", "Logo após trocar para 'limpo.lean': NÃO pode aparecer vermelho/amarelo do arquivo anterior", 0.0,
               [] if limpo else ["marcas do arquivo anterior apareceram no arquivo novo: %s" % res])
        c.espera("document.getElementById('s_chk').textContent.indexOf('✔')>=0", 60)
        S.shot("arquivo_limpo", "Arquivo limpo depois da checagem automática (✔)", 0.3)
        S.ev("openFile('visual.lean')")
        c.espera("LASTMSG.length>=2", 30)
        # painel de objetivo
        S.ev("jump(9,4);goal(true)")
        time.sleep(3.5)
        S.shot("objetivo", "Painel de objetivo (hipóteses e meta ⊢, Antes → Depois) na linha do 'constructor'", 0.3)
        # digitação: a checagem automática dispara sozinha
        S.ev("(()=>{window.__t0=Date.now();const t=document.getElementById('code');t.focus();t.value=t.value+'\\n-- auto';t.dispatchEvent(new Event('input',{bubbles:true}))})()")
        auto = c.espera("document.getElementById('s_chk').textContent.indexOf('⏳')>=0 || (Date.now()-window.__t0)>1500 && /[✔✖]/.test(document.getElementById('s_chk').textContent)", 15)
        GERAL.append("[%s] checagem automática após digitar: %s" % (S.tag, "disparou sozinha" if auto else "NÃO disparou em 15 s"))
        S.ev("document.querySelector('[data-p=out]').click()")
        S.shot("saida", "Painel Saída", 0.4)
        S.ev("document.querySelector('[data-p=prob]').click()")
    else:
        S.shot("editor_sem_lean", "Editor (Lean não instalado: sem checagem)", 0.6)
        GERAL.append("[%s] Lean não encontrado: etapas de verificação foram puladas" % S.tag)
    if completo:
        for v, nome in (("sym", "Símbolos"), ("tat", "Táticas"), ("ex", "Exemplos")):
            S.ev("side('%s')" % v)
            S.shot("lateral_" + v, "Barra lateral: " + nome, 0.4)
        S.ev("side('files');OPEN_DIRS.add('aventura');rtree()")
        S.shot("arvore", "Árvore de arquivos", 0.4)
        c.call("Input.dispatchKeyEvent", type="keyDown", key="Control", code="ControlLeft", modifiers=2)
        S.ev("document.dispatchEvent(new KeyboardEvent('keydown',{key:'k',ctrlKey:true,bubbles:true}))")
        S.shot("paleta", "Paleta de comandos (Ctrl+K)", 0.5)
        S.ev("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));closeDialogs()")
        S.ev("$('keys').showModal()")
        S.shot("atalhos", "Janela de atalhos de teclado", 0.4)
        S.ev("closeDialogs()")
        # temas
        temas = S.ev("THEMES.map(t=>t[0])") or ["aurora"]
        for t in temas:
            S.ev("applyTheme('%s')" % t)
            S.shot("tema_" + t, "Editor no tema '%s' (contraste e legibilidade)" % t, 0.4)
        S.ev("applyTheme('aurora')")
    # projetor
    S.ev("jump(5,4)")
    S.ev("$('prjb').click()")
    time.sleep(0.8)
    S.ev("jump(5,4)")
    time.sleep(0.4)
    m = S.ev(MEAS_PROJ) or {}
    delta = m.get("delta")
    notas = []
    if delta is None or abs(delta) > 3:
        notas.append("a linha do cursor não alinha com a numeração (desvio %s px)" % delta)
    S.shot("projetor", "Modo Projetor: fonte grande; o resultado do #eval deve ficar alinhado à linha dele", 0.3, notas)
    S.ev("$('pj_x').click()")
    time.sleep(0.5)
    # aventura
    S.ev("gameOpen()")
    S.shot("aventura_mapa", "Aventura: mapa com os 12 módulos", 0.8)
    if completo:
        S.ev("ALL.forEach(m=>PROG[m.id]=PROG[m.id]||1)")
        n_missoes = S.ev("ALL.length")
        GERAL.append("[%s] missões carregadas: %s" % (S.tag, n_missoes))
        for mid in ("m5", "m6", "m8", "m9", "m12", "m10"):
            S.ev("openMission(ALL.find(m=>m.id==='%s'),true)" % mid)
            S.shot("missao_" + mid, "Missão %s (lição, quiz, pares, lacunas, quebra-cabeça...)" % mid, 0.5)
        S.ev("openMission(ALL.find(m=>m.id==='m27'))")
        S.shot("missao_codigo", "Missão de código com editor e painel de objetivo", 1.5)
        S.ev("closeSideOverlays&&closeSideOverlays()")
        S.ev("openStudio('prof','live')")
        S.shot("sala_abrir", "Sala de Aula — abrir uma sala (professor)", 1.0)
        S.ev("$('oc_title').value='Teste visual';$('oc_go').click()")
        time.sleep(1.5)
        S.shot("sala_telao", "Telão de entrada (código grande e alunos que entraram)", 0.5)
        S.ev("document.querySelector('.pj-x')&&document.querySelector('.pj-x').click()")
        S.ev("api('/api/class/beat',{host:'',code:STUDIO_SESS,payload:{student_id:'v1',name:'Aluno Visual',where:'🎯 Missão · teste',fail_streak:4,last_error:'type mismatch',help:true,help_at:1}})")
        time.sleep(2.5)
        S.shot("sala_ao_vivo", "Painel ao vivo: cartões coloridos por status (ajuda, dificuldade, parado…)", 0.5)
        S.ev("LIVE_VIEW='mapa';drawLiveBody()")
        S.shot("sala_mapa", "Mapa da trilha (aluno × missão)", 0.4)
        S.ev("LIVE_VIEW='cards';drawLiveBody();openDrawer('v1')")
        S.shot("sala_aluno_detalhe", "Detalhes do aluno (painel lateral)", 0.5)
        S.ev("api('/api/session/close',{code:STUDIO_SESS,archive:false}).then(()=>{STUDIO_SESS='';drawPage()})")
        time.sleep(0.8)
        S.ev("STUDIO_MODE='aluno';SL_PAGE.aluno='aula';drawPage()")
        S.shot("sala_aluno_entrar", "Sala de Aula — aluno: entrar só com o código", 1.0)
        S.ev("closeSideOverlays();$('cert_name').value='Ana Beatriz';$('s_rank').click()")
        S.shot("certificado", "Certificado (pré-visualização)", 0.9)
        S.ev("closeDialogs()")
        S.ev("setTimeout(()=>chatAsk('teste',false),0);0")  # sem esperar a resposta da IA (pode demorar muito em CPU)
        S.shot("chat_ia", "Painel de IA (mensagem de orientação se não houver IA configurada; com Ollama local pode ficar em 'Pensando…')", 2.0)
    S.ev("closeSideOverlays&&closeSideOverlays();F=[];cur=-1;show()")
    S.shot("boas_vindas", "Tela de boas-vindas (sem arquivo aberto)", 0.6)


# ------------------------------------------------------------------ relatório
def escrever_relatorio(pasta, versao, info, so):
    problemas = [(s["file"], s["titulo"], n) for s in SHOTS for n in s["notas"]]
    L = ["# Relatório visual — QED Studio %s (%s)" % (versao, so), "", "Gerado em %s" % datetime.datetime.now().strftime("%d/%m/%Y %H:%M"), "",
         "**Resumo:** %d capturas · %d problema(s) de layout · %d erro(s) de JavaScript" % (len(SHOTS), len(problemas), len(ERROS_JS)), ""]
    L += ["## Ambiente", ""] + ["- **%s:** %s" % kv for kv in info.items()] + [""]
    if problemas:
        L += ["## Problemas de layout detectados", ""] + ["- `%s` — %s: %s" % p for p in problemas] + [""]
    if ERROS_JS:
        L += ["## Erros de JavaScript", ""] + ["- " + e for e in sorted(set(ERROS_JS))[:40]] + [""]
    if GERAL:
        L += ["## Observações", ""] + ["- " + g for g in GERAL] + [""]
    L += ["## Capturas", ""]
    for s in SHOTS:
        L.append("### %s\n%s\n\n![%s](%s)\n" % (s["file"], s["titulo"] + ("  \n**⚠ " + "; ".join(s["notas"]) + "**" if s["notas"] else ""), s["file"], s["file"]))
    L += ["## Conferir olhando as imagens", "",
          "- [ ] Textos legíveis, acentos corretos, sem sobreposição.", "- [ ] Logo da coruja inteiro e nítido (inicio, sobre).",
          "- [ ] Vermelho = erro, amarelo = aviso, verde = sucesso, em todos os temas.", "- [ ] Modo projetor: `→ 4` alinhado com a linha do `#eval`.",
          "- [ ] Layout nas 3 larguras (1400, 1100 e 720 px): nada cortado."]
    with open(os.path.join(pasta, "relatorio.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    H = ["<!doctype html><meta charset=utf-8><title>QED Studio — relatório visual</title><style>body{font:15px system-ui;margin:20px;background:#111;color:#eee}"
         "h1{font-size:20px}.g{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:16px}.c{background:#1c1c24;border-radius:10px;padding:10px}"
         ".c img{width:100%;border-radius:6px;cursor:zoom-in}.n{color:#ffb347;font-size:13px}.ok{color:#7ee787;font-size:13px}a{color:#9ecbff}</style>",
         "<h1>QED Studio %s — %s</h1><p>%d capturas · %d problema(s) de layout · %d erro(s) de JS</p>" % (html.escape(versao), so, len(SHOTS), len(problemas), len(ERROS_JS)), "<div class=g>"]
    for s in SHOTS:
        H.append("<div class=c><b>%s</b><br><small>%s</small><br><a href='%s' target=_blank><img loading=lazy src='%s'></a>%s</div>" % (
            html.escape(s["file"]), html.escape(s["titulo"]), s["file"], s["file"],
            "<div class=n>⚠ " + html.escape("; ".join(s["notas"])) + "</div>" if s["notas"] else "<div class=ok>✔ sem problemas medidos</div>"))
    H.append("</div>")
    with open(os.path.join(pasta, "index.html"), "w", encoding="utf-8") as f:
        f.write("\n".join(H))
    z = pasta.rstrip("\\/") + ".zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for fn in sorted(os.listdir(pasta)):
            zf.write(os.path.join(pasta, fn), os.path.basename(pasta) + "/" + fn)
    return z, len(problemas)


def achar_app(arg):
    aqui = os.path.dirname(os.path.abspath(__file__))
    for c in (arg, os.path.join(aqui, "lean_app.py"), os.path.join(aqui, "app", "lean_app.py"), os.path.join(aqui, "..", "app", "lean_app.py"),
              os.path.join(os.environ.get("ProgramFiles", ""), "QED Studio", "app", "lean_app.py"), "/usr/lib/qed-studio/lean_app.py"):
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Verificação visual do QED Studio")
    ap.add_argument("--app")
    ap.add_argument("--navegador", help="caminho do Chrome/Edge/Chromium")
    ap.add_argument("--saida", default="", help="pasta onde criar o relatório (padrão: pasta atual)")
    ap.add_argument("--rapido", action="store_true", help="só a janela grande, sem repetir em tamanhos menores")
    a = ap.parse_args()
    app_path = achar_app(a.app)
    exe = achar_navegador(a.navegador)
    print("QED Studio — verificação visual (%s)" % datetime.datetime.now().strftime("%d/%m/%Y %H:%M"))
    if not app_path:
        print("lean_app.py não encontrado. Use --app CAMINHO.")
        sys.exit(2)
    if not exe:
        print("Nenhum Chrome/Edge/Chromium encontrado. Use --navegador CAMINHO.")
        sys.exit(2)
    print("App: %s\nNavegador: %s" % (app_path, exe))
    env_navegador = dict(os.environ)
    tmp = tempfile.mkdtemp(prefix="qedvisual-")
    # isola a configuração do app (tema etc.) para não alterar a do usuário
    if IS_WIN:
        os.environ["APPDATA"] = os.path.join(tmp, "appdata")
    else:
        os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "config")
    elan_bin = os.path.join(os.path.expanduser("~"), ".elan", "bin")
    if os.path.isdir(elan_bin):
        os.environ["PATH"] = elan_bin + os.pathsep + os.environ.get("PATH", "")
    spec = importlib.util.spec_from_file_location("lean_app", app_path)
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    ws = tempfile.mkdtemp(prefix="Minhas Provas ção ", dir=tmp)
    app.ARGS = app.default_args(project=ws)
    try:
        app.add_elan_path()
    except Exception:
        pass
    app.seed_workspace()
    srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
    app.SRV = srv
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    so = "windows" if IS_WIN else "linux"
    pasta = os.path.join(os.path.abspath(a.saida or os.getcwd()), "qed-visual-%s" % so)
    shutil.rmtree(pasta, ignore_errors=True)
    os.makedirs(pasta)
    tem_lean = bool(shutil.which("lean"))
    perfil = os.path.join(tmp, "perfil")
    os.makedirs(perfil)
    proc = None
    try:
        tamanhos = [(1400, 860, "grande", True)] + ([] if a.rapido else [(1100, 720, "media", False), (720, 900, "estreita", False)])
        proc, cdp = abrir_navegador(exe, perfil, env_navegador, 1400, 860)
        for m in ("Page.enable", "Runtime.enable", "Log.enable"):
            cdp.call(m)
        S = Sessao(cdp, pasta, base, tem_lean)
        for w, h, tag, completo in tamanhos:
            print("\n== Janela %dx%d (%s) ==" % (w, h, tag))
            S.w, S.h, S.tag = w, h, tag
            try:
                roteiro(S, completo, tem_lean)
            except Exception:
                GERAL.append("[%s] o roteiro parou: %s" % (tag, traceback.format_exc()[-500:]))
                print("  ✖ o roteiro parou neste tamanho (veja o relatório)")
        cdp.drain(0.5)
        try:
            versao = cdp.ev("document.getElementById('app_ver')&&document.getElementById('app_ver').textContent") or app.APP_VERSION
        except Exception:
            versao = app.APP_VERSION
        info = {"Sistema": platform.platform(), "Navegador": exe, "App": app_path, "Versão do app": app.APP_VERSION, "Lean": shutil.which("lean") or "não encontrado",
                "Selo da versão na tela": versao}
        z, nprob = escrever_relatorio(pasta, app.APP_VERSION, info, so)
        print("\n== %d capturas, %d problema(s) de layout, %d erro(s) de JavaScript ==" % (len(SHOTS), nprob, len(set(ERROS_JS))))
        print("Abra %s para ver os prints.\nEnvie este arquivo ao desenvolvedor:\n  %s" % (os.path.join(pasta, "index.html"), z))
    except Exception:
        print("\nFalha geral: " + traceback.format_exc())
        GERAL.append("falha geral: " + traceback.format_exc()[-600:])
        try:
            escrever_relatorio(pasta, getattr(app, "APP_VERSION", "?"), {"Sistema": platform.platform(), "Navegador": exe}, so)
        except Exception:
            pass
    finally:
        try:
            if proc:
                proc.terminate()
        except Exception:
            pass
        try:
            app.final_cleanup()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    os._exit(0)


if __name__ == "__main__":
    main()
