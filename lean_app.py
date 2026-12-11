#!/usr/bin/env python3
"""QED Studio (local). Roda o SEU Lean + Mathlib automático e leve.
Autor: Edvaldo Reis · Licença MIT

Uso:   python3 lean_app.py [--project /caminho/do/projeto] [--port 8877]
Requer: Python 3.8+ e Lean 4 instalado (elan). Sem pip install.
"""
import argparse, base64, collections, hashlib, hmac, json, os, platform, re, secrets, shutil, socket, subprocess, sys, tarfile, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, webbrowser, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IS_WIN = os.name == "nt"
if IS_WIN:
    # App de janela (pythonw): sem isto, cada chamada a lean/lake/git abriria uma janela preta de console.
    _CREATE_NO_WINDOW = 0x08000000
    _orig_popen_init = subprocess.Popen.__init__
    def _popen_no_console(self, *a, **kw):
        if not kw.get("creationflags"):
            kw["creationflags"] = _CREATE_NO_WINDOW
        _orig_popen_init(self, *a, **kw)
    subprocess.Popen.__init__ = _popen_no_console

def default_args(**over):
    """Configuração padrão: permite usar as funções (e testá-las) sem passar por main()."""
    ns = argparse.Namespace(
        project=os.path.join(os.path.expanduser("~"), "lean-projetos"), port=8877, browser=False,
        ai="", model="", url="", key="", no_mathlib=False, theme="aurora", fs=14, progress={},
        auto_mathlib=True, show_preflight=True, offline_mode=False, projector_mode=False, proj_fs=22, fast_check=True,
        hidden_files=[], share_lan=False, student_session={})
    for k, v in over.items():
        setattr(ns, k, v)
    return ns

ARGS = default_args()
SRV = None
APP_VERSION = "5.1.3"
APP_NAME = "QED Studio"
APP_SLUG = "qed-studio"
LOG = collections.deque(maxlen=400)
LAST = {}
CACHE_ROOT = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local"), APP_SLUG) if os.name == "nt" else os.path.join(os.path.expanduser("~"), ".cache", APP_SLUG)
LOGFILE = os.path.join(CACHE_ROOT, "debug.log")
DOCS_DIR = os.path.join(CACHE_ROOT, "lean-docs")
LAKE_ENV_CACHE = {}

CANDIDATE_MATHLIB_IMPORTS = [
    "Mathlib.Tactic.Common",
    "Mathlib.Tactic.Ring",
    "Mathlib.Tactic.Linarith",
    "Mathlib.Tactic.NormNum",
    "Mathlib.Tactic.Positivity",
    "Mathlib.Tactic.FieldSimp",
    "Mathlib.Tactic.GCongr",
    "Mathlib.Tactic.PushNeg",
    "Mathlib.Basic.Real.Basic",
    "Mathlib.Data.Real.Basic",
    "Mathlib.Data.Real.Sqrt",
    "Mathlib.Basic.Complex.Basic",
    "Mathlib.Data.Complex.Basic",
    "Mathlib.Algebra.Order.Field.Basic",
    "Mathlib.Algebra.Group.Defs",
    "Mathlib.Algebra.Ring.Defs",
    "Mathlib.Topology.Basic",
    "Mathlib.Topology.MetricSpace.Basic",
    "Mathlib.Analysis.Normed.Group.Basic",
    "Mathlib.Analysis.Normed.Field.Basic",
    "Mathlib.Analysis.SpecialFunctions.Trigonometric.Basic",
    "Mathlib.Analysis.Calculus.Deriv.Basic",
    "Mathlib.Geometry.Manifold.ChartedSpace",
    "Mathlib.Geometry.Manifold.IsManifold.Basic",
]

OFFICIAL_DOC_SOURCES = [
    ("tpil4_intro", "Theorem Proving in Lean 4 (Introdução e Proposições)",
     "https://raw.githubusercontent.com/leanprover/theorem_proving_in_lean4/master/TPIL/Propositions.md"),
    ("tpil4_tactics", "Theorem Proving in Lean 4 (Táticas)",
     "https://raw.githubusercontent.com/leanprover/theorem_proving_in_lean4/master/TPIL/Tactics.md"),
    ("tpil4_inductive", "Theorem Proving in Lean 4 (Tipos Indutivos e Padrões)",
     "https://raw.githubusercontent.com/leanprover/theorem_proving_in_lean4/master/TPIL/InductiveTypes.md"),
    ("lean4_releases", "Lean 4 Release Notes (GitHub)",
     "https://raw.githubusercontent.com/leanprover/lean4/master/RELEASES.md"),
    ("mathlib4_readme", "Mathlib4 README e Convenções (GitHub)",
     "https://raw.githubusercontent.com/leanprover-community/mathlib4/master/README.md"),
]

def log(kind, msg):
    for k in (getattr(ARGS, "key", ""),) + tuple(os.environ.get(v, "") for v in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY")):
        if k:
            msg = msg.replace(k, "***")
    line = "%s [%s] %s" % (time.strftime("%H:%M:%S"), kind, msg)
    LOG.append(line)
    try:
        os.makedirs(os.path.dirname(LOGFILE), exist_ok=True)
        if os.path.exists(LOGFILE) and os.path.getsize(LOGFILE) > 1000000:
            os.remove(LOGFILE)
        with open(LOGFILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass

def cfg_path():
    base = os.environ.get("APPDATA") if os.name == "nt" else (os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"))
    root = base or os.path.expanduser("~")
    return os.path.join(root, APP_SLUG, "config.json")

def load_cfg():
    try:
        with open(cfg_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def cfg_set(key, value):
    """Grava uma única chave na configuração sem mexer nas outras."""
    try:
        c = load_cfg()
        c[key] = value
        p = cfg_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(c, f)
    except Exception as e:
        log("config", "não consegui gravar %s: %s" % (key, e))

def save_cfg():
    base = os.environ.get("APPDATA") if os.name == "nt" else (os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"))
    p = os.path.join(base or os.path.expanduser("~"), APP_SLUG, "config.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    payload = {
        "ai": getattr(ARGS, "ai", ""),
        "model": getattr(ARGS, "model", ""),
        "url": getattr(ARGS, "url", ""),
        "key": getattr(ARGS, "key", ""),
        "workspace": getattr(ARGS, "project", ""),
        "theme": getattr(ARGS, "theme", "aurora"),
        "fs": getattr(ARGS, "fs", 14),
        "progress": getattr(ARGS, "progress", {}),
        "auto_mathlib": getattr(ARGS, "auto_mathlib", True),
        "show_preflight": getattr(ARGS, "show_preflight", True),
        "offline_mode": getattr(ARGS, "offline_mode", False),
        "projector_mode": getattr(ARGS, "projector_mode", False),
        "proj_fs": getattr(ARGS, "proj_fs", 22),
        "fast_check": getattr(ARGS, "fast_check", True),
        "hidden_files": getattr(ARGS, "hidden_files", []),
        "share_lan": getattr(ARGS, "share_lan", False),
        "student_session": getattr(ARGS, "student_session", {}),
        "shortcuts_done": bool(load_cfg().get("shortcuts_done")),
    }
    old = load_cfg()
    for k in ("defender_done", "janela"):  # marcas internas que não vêm do ARGS
        if k in old:
            payload[k] = old[k]
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass

def detect_ram_gb():
    try:
        if hasattr(os, "sysconf") and "SC_PAGE_SIZE" in os.sysconf_names and "SC_PHYS_PAGES" in os.sysconf_names:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            return round(total / (1024 ** 3), 1)
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes
            class MEMSTAT(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMSTAT()
            st.dwLength = ctypes.sizeof(MEMSTAT)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return round(st.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            pass
    return 4.0

def recommended_ollama_model():
    return "qwen2.5-coder:3b" if detect_ram_gb() >= 8.0 else "qwen2.5-coder:1.5b"

_OLLAMA_CACHE = [0.0, False]

def ollama_reachable(max_age=4.0):
    now = time.time()
    if now - _OLLAMA_CACHE[0] < max_age:
        return _OLLAMA_CACHE[1]
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.0) as r:
            ok = r.status == 200
    except Exception:
        ok = False
    _OLLAMA_CACHE[0], _OLLAMA_CACHE[1] = time.time(), ok
    return ok

def docs_ready():
    if not os.path.isdir(DOCS_DIR):
        return False
    return any(fn.endswith(".md") and os.path.getsize(os.path.join(DOCS_DIR, fn)) > 200 for fn in os.listdir(DOCS_DIR))

JOB = {"name": "", "running": False, "ok": None, "project": "", "auto": False, "lines": collections.deque(maxlen=250)}
JOB_CANCEL = False
JOB_LOCK = threading.RLock()

_PROG_RE = re.compile(r"(\d+\s*/\s*\d+|\d+(\.\d+)?\s*%)")

def job_log(line, replace_progress=True):
    """Acrescenta uma linha ao registro da tarefa (mostrado no Check-up).
    Linhas de progresso repetidas ("12/6000", "35%") e o aviso ⏳ substituem a anterior em vez de inundar a lista."""
    line = str(line).rstrip()[:300]
    if not line:
        return
    lf = JOB.get("logfile")
    if lf:  # registro completo (sem resumir o progresso), para o diagnóstico e para suporte
        try:
            with open(lf, "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + line + "\n")
        except OSError:
            pass
    with JOB_LOCK:
        lines = JOB["lines"]
        if replace_progress and lines:
            last = lines[-1]
            same_kind = (last.startswith("⏳") and line.startswith("⏳")) or (
                _PROG_RE.search(last) and _PROG_RE.search(line) and last.split()[:1] == line.split()[:1])
            if same_kind:
                lines[-1] = line
                return
        lines.append(line)

def job_snapshot():
    with JOB_LOCK:
        return {"name": JOB["name"], "running": JOB["running"], "ok": JOB["ok"], "project": JOB["project"],
                "auto": JOB["auto"], "lines": list(JOB["lines"])}

def set_cancel(v=True):
    global JOB_CANCEL
    with JOB_LOCK:
        JOB_CANCEL = bool(v)

def add_elan_path():
    paths = []
    elan = os.path.join(os.path.expanduser("~"), ".elan", "bin")
    if os.path.isdir(elan):
        paths.append(elan)
    local_bin = os.path.join(os.path.expanduser("~"), ".local", "bin")
    if os.path.isdir(local_bin):
        paths.append(local_bin)
    oll = os.path.join(os.path.expanduser("~"), ".local", "share", APP_SLUG, "ollama", "bin")
    if os.path.isdir(oll):
        paths.append(oll)
    cur = os.environ.get("PATH", "")
    for p in paths:
        if p not in cur.split(os.pathsep):
            cur = p + os.pathsep + cur
    os.environ["PATH"] = cur
    return bool(shutil.which("lean"))

def is_mathlib_dir(d):
    if not d or not os.path.isdir(d):
        return False
    if not (os.path.isfile(os.path.join(d, "lakefile.toml")) or os.path.isfile(os.path.join(d, "lakefile.lean"))):
        return False
    if os.path.isdir(os.path.join(d, ".lake", "packages", "mathlib")):
        return True
    for lf in ("lakefile.toml", "lakefile.lean"):
        p = os.path.join(d, lf)
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    if "mathlib" in f.read().lower():
                        return True
            except OSError:
                pass
    return False

def has_mathlib_cache(d):
    return bool(d and os.path.isdir(os.path.join(d, ".lake", "packages", "mathlib")))

def _path_is_safe(p):
    """No Windows, o Lean/Lake e o cache da Mathlib falham com espaço ou acento no caminho."""
    return " " not in p and all(ord(c) < 128 for c in p)

def windows_safe_bases():
    if os.name != "nt":
        return []
    drive = os.environ.get("SystemDrive", "C:") + "\\"
    return [b for b in (os.path.join(drive, "QED"), os.path.join(os.environ.get("PUBLIC") or drive + "Users\\Public", "QED")) if _path_is_safe(b)]

def mathlib_base():
    """Onde criar a pasta mathlib_pronto. No Windows, se a pasta de trabalho tiver espaço/acento
    (ex.: C:\\Users\\Maria José), usa C:\\QED (ou C:\\Users\\Public\\QED)."""
    base = ARGS.project or os.path.join(os.path.expanduser("~"), "lean-projetos")
    if os.name != "nt" or _path_is_safe(base):
        return base
    for b in windows_safe_bases():
        try:
            os.makedirs(b, exist_ok=True)
            t = os.path.join(b, ".qed-teste")
            with open(t, "w") as f:
                f.write("ok")
            os.remove(t)
            return b
        except OSError:
            continue
    return base

def find_mathlib_project():
    cands = []
    ws = getattr(ARGS, "project", "") or ""
    default_base = os.path.join(os.path.expanduser("~"), "lean-projetos")
    for base in [ws, default_base] + windows_safe_bases():
        if not base or not os.path.isdir(base):
            continue
        if is_mathlib_dir(base):
            cands.append(base)
        pronto = os.path.join(base, "mathlib_pronto")
        if is_mathlib_dir(pronto):
            cands.append(pronto)
        try:
            for name in sorted(os.listdir(base)):
                sub = os.path.join(base, name)
                if not name.startswith(".") and is_mathlib_dir(sub) and sub not in cands:
                    cands.append(sub)
        except OSError:
            pass
    for c in cands:
        if has_mathlib_cache(c):
            return c
    return cands[0] if cands else ""

def is_deprecated_module(lean_file):
    if not os.path.isfile(lean_file):
        return False
    try:
        with open(lean_file, encoding="utf-8", errors="replace") as f:
            head = f.read(1500)
        return "deprecated_module" in head
    except OSError:
        return False

def available_mathlib_imports(proj):
    pkg = os.path.join(proj, ".lake", "packages", "mathlib")
    if not os.path.isdir(pkg):
        return []
    out = []
    for mod in CANDIDATE_MATHLIB_IMPORTS:
        rel = os.path.join(*mod.split("."))
        lean_f = os.path.join(pkg, rel + ".lean")
        olean_f = os.path.join(pkg, ".lake", "build", "lib", "lean", rel + ".olean")
        if is_deprecated_module(lean_f):
            continue
        if os.path.isfile(lean_f) or os.path.isfile(olean_f):
            out.append(mod)
    return out

def mathlib_oleans(proj, enough=2500):
    """Quantos .olean da Mathlib existem (para até 'enough'). Sem eles, o Lake compilaria a Mathlib do zero (horas)."""
    root = os.path.join(proj, ".lake", "packages", "mathlib", ".lake", "build", "lib", "lean", "Mathlib")
    n, stack = 0, [root]
    while stack and n < enough:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.name.endswith(".olean"):
                        n += 1
        except OSError:
            pass
    return n

def auto_mathlib_olean(proj):
    return os.path.join(proj, ".lake", "build", "lib", "lean", "AutoMathlib.olean")

def setup_auto_mathlib(proj, build=True, show=False):
    """Gera e pré-compila um módulo enxuto AutoMathlib.olean para carregamento rápido e leve."""
    if not proj or not has_mathlib_cache(proj):
        return False
    mods = available_mathlib_imports(proj)
    if not mods:
        return False
    am_lean = os.path.join(proj, "AutoMathlib.lean")
    desired = "-- Ambiente Mathlib leve e pré-compilado (gerado automaticamente pelo QED Studio)\n" + "\n".join("import " + m for m in mods) + "\n"
    try:
        cur_txt = _read_text(am_lean) if os.path.isfile(am_lean) else ""
        if cur_txt != desired:
            with open(am_lean, "w", encoding="utf-8") as f:
                f.write(desired)
        toml_p = os.path.join(proj, "lakefile.toml")
        lean_p = os.path.join(proj, "lakefile.lean")
        if os.path.isfile(toml_p):
            t = _read_text(toml_p)
            if "AutoMathlib" not in t:
                with open(toml_p, "a", encoding="utf-8") as f:
                    f.write('\n[[lean_lib]]\nname = "AutoMathlib"\n')
        elif os.path.isfile(lean_p):
            t = _read_text(lean_p)
            if "AutoMathlib" not in t:
                with open(lean_p, "a", encoding="utf-8") as f:
                    f.write("\nlean_lib AutoMathlib\n")
    except OSError as e:
        log("mathlib", "erro ao preparar AutoMathlib.lean: %s" % e)
        return False

    olean = auto_mathlib_olean(proj)
    need_build = not os.path.isfile(olean) or (os.path.getmtime(am_lean) > os.path.getmtime(olean))
    if build and need_build:
        if not shutil.which("lake"):
            log("mathlib", "lake não encontrado para compilar AutoMathlib")
            return False
        if mathlib_oleans(proj, 500) < 500:
            log("mathlib", "cache da Mathlib ausente em %s: não compilo do zero" % proj)
            if show:
                job_log("✖ O cache pré-compilado da Mathlib não está na pasta. Sem ele, o Lean teria de compilar a Mathlib inteira (horas). "
                        "Rode “Preparar Mathlib” de novo.")
            return False
        log("mathlib", "compilando AutoMathlib.olean em %s" % proj)
        if show:  # dentro de uma tarefa: mostra a saída e o ⏳, sem limite curto
            ok = sh(["lake", "build", "AutoMathlib"], cwd=proj, watch=[os.path.join(proj, ".lake", "build")])()
            rc, err = (0 if ok else 1), ""
        else:
            rc, _, err = run(["lake", "build", "AutoMathlib"], cwd=proj, timeout=1800)
        LAKE_ENV_CACHE.pop(proj, None)
        if rc != 0:
            log("mathlib", "falha ao compilar AutoMathlib: %s" % err[:200])
            return False
    return os.path.isfile(olean)

def project_toolchain(proj):
    try:
        with open(os.path.join(proj, "lean-toolchain"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""

def pin_toolchain(env, proj):
    """Garante que o Lean usado com a Mathlib é o MESMO da pasta da Mathlib (o do lean-toolchain).
    No Windows, o executável é procurado no PATH do próprio app (não no PATH dado ao processo); sem isto,
    o 'lean' padrão (ex.: 4.36) tentaria ler a Mathlib compilada para outro Lean (ex.: 4.37) → 'incompatible header'."""
    tc = project_toolchain(proj)
    exe = None
    if tc:
        env["ELAN_TOOLCHAIN"] = tc  # o elan respeita esta variável
        elan_home = os.environ.get("ELAN_HOME") or os.path.join(os.path.expanduser("~"), ".elan")
        d = os.path.join(elan_home, "toolchains", tc.replace("/", "--").replace(":", "---"), "bin")
        for n in ("lean.exe", "lean") if os.name == "nt" else ("lean",):
            if os.path.isfile(os.path.join(d, n)):
                exe = os.path.join(d, n)
                break
    if not exe:
        exe = shutil.which("lean", path=env.get("PATH"))
    if exe:
        env["QED_LEAN"] = exe
    return env

def get_lake_env(proj):
    if not proj:
        return None
    if proj in LAKE_ENV_CACHE:
        return LAKE_ENV_CACHE[proj]
    if not shutil.which("lake"):
        return None
    # Portátil: o próprio Python imprime o ambiente que o lake montou (no Windows não existe `printenv`).
    probe = "import os,json;print('QEDENV'+json.dumps(dict(os.environ)))"
    py = sys.executable or "python3"
    if os.path.basename(py).lower() == "pythonw.exe" and os.path.isfile(os.path.join(os.path.dirname(py), "python.exe")):
        py = os.path.join(os.path.dirname(py), "python.exe")  # pythonw não tem saída padrão garantida
    rc, out, _ = run(["lake", "env", py, "-c", probe], cwd=proj, timeout=60)
    got = None
    for line in (out or "").splitlines():
        if line.startswith("QEDENV"):
            try:
                got = json.loads(line[6:])
            except ValueError:
                got = None
    if rc == 0 and got:
        low = {k.upper(): v for k, v in got.items()}
        if "LEAN_PATH" in low:
            env = os.environ.copy()
            for k in ("LEAN_PATH", "LEAN_SRC_PATH", "PATH", "DYLD_LIBRARY_PATH", "LD_LIBRARY_PATH"):
                if k in low:
                    env[k] = low[k]
            pin_toolchain(env, proj)
            LAKE_ENV_CACHE[proj] = env
            return env
    return None

def _git_env():
    """Ambiente para lake/git nas instalações: nunca parar esperando senha e aceitar caminhos longos no Windows."""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    if os.name == "nt":
        n = int(env.get("GIT_CONFIG_COUNT", "0") or 0)
        env["GIT_CONFIG_KEY_%d" % n], env["GIT_CONFIG_VALUE_%d" % n] = "core.longpaths", "true"
        env["GIT_CONFIG_COUNT"] = str(n + 1)
    return env

def _dir_mb(paths):
    """Tamanho total (MB) das pastas, para mostrar que o download/extração está andando."""
    total = 0
    stack = [p for p in paths if p and os.path.isdir(p)]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total / 1e6

def _fmt_elapsed(sec):
    sec = int(sec)
    return "%d min %02d s" % (sec // 60, sec % 60) if sec >= 60 else "%d s" % sec

def mathlib_watch_dirs(proj=None):
    """Pastas que crescem durante a instalação do Mathlib (código, cache e o Lean da versão da Mathlib)."""
    home = os.path.expanduser("~")
    ds = [os.path.join(os.environ.get("ELAN_HOME") or os.path.join(home, ".elan"), "toolchains"),
          os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(home, ".cache"), "mathlib")]
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        ds.append(os.path.join(os.environ["LOCALAPPDATA"], "mathlib"))
    if proj:
        ds.append(os.path.join(proj, ".lake"))
    return ds

def sh(cmd, cwd=None, watch=None, quiet_after=8, env=None):
    """Roda um comando mostrando a saída no Check-up. Se ele ficar em silêncio (git e lake não mostram
    progresso fora de um terminal), publica a cada poucos segundos ⏳ tempo decorrido + MB já baixados."""
    def fn():
        if JOB_CANCEL:
            job_log("⏸ Tarefa pausada pelo usuário.")
            return False
        try:
            p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 text=True, encoding="utf-8", errors="replace", env=env)
        except FileNotFoundError:
            job_log("✖ Comando não encontrado: %s" % cmd[0])
            return False
        import queue
        q = queue.Queue()
        def reader():
            try:
                for line in p.stdout:
                    q.put(line)
            finally:
                q.put(None)
        threading.Thread(target=reader, daemon=True).start()
        t0 = last_out = time.time()
        mb0 = _dir_mb(watch) if watch else 0.0
        last_beat = 0.0
        while True:
            try:
                line = q.get(timeout=1.0)
            except Exception:
                line = ""
            if line is None:
                break
            if JOB_CANCEL:
                try:
                    p.terminate()
                except Exception:
                    pass
                job_log("⏸ Tarefa pausada pelo usuário.")
                return False
            now = time.time()
            if line and line.strip():
                job_log(line.rstrip()[:300])
                last_out = now
            elif now - last_out >= quiet_after and now - last_beat >= 4:
                last_beat = now
                extra = ""
                if watch:
                    mb = _dir_mb(watch) - mb0
                    extra = " · %s gravados em disco" % ("%.1f GB" % (mb / 1000) if mb >= 1000 else "%.0f MB" % max(mb, 0))
                job_log("⏳ Ainda trabalhando… %s%s" % (_fmt_elapsed(now - t0), extra))
        rc = p.wait()
        if rc != 0:
            job_log("✖ O comando terminou com código %s: %s" % (rc, " ".join(str(c) for c in cmd)[:200]))
        return rc == 0
    return fn

def start_job(name, steps, auto=False, on_done=None):
    with JOB_LOCK:
        if JOB["running"]:
            return False
        set_cancel(False)
        JOB.update(name=name, running=True, ok=None, auto=auto, logfile="")
        JOB["lines"].clear()
    try:
        os.makedirs(CACHE_ROOT, exist_ok=True)
        lf = os.path.join(CACHE_ROOT, "tarefa-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] + ".log")
        with open(lf, "w", encoding="utf-8") as f:
            f.write("QED Studio %s · %s · %s\n%s\n" % (APP_VERSION, name, time.strftime("%Y-%m-%d %H:%M"), platform.platform()))
        JOB["logfile"] = lf
    except OSError:
        pass
    def work():
        ok = True
        try:
            for label, fn in steps:
                if JOB_CANCEL:
                    ok = False
                    break
                job_log("▶ " + label)
                if not fn():
                    ok = False
                    if not JOB_CANCEL:
                        job_log("✖ Falhou nesta etapa: " + label)
                    break
        except BaseException as e:  # nada pode deixar a tarefa "rodando para sempre"
            try:
                job_log("ERRO: %s" % e)
            except Exception:
                pass
            ok = False
        if ok:
            MATHLIB_BROKEN["why"] = ""
        try:
            lsp_reset()
        except Exception:
            pass  # Lean/Mathlib/AutoMathlib podem ter mudado: o servidor recarrega na próxima verificação
        with JOB_LOCK:
            JOB.update(running=False, ok=ok)
            tail = " / ".join(list(JOB["lines"])[-15:])[:2000]
        log("tarefa", "%s ok=%s | %s" % (name, ok, tail))
        if on_done:
            try:
                on_done(ok)
            except Exception as e:
                log("tarefa", "erro no encadeamento pós-%s: %s" % (name, e))
    threading.Thread(target=work, daemon=True).start()
    return True

def _download(urls, dest, label="arquivo"):
    """Baixa o primeiro URL que funcionar, com progresso em %, cancelável."""
    last = None
    for url in urls:
        try:
            job_log("Baixando " + url)
            req = urllib.request.Request(url, headers={"User-Agent": "QED-Studio/" + APP_VERSION})
            with urllib.request.urlopen(req, timeout=60) as r, open(dest + ".part", "wb") as f:
                total = int(r.headers.get("content-length") or 0)
                got, step = 0, 0
                while True:
                    if JOB_CANCEL:
                        return False
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if total and got * 100 // total >= step:
                        job_log("   %d%% · %.0f MB" % (got * 100 // total, got / 1e6))
                        step = got * 100 // total + 10
            if total and got < total:
                raise IOError("download incompleto")
            os.replace(dest + ".part", dest)
            return True
        except Exception as e:
            last = e
            job_log("   falhou: %s" % e)
    job_log("✖ Não consegui baixar o %s (%s). Verifique a conexão." % (label, last))
    return False

def _safe_extract_zip(zpath, dest):
    import zipfile
    dest_r = os.path.realpath(dest)
    with zipfile.ZipFile(zpath) as zf:
        names = zf.namelist()
        for i, m in enumerate(zf.infolist()):
            if JOB_CANCEL:
                return False
            target = os.path.realpath(os.path.join(dest_r, m.filename))
            if target != dest_r and not target.startswith(dest_r + os.sep):
                raise ValueError("caminho inseguro no pacote: " + m.filename)
            zf.extract(m, dest_r)
            if (i + 1) % 20 == 0:
                job_log("   … %d de %d arquivos extraídos" % (i + 1, len(names)))
    return True

def job_install():
    if os.name == "nt":
        tmpd = os.path.join(tempfile.gettempdir(), "qed-elan")
        zpath = os.path.join(tmpd, "elan.zip")
        def fetch_win():
            if getattr(ARGS, "offline_mode", False):
                job_log("Modo Oficina 100% Offline ativo: desative-o para instalar o Lean.")
                return False
            shutil.rmtree(tmpd, ignore_errors=True)
            os.makedirs(tmpd, exist_ok=True)
            return _download(["https://github.com/leanprover/elan/releases/latest/download/elan-x86_64-pc-windows-msvc.zip"], zpath, "instalador do Lean (elan)") \
                and _safe_extract_zip(zpath, tmpd)
        def run_win():
            exe = os.path.join(tmpd, "elan-init.exe")
            if not os.path.isfile(exe):
                job_log("✖ elan-init.exe não encontrado no pacote.")
                return False
            return sh([exe, "-y", "--default-toolchain", "stable"])()
        def check_win():
            ok = add_elan_path()
            job_log("✔ Lean instalado em %s" % os.path.join(os.path.expanduser("~"), ".elan") if ok else "Lean ainda não encontrado no PATH.")
            shutil.rmtree(tmpd, ignore_errors=True)
            return ok
        return start_job("instalar Lean", [
            ("Baixando o instalador oficial do elan para Windows", fetch_win),
            ("Instalando elan + Lean estável (sem administrador; pode levar alguns minutos)", run_win),
            ("Conferindo a instalação", check_win)])
    path = os.path.join(tempfile.gettempdir(), "elan-init.sh")
    def fetch():
        with urllib.request.urlopen("https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh", timeout=60) as r, open(path, "wb") as f:
            f.write(r.read())
        return True
    def check_path():
        ok = add_elan_path()
        job_log("Lean encontrado." if ok else "Lean ainda não encontrado no PATH.")
        return ok
    return start_job("instalar Lean", [
        ("Baixando o instalador do elan", fetch),
        ("Instalando elan + Lean estável (pode levar alguns minutos)", sh(["sh", path, "-y", "--default-toolchain", "stable"])),
        ("Conferindo a instalação", check_path)
    ])

def job_mathlib(name="mathlib_pronto", auto=False, cache_only=False, olean_only=False):
    name = "".join(c for c in (name or "") if c.isalnum() or c in "_-") or "mathlib_pronto"
    base = mathlib_base()
    proj = os.path.join(base, name)
    def stop_lean():
        # No Windows, um Lean aberto prende os arquivos da Mathlib e o download do cache falha.
        lsp_reset(sync=True)
        _WARM["t"] = time.time()
        ws = ARGS.project or ""
        if os.name == "nt" and ws and not _path_is_safe(ws) and base != ws:
            job_log("ℹ Sua pasta tem espaço ou acento no caminho (%s). O Lean no Windows falha com esses caminhos, "
                    "então a Mathlib vai para %s. Seus arquivos continuam onde estão." % (ws, base))
        job_log("Pasta da Mathlib: " + proj)
        return True
    def check_cache():
        n = mathlib_oleans(proj)
        if n >= 2500:
            job_log("✔ Cache conferido: arquivos compilados da Mathlib presentes.")
            return True
        job_log("⚠ O cache veio incompleto (%d arquivos). Baixando de novo, à força (lake exe cache get!)…" % n)
        lsp_reset(sync=True)
        sh(["lake", "exe", "cache", "get!"], cwd=proj, watch=mathlib_watch_dirs(proj), env=_git_env())()
        n = mathlib_oleans(proj)
        if n >= 2500:
            job_log("✔ Cache conferido.")
            return True
        job_log("✖ O cache da Mathlib não foi baixado (%d arquivos). Causas comuns no Windows: antivírus bloqueando a "
                "extração (use 🛡 Acelerar no Check-up), internet instável ou VPN (ex.: Cloudflare WARP). "
                "O registro completo está em %s." % (n, JOB.get("logfile") or "debug.log"))
        return False
    def need_git():
        ok = bool(shutil.which("git"))
        if not ok:
            job_log("git não encontrado. Instale o Git for Windows (https://git-scm.com/download/win ou: winget install Git.Git) e abra o QED Studio de novo." if os.name == "nt" else "git não encontrado. Instale com: sudo apt install git")
        return ok
    def mk():
        os.makedirs(base, exist_ok=True)
        if os.path.isdir(proj) and (os.path.isfile(os.path.join(proj, "lakefile.toml")) or os.path.isfile(os.path.join(proj, "lakefile.lean"))):
            if os.path.isdir(os.path.join(proj, ".lake", "packages", "mathlib", "Mathlib")):
                job_log("Pasta já existe, reaproveitando: " + proj)
                return True
            job_log("⚠ A pasta de uma tentativa anterior ficou incompleta (sem o código da Mathlib). Atualizando as dependências (lake update)…")
            return sh(["lake", "update"], cwd=proj, watch=mathlib_watch_dirs(proj), env=_git_env())()
        job_log("ℹ Primeira vez: baixa o Lean da versão da Mathlib, o código da Mathlib (GitHub) e o cache já compilado "
                "(~5 GB no disco). Leva de 10 a 40 min, dependendo da internet; o progresso aparece abaixo.")
        if os.name == "nt":
            job_log("ℹ No Windows, o antivírus (Defender) examina cada arquivo extraído e pode dobrar o tempo. "
                    "Use “Acelerar no Windows” no Check-up para excluir só as pastas do Lean/Mathlib.")
        return sh(["lake", "+leanprover-community/mathlib4:lean-toolchain", "new", name, "math"], cwd=base,
                  watch=mathlib_watch_dirs(proj), env=_git_env())()
    def precompile():
        job_log("Gerando módulo pré-compilado leve (AutoMathlib.olean)…")
        if not setup_auto_mathlib(proj, build=True, show=True):
            job_log("✖ Falha ao pré-compilar AutoMathlib.olean. Confira se o cache do Mathlib foi baixado corretamente.")
            log("mathlib", "falha na pré-compilação de AutoMathlib.olean em %s" % proj)
            return False
        get_lake_env(proj)
        return True
    def done():
        JOB["project"] = proj
        save_cfg()
        return True
    if olean_only:
        target_proj = find_mathlib_project() or proj
        return start_job("compilar AutoMathlib.olean", [
            ("Fechando o Lean", lambda: (lsp_reset(sync=True) or True)),
            ("Compilando módulo leve AutoMathlib.olean", lambda: setup_auto_mathlib(target_proj, build=True, show=True)),
            ("Atualizando cache de ambiente", lambda: (get_lake_env(target_proj) is not None or True))
        ], auto=auto)
    if cache_only:
        target_proj = find_mathlib_project() or proj
        return start_job("atualizar cache Mathlib", [
            ("Verificando git", need_git),
            ("Fechando o Lean", lambda: (lsp_reset(sync=True) or True)),
            ("Baixando cache atualizado (lake exe cache get)", sh(["lake", "exe", "cache", "get"], cwd=target_proj, watch=mathlib_watch_dirs(target_proj), env=_git_env())),
            ("Recompilando AutoMathlib.olean", lambda: setup_auto_mathlib(target_proj, build=True, show=True))
        ], auto=auto)
    return start_job("preparar pasta Mathlib", [
        ("Verificando git", need_git),
        ("Fechando o Lean e escolhendo a pasta", stop_lean),
        ("Criando a pasta pronta " + name, mk),
        ("Baixando o cache pré-compilado do Mathlib", lambda: sh(["lake", "exe", "cache", "get"], cwd=proj, watch=mathlib_watch_dirs(proj), env=_git_env())() or True),
        ("Conferindo o cache", check_cache),  # se o download falhou, tenta de novo à força e explica
        ("Pré-compilando ambiente leve (AutoMathlib)", precompile),
        ("Concluindo configuração", done)
    ], auto=auto)

OLLAMA_HOME = os.path.join(CACHE_ROOT, "ollama") if os.name == "nt" else os.path.join(os.path.expanduser("~"), ".local", "share", APP_SLUG, "ollama")

class _ZstdReader:
    """Leitor zstd em fluxo usando a libzstd do sistema via ctypes (sem pip e sem o programa zstd)."""
    def __init__(self, raw):
        import ctypes, ctypes.util
        cands = [ctypes.util.find_library("zstd"), "libzstd.so.1", "libzstd.1.dylib", "libzstd.dylib", "libzstd.dll", "zstd.dll"]
        z = None
        for name in [c for c in cands if c]:
            try:
                z = ctypes.CDLL(name)
                break
            except OSError:
                continue
        if z is None:
            try:
                raw.close()
            except Exception:
                pass
            raise OSError("libzstd não encontrada (instale o pacote zstd)")
        class Buf(ctypes.Structure):
            _fields_ = [("ptr", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]
        z.ZSTD_createDCtx.restype = ctypes.c_void_p
        z.ZSTD_freeDCtx.argtypes = [ctypes.c_void_p]
        z.ZSTD_decompressStream.restype = ctypes.c_size_t
        z.ZSTD_decompressStream.argtypes = [ctypes.c_void_p, ctypes.POINTER(Buf), ctypes.POINTER(Buf)]
        z.ZSTD_isError.restype = ctypes.c_uint
        z.ZSTD_isError.argtypes = [ctypes.c_size_t]
        z.ZSTD_getErrorName.restype = ctypes.c_char_p
        z.ZSTD_getErrorName.argtypes = [ctypes.c_size_t]
        try:
            z.ZSTD_DCtx_setParameter.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        except AttributeError:
            pass
        self.ct, self.z, self.Buf, self.raw = ctypes, z, Buf, raw
        self.dctx = z.ZSTD_createDCtx()
        if not self.dctx:
            raise OSError("libzstd: falha ao criar o contexto")
        try:
            z.ZSTD_DCtx_setParameter(self.dctx, 100, 31)  # ZSTD_d_windowLogMax: aceita janelas longas
        except Exception:
            pass
        self.inbuf = b""
        self.inpos = 0
        self.out = bytearray()
        self.eof = False
        self.outcap = 1 << 17
        self.outmem = ctypes.create_string_buffer(self.outcap)
    def _fill(self):
        ct = self.ct
        while not self.out and not self.eof:
            if self.inpos >= len(self.inbuf):
                # drena o que o decodificador ainda guarda antes de ler mais entrada
                ob = self.Buf(ct.cast(self.outmem, ct.c_void_p), self.outcap, 0)
                ib = self.Buf(None, 0, 0)
                ret = self.z.ZSTD_decompressStream(self.dctx, ct.byref(ob), ct.byref(ib))
                if self.z.ZSTD_isError(ret):
                    raise OSError("libzstd: " + self.z.ZSTD_getErrorName(ret).decode())
                if ob.pos:
                    self.out += self.outmem.raw[:ob.pos]
                    continue
                self.inbuf = self.raw.read(1 << 17)
                self.inpos = 0
                if not self.inbuf:
                    self.eof = True
                    break
            src = ct.create_string_buffer(self.inbuf[self.inpos:], len(self.inbuf) - self.inpos)
            ib = self.Buf(ct.cast(src, ct.c_void_p), len(self.inbuf) - self.inpos, 0)
            ob = self.Buf(ct.cast(self.outmem, ct.c_void_p), self.outcap, 0)
            ret = self.z.ZSTD_decompressStream(self.dctx, ct.byref(ob), ct.byref(ib))
            if self.z.ZSTD_isError(ret):
                raise OSError("libzstd: " + self.z.ZSTD_getErrorName(ret).decode())
            self.inpos += ib.pos
            if ob.pos:
                self.out += self.outmem.raw[:ob.pos]
    def read(self, n=-1):
        if n is None or n < 0:
            chunks = []
            while True:
                c = self.read(1 << 20)
                if not c:
                    return b"".join(chunks)
                chunks.append(c)
        if not self.out:
            self._fill()
        piece = bytes(self.out[:n])
        del self.out[:n]
        return piece
    def close(self):
        if self.dctx:
            self.z.ZSTD_freeDCtx(self.dctx)
            self.dctx = None
        try:
            self.raw.close()
        except Exception:
            pass
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self.close()
        return False
    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

def _zstd_stream(path):
    """Abre um .zst como fluxo de leitura: programa zstd → Python 3.14 → libzstd via ctypes."""
    exe = shutil.which("zstd") or shutil.which("unzstd")
    if exe:
        p = subprocess.Popen([exe, "-dc", "--", path] if os.path.basename(exe) == "zstd" else [exe, "-c", "--", path],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return p.stdout, "programa zstd", p
    try:
        from compression import zstd as _pyz  # Python 3.14+
        return _pyz.open(path, "rb"), "zstd do Python", None
    except Exception:
        pass
    fh = open(path, "rb")
    try:
        return _ZstdReader(fh), "libzstd do sistema", None
    except Exception:
        fh.close()
        raise

def _safe_extract_tar(fileobj, dest):
    dest_r = os.path.realpath(dest)
    n = 0
    with tarfile.open(fileobj=fileobj, mode="r|") as tf:
        for m in tf:
            if JOB_CANCEL:
                return False
            target = os.path.realpath(os.path.join(dest_r, m.name))
            if target != dest_r and not target.startswith(dest_r + os.sep):
                raise ValueError("caminho inseguro no pacote: " + m.name)
            if m.issym() or m.islnk():
                link_t = os.path.realpath(os.path.join(os.path.dirname(target), m.linkname)) if m.issym() else os.path.realpath(os.path.join(dest_r, m.linkname))
                if link_t != dest_r and not link_t.startswith(dest_r + os.sep):
                    raise ValueError("link inseguro no pacote: " + m.name)
            if not (m.isfile() or m.isdir() or m.issym() or m.islnk()):
                continue
            try:
                tf.extract(m, dest_r, filter="data")
            except TypeError:
                tf.extract(m, dest_r)
            n += 1
            if n % 25 == 0:
                job_log("   … %d arquivos extraídos" % n)
    job_log("   %d arquivos extraídos." % n)
    return True

def ollama_exe():
    """Ollama do sistema ou o instalado pelo QED Studio na pasta do usuário."""
    local = os.path.join(OLLAMA_HOME, "ollama.exe") if os.name == "nt" else os.path.join(OLLAMA_HOME, "bin", "ollama")
    progs = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe") if os.name == "nt" else ""
    return shutil.which("ollama") or (local if os.path.isfile(local) and (os.name == "nt" or os.access(local, os.X_OK)) else None) \
        or (progs if progs and os.path.isfile(progs) else None)

def start_ollama_server(wait=9.0):
    if ollama_reachable(max_age=0):
        return True
    exe = ollama_exe()
    if not exe:
        return False
    try:
        logf = open(os.path.join(CACHE_ROOT, "ollama-serve.log"), "ab")
        kw = {"start_new_session": True} if os.name != "nt" else {}
        subprocess.Popen([exe, "serve"], stdout=logf, stderr=logf, stdin=subprocess.DEVNULL, **kw)
    except Exception as e:
        log("ia", "falha ao iniciar ollama serve: %s" % e)
        return False
    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(0.5)
        if ollama_reachable(max_age=0):
            return True
    return False

def ollama_model_present(model):
    """Confere no disco (sem precisar do serviço) se o modelo já foi baixado pelo Ollama."""
    if not model:
        return False
    name, _, tag = model.partition(":")
    tag = tag or "latest"
    if "/" not in name:
        name = "library/" + name
    roots = [os.environ.get("OLLAMA_MODELS") or "", os.path.join(os.path.expanduser("~"), ".ollama", "models"), "/usr/share/ollama/.ollama/models"]
    for root in roots:
        if root and os.path.isfile(os.path.join(root, "manifests", "registry.ollama.ai", *name.split("/"), tag)):
            return True
    if ollama_reachable():
        try:
            return any(m == model or m == model + ":latest" for m in list_models({"name": "ollama", "key": ""}))
        except Exception:
            pass
    return False

def job_ollama(model=None):
    model = model or recommended_ollama_model()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "")
    pkg = os.path.join(tempfile.gettempdir(), "qed-ollama-linux-%s.tar.zst" % (arch or "x"))

    def install_cli():
        exe = ollama_exe()
        if exe:
            job_log("Ollama já instalado: " + exe)
            return True
        if os.name == "nt":
            if getattr(ARGS, "offline_mode", False):
                job_log("Modo Oficina 100% Offline ativo: desative-o para baixar o Ollama.")
                return False
            os.makedirs(CACHE_ROOT, exist_ok=True)
            zpath = os.path.join(CACHE_ROOT, "ollama-windows-amd64.zip")
            job_log("Instalação SEM administrador, só para o seu usuário, em " + OLLAMA_HOME)
            if not _download(["https://ollama.com/download/ollama-windows-amd64.zip",
                              "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip"], zpath, "Ollama"):
                return False
            stage = OLLAMA_HOME + ".novo"
            shutil.rmtree(stage, ignore_errors=True)
            try:
                if not _safe_extract_zip(zpath, stage):
                    return False
            except Exception as e:
                job_log("✖ Falha ao extrair: %s" % e)
                return False
            finally:
                try:
                    os.remove(zpath)
                except OSError:
                    pass
            if not os.path.isfile(os.path.join(stage, "ollama.exe")):
                job_log("✖ O pacote baixado não contém ollama.exe.")
                return False
            shutil.rmtree(OLLAMA_HOME, ignore_errors=True)
            os.replace(stage, OLLAMA_HOME)
            job_log("✔ Ollama instalado (sem administrador) em " + OLLAMA_HOME)
            return True
        if sys.platform == "darwin":
            job_log("No macOS, instale o Ollama pelo site https://ollama.com/download e depois clique de novo.")
            return False
        if not arch:
            job_log("Arquitetura %s não suportada pelo Ollama." % platform.machine())
            return False
        if getattr(ARGS, "offline_mode", False):
            job_log("Modo Oficina 100% Offline ativo: desative-o em ⚙ → Aparência & Oficina para baixar o Ollama.")
            return False
        os.makedirs(os.path.dirname(OLLAMA_HOME), exist_ok=True)
        free_gb = shutil.disk_usage(os.path.dirname(OLLAMA_HOME)).free / 1e9
        if free_gb < 6:
            job_log("⚠ Pouco espaço livre (%.1f GB). O Ollama + modelo precisam de ~6 GB." % free_gb)
        job_log("Instalação SEM senha, só para o seu usuário, em " + OLLAMA_HOME)
        urls = ["https://ollama.com/download/ollama-linux-%s.tar.zst" % arch,
                "https://github.com/ollama/ollama/releases/latest/download/ollama-linux-%s.tar.zst" % arch]
        last = None
        for url in urls:
            try:
                job_log("Baixando " + url)
                req = urllib.request.Request(url, headers={"User-Agent": "QED-Studio/" + APP_VERSION})
                with urllib.request.urlopen(req, timeout=60) as r, open(pkg + ".part", "wb") as f:
                    total = int(r.headers.get("content-length") or 0)
                    got, step = 0, 0
                    while True:
                        if JOB_CANCEL:
                            return False
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        pct = int(got * 100 / total) if total else 0
                        if (total and pct >= step) or (not total and got // (50 << 20) > step):
                            job_log("   %s%.0f MB baixados" % (("%d%% · " % pct) if total else "", got / 1e6))
                            step = pct + 10 if total else got // (50 << 20)
                if total and got < total:
                    raise IOError("download incompleto (%d de %d bytes)" % (got, total))
                os.replace(pkg + ".part", pkg)
                break
            except Exception as e:
                last = e
                job_log("   falhou: %s" % e)
        else:
            job_log("✖ Não consegui baixar o Ollama (%s). Verifique a conexão." % last)
            return False
        stage = OLLAMA_HOME + ".novo"
        shutil.rmtree(stage, ignore_errors=True)
        os.makedirs(stage)
        proc = None
        try:
            stream, how, proc = _zstd_stream(pkg)
            job_log("Extraindo (descompactador: %s)…" % how)
            ok = _safe_extract_tar(stream, stage)
            try:
                stream.close()
            except Exception:
                pass
            if proc is not None and proc.wait() != 0:
                raise OSError("o programa zstd retornou erro")
            if not ok:
                return False
        except Exception as e:
            job_log("✖ Falha ao extrair: %s" % e)
            job_log("Alternativa: instale o zstd (sudo apt install zstd) e clique de novo.")
            shutil.rmtree(stage, ignore_errors=True)
            return False
        finally:
            try:
                os.remove(pkg)
            except OSError:
                pass
        if not os.path.isfile(os.path.join(stage, "bin", "ollama")):
            job_log("✖ O pacote baixado não contém bin/ollama.")
            shutil.rmtree(stage, ignore_errors=True)
            return False
        shutil.rmtree(OLLAMA_HOME, ignore_errors=True)
        os.replace(stage, OLLAMA_HOME)
        os.chmod(os.path.join(OLLAMA_HOME, "bin", "ollama"), 0o755)
        bindir = os.path.join(os.path.expanduser("~"), ".local", "bin")
        os.makedirs(bindir, exist_ok=True)
        link = os.path.join(bindir, "ollama")
        try:
            if os.path.islink(link) or not os.path.exists(link):
                if os.path.lexists(link):
                    os.remove(link)
                os.symlink(os.path.join(OLLAMA_HOME, "bin", "ollama"), link)
        except OSError as e:
            job_log("(atalho em ~/.local/bin não criado: %s)" % e)
        add_elan_path()
        rc, out, err = run([os.path.join(OLLAMA_HOME, "bin", "ollama"), "--version"], timeout=30)
        mv = re.search(r"(\d+\.\d+\.\d+)", (out or "") + (err or ""))
        job_log("✔ Ollama %s instalado (sem senha) em %s" % (mv.group(1) if mv else "", OLLAMA_HOME))
        return True

    def ensure_srv():
        if start_ollama_server(wait=20):
            job_log("Serviço local do Ollama ativo em 127.0.0.1:11434.")
            return True
        job_log("✖ O serviço do Ollama não respondeu. Veja %s" % os.path.join(CACHE_ROOT, "ollama-serve.log"))
        return False

    def pull_model():
        exe = ollama_exe()
        if not exe:
            return False
        try:
            if model in list_models({"name": "ollama", "key": ""}):
                job_log("Modelo %s já está baixado." % model)
                return True
        except Exception:
            pass
        job_log("Baixando %s do repositório oficial do Ollama…" % model)
        req = urllib.request.Request("http://127.0.0.1:11434/api/pull", data=json.dumps({"model": model, "stream": True}).encode("utf-8"),
                                     headers={"content-type": "application/json"})
        marks = {}
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                for line in resp:
                    if JOB_CANCEL:
                        return False
                    line = line.strip()
                    if not line:
                        continue
                    d = json.loads(line.decode("utf-8", "replace"))
                    if d.get("error"):
                        job_log("✖ " + str(d["error"])[:300])
                        return False
                    st = str(d.get("status") or "")
                    if d.get("total") and d.get("completed") is not None:
                        pct = int(d["completed"] * 100 / max(1, d["total"]))
                        if pct >= marks.get(st, -10) + 10 or (pct == 100 and marks.get(st) != 100):
                            marks[st] = pct
                            job_log("   %s: %d%% (%.0f de %.0f MB)" % (st.replace("pulling ", "camada ")[:24], pct, d["completed"] / 1e6, d["total"] / 1e6))
                    elif st and st not in marks:
                        marks[st] = 100
                        job_log("   " + st)
        except urllib.error.HTTPError as e:
            job_log("✖ O Ollama recusou o download (%s): %s" % (e.code, e.read().decode("utf-8", "replace")[:300]))
            return False
        except Exception as e:
            job_log("✖ Falha ao baixar o modelo: %s" % e)
            return False
        ok = "success" in marks
        if not ok:
            job_log("✖ O download do modelo não terminou.")
        return ok

    def activate_cfg():
        ARGS.ai = "ollama"
        ARGS.model = model
        ARGS.url = ""
        save_cfg()
        job_log("✔ IA gratuita pronta: %s (sem chave de API, roda no seu computador)." % model)
        return True

    return start_job("instalar IA gratuita (Ollama)", [
        ("Verificando/instalando Ollama (sem senha, na pasta do usuário)", install_cli),
        ("Iniciando serviço local do Ollama", ensure_srv),
        ("Baixando modelo gratuito %s (RAM detectada: %.1f GB)" % (model, detect_ram_gb()), pull_model),
        ("Configurando QED Studio para usar %s" % model, activate_cfg)
    ])

def fetch_official_docs_now():
    os.makedirs(DOCS_DIR, exist_ok=True)
    saved = 0
    for slug, title, url in OFFICIAL_DOC_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "QED-Studio/" + APP_VERSION})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read().decode("utf-8", errors="replace")
            if len(raw.strip()) > 100:
                with open(os.path.join(DOCS_DIR, slug + ".md"), "w", encoding="utf-8") as f:
                    f.write("# %s\nFonte: %s\n\n%s" % (title, url, raw[:18000]))
                saved += 1
        except Exception as e:
            log("docs", "falha ao baixar %s: %s" % (slug, e))
    with open(os.path.join(DOCS_DIR, "_updated.txt"), "w", encoding="utf-8") as f:
        f.write(str(int(time.time())))
    return saved > 0

def job_docs():
    if getattr(ARGS, "offline_mode", False):
        def off():
            job_log("Modo Oficina 100% Offline ativo: desative-o em ⚙ → Aparência & Oficina para baixar os manuais.")
            return False
        return start_job("baixar manuais oficiais Lean 4", [("Verificando o modo offline", off)])
    def run_docs():
        ok = fetch_official_docs_now()
        if ok:
            job_log("Manuais oficiais do Lean 4 e GitHub salvos em %s." % DOCS_DIR)
        else:
            job_log("Não foi possível baixar novos manuais agora (verifique a conexão).")
        return ok
    return start_job("baixar manuais oficiais Lean 4", [("Sincronizando manuais e documentação do GitHub", run_docs)])

def windows_shortcuts(desktop=True, startmenu=True):
    """Cria atalhos .lnk para o QED Studio.exe (versão portátil do Windows) via PowerShell/WScript.Shell."""
    if os.name != "nt":
        return {"error": "Disponível só no Windows."}
    exe = os.environ.get("QED_LAUNCHER") or ""
    if not exe or not os.path.isfile(exe):
        return {"error": "Abra o QED Studio pelo arquivo “QED Studio.exe” para criar os atalhos."}
    kinds = (["Programs"] if startmenu else []) + (["Desktop"] if desktop else [])
    made = []
    for kind in kinds:
        # GetFolderPath respeita pastas redirecionadas (ex.: Área de Trabalho dentro do OneDrive)
        ps = ("$d=[Environment]::GetFolderPath($env:QKIND);$l=Join-Path $d 'QED Studio.lnk';"
              "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($l);$s.TargetPath=$env:QEXE;"
              "$s.WorkingDirectory=(Split-Path $env:QEXE);$s.IconLocation=$env:QEXE+',0';"
              "$s.Description='QED Studio - Lean 4 + Mathlib';$s.Save();Write-Output $l")
        env = dict(os.environ, QKIND=kind, QEXE=exe)
        rc, out, err = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps], timeout=30, env=env)
        lnk = (out or "").strip().splitlines()[-1] if (out or "").strip() else ""
        if rc == 0 and lnk and os.path.isfile(lnk):
            made.append(lnk)
        else:
            log("atalho", "falha (%s): %s" % (kind, (err or out)[:200]))
    return {"ok": bool(made), "made": made} if made else {"error": "Não consegui criar os atalhos (veja o log)."}

def debug_info():
    c = ai_conf()
    ml = find_mathlib_project()
    return {"env": {"app": APP_VERSION, "name": APP_NAME, "os": platform.platform(), "python": sys.version.split()[0],
                    "frozen": bool(getattr(sys, "frozen", False)), "lean_path": shutil.which("lean"),
                    "lake_path": shutil.which("lake"), "path": os.environ.get("PATH", ""),
                    "project": ARGS.project, "auto_mathlib": ARGS.auto_mathlib,
                    "mathlib_project": ml, "mathlib_ready": has_mathlib_cache(ml),
                    "auto_mathlib_olean": os.path.isfile(auto_mathlib_olean(ml)) if ml else False,
                    "ram_gb": detect_ram_gb(), "ollama_rec": recommended_ollama_model(),
                    "ollama_up": ollama_reachable(), "docs_ready": docs_ready(),
                    "logfile": LOGFILE,
                    "ai": {"provider": c["name"], "model": c["model"], "url": c["url"], "has_key": bool(c["key"])} if c else None},
            "log": list(LOG), "last": LAST}

def selftest():
    out = {}
    for n, cmd in (("lean --version", ["lean", "--version"]), ("lake --version", ["lake", "--version"])):
        rc, o, e = run(cmd, timeout=30)
        out[n] = {"rc": rc, "out": (o or e).strip()[:300]}
    out["#eval 1 + 1"] = check("#eval 1 + 1", ARGS.project)
    log("teste", json.dumps(out, ensure_ascii=False)[:400])
    return out

def run(cmd, cwd=None, timeout=120, env=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "Tempo esgotado (%ds). Quebre a prova em partes menores." % timeout
    except FileNotFoundError:
        return -2, "", "Comando não encontrado: %s. Instale o Lean via elan (https://lean-lang.org)." % cmd[0]

_LEAN_VER = {"t": 0.0, "path": None, "v": (1, "", "")}

def lean_version(max_age=20.0):
    p = shutil.which("lean")
    if p != _LEAN_VER["path"] or time.time() - _LEAN_VER["t"] > max_age or JOB["running"]:
        _LEAN_VER["v"] = run(["lean", "--version"], timeout=20) if p else (-2, "", "Comando não encontrado: lean. Instale o Lean 4 pelo Check-up (🩺).")
        _LEAN_VER["t"], _LEAN_VER["path"] = time.time(), p
    return _LEAN_VER["v"]

def status(project):
    code, out, err = lean_version()
    ml = find_mathlib_project()
    ml_ready = has_mathlib_cache(ml)
    olean_ok = os.path.isfile(auto_mathlib_olean(ml)) if ml else False
    c = ai_conf()
    ai_label = (c["name"] + " / " + (c["model"] or MODEL_CACHE.get((c["name"], c["url"])) or "auto")) if c else None
    ai_ready = bool(c) and (c["name"] != "ollama" or bool(ARGS.url) or ollama_model_present(c["model"]))
    return {
        "lean": out.strip() if code == 0 else None,
        "error": err.strip() if code != 0 else None,
        "project": project,
        "ai": ai_label,
        "ai_ready": ai_ready,
        "auto_mathlib": bool(getattr(ARGS, "auto_mathlib", True)),
        "mathlib_project": ml,
        "mathlib_ready": ml_ready,
        "auto_mathlib_olean": olean_ok,
        "mathlib_preparing": bool(JOB["running"] and "Mathlib" in JOB["name"]),
        "mathlib_broken": MATHLIB_BROKEN["why"],
        "lake_project": ml_ready or bool(project and (os.path.isfile(os.path.join(project, "lakefile.lean")) or os.path.isfile(os.path.join(project, "lakefile.toml")))),
        "ram_gb": detect_ram_gb(),
        "ollama_installed": bool(ollama_exe()),
        "ollama_up": ollama_reachable(),
        "ollama_rec": recommended_ollama_model(),
        "docs_ready": docs_ready(),
        "show_preflight": bool(getattr(ARGS, "show_preflight", True)),
        "offline_mode": bool(getattr(ARGS, "offline_mode", False)),
        "projector_mode": bool(getattr(ARGS, "projector_mode", False)),
        "share_lan": bool(getattr(ARGS, "share_lan", False)),
        "lan_ip": get_lan_ip(),
        "lan_open": SRV_LAN is not None,
        "windows": os.name == "nt",
        "portable_exe": bool(os.environ.get("QED_LAUNCHER")),
        "window_mode": WINDOW_MODE[0],
        "defender_done": bool(load_cfg().get("defender_done")),
        "job_running": bool(JOB["running"]),
        "fast_check": bool(getattr(ARGS, "fast_check", True)),
        "lsp": lsp_info(),
        "job_name": JOB["name"],
        "essential_ready": bool(code == 0 and ml_ready),
        "app": APP_SLUG,
        "version": APP_VERSION,
        "workspace": ARGS.project,
        "cfg": {"ai": ARGS.ai, "model": ARGS.model, "url": ARGS.url, "auto_mathlib": bool(getattr(ARGS, "auto_mathlib", True))}
    }

def file_disables_mathlib(code):
    return bool(re.search(r"^\s*--\s*(?:sem[-_ ]?mathlib|no[-_ ]?mathlib|stop[-_ ]?mathlib)\b", code, re.I | re.M))

TMP_PREFIX = "qedstudio-"

def cleanup_temp(max_age=0):
    """Remove .lean temporários do QED Studio (max_age>0: só os mais antigos, p/ não afetar outra instância)."""
    d = tempfile.gettempdir()
    try:
        names = os.listdir(d)
    except OSError:
        return 0
    n = 0
    for f in names:
        if f.startswith(TMP_PREFIX) and f.endswith(".lean"):
            p = os.path.join(d, f)
            try:
                if max_age <= 0 or time.time() - os.path.getmtime(p) > max_age:
                    os.remove(p)
                    n += 1
            except OSError:
                pass
    return n

# ===== Verificação rápida: servidor Lean persistente (LSP), como no VS Code =====
# Em vez de abrir um processo `lean` novo a cada verificação (que recarrega toda a Mathlib),
# mantemos `lean --server` vivo: cada arquivo é um documento; as edições são rechecadas de forma
# incremental e o objetivo da prova vem de `$/lean/plainGoal` na posição do cursor.
def _utf16_len(s):
    return len(s.encode("utf-16-le")) // 2

def _max_docs_for_ram():
    """Cada arquivo aberto é um processo do Lean com a Mathlib carregada (~1–2 GB). Com pouca RAM,
    manter 4 abertos faz o sistema usar o disco como memória e TUDO fica lento."""
    try:
        r = detect_ram_gb()
    except Exception:
        r = 8.0
    return 2 if r < 10 else 3 if r < 14 else 4

class LeanLSP:
    MAX_DOCS = _max_docs_for_ram()

    def __init__(self, env, key):
        self.key = key
        self.work = os.path.join(CACHE_ROOT, "lsp-work")
        os.makedirs(self.work, exist_ok=True)  # pasta SEM lakefile: o servidor usa o LEAN_PATH dado
        self.proc = subprocess.Popen([env.get("QED_LEAN") or "lean", "--server", "-Dserver.reportDelayMs=20"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env, cwd=self.work)
        self.wlock = threading.Lock()
        self.state = threading.Lock()
        self.next_id = 0
        self.pending = {}
        self.diags = {}
        self.prog = {}    # uri -> [(linha inicial, linha final)] que o Lean ainda está processando
        self.docs = {}    # uri -> {"version", "text", "used", "lock"}
        self.started = time.time()
        self.last_use = time.time()
        threading.Thread(target=self._reader, daemon=True).start()
        try:
            # editDelay: o app já espera a pausa na digitação; sem atraso extra do servidor (padrão do Lean: 200 ms)
            self.request("initialize", {"processId": os.getpid(), "rootUri": None, "capabilities": {},
                                        "initializationOptions": {"editDelay": 10}}, timeout=30)
            self.notify("initialized", {})
        except Exception:
            self.proc.kill()
            raise

    def alive(self):
        return self.proc.poll() is None

    def _send(self, obj):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        with self.wlock:
            self.proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(b) + b)
            self.proc.stdin.flush()

    def notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method, params, timeout=60.0):
        ev = threading.Event()
        with self.state:
            self.next_id += 1
            rid = self.next_id
            self.pending[rid] = [ev, None]
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        if not ev.wait(timeout):
            with self.state:
                self.pending.pop(rid, None)
            raise TimeoutError(method)
        with self.state:
            msg = self.pending.pop(rid)[1]
        if msg is None:
            raise OSError("servidor Lean encerrado")
        if msg.get("error"):
            raise RuntimeError(str(msg["error"].get("message", msg["error"]))[:300])
        return msg.get("result")

    def _reader(self):
        f = self.proc.stdout
        try:
            while True:
                n = None
                while True:
                    line = f.readline()
                    if not line:
                        raise EOFError
                    line = line.strip()
                    if not line:
                        break
                    k, _, v = line.decode("ascii", "replace").partition(":")
                    if k.lower() == "content-length":
                        n = int(v.strip())
                if n is None:
                    continue
                m = json.loads(f.read(n).decode("utf-8", "replace"))
                if "id" in m and "method" in m:  # pedido do servidor ao cliente: responde vazio
                    try:
                        self._send({"jsonrpc": "2.0", "id": m["id"], "result": None})
                    except Exception:
                        pass
                elif "id" in m:
                    with self.state:
                        slot = self.pending.get(m["id"])
                        if slot:
                            slot[1] = m
                            slot[0].set()
                elif m.get("method") == "$/lean/fileProgress":
                    p = m.get("params") or {}
                    spans = []
                    for it in p.get("processing") or []:
                        rg = it.get("range") or {}
                        spans.append((int((rg.get("start") or {}).get("line", 0)), int((rg.get("end") or {}).get("line", 0))))
                    with self.state:
                        self.prog[(p.get("textDocument") or {}).get("uri")] = spans
                elif m.get("method") == "textDocument/publishDiagnostics":
                    p = m.get("params") or {}
                    with self.state:
                        self.diags[p.get("uri")] = (p.get("version"), p.get("diagnostics") or [])
        except Exception:
            pass
        finally:
            with self.state:
                for slot in self.pending.values():
                    slot[0].set()

    def _evict(self, keep):
        with self.state:
            idle = sorted((d["used"], u) for u, d in self.docs.items() if u != keep and not d["lock"].locked())
            extra = len(self.docs) - self.MAX_DOCS
        for _, u in idle[:max(0, extra)]:
            self.close_doc(u)

    def close_doc(self, uri):
        with self.state:
            d = self.docs.pop(uri, None)
            self.diags.pop(uri, None)
        if d:
            try:
                self.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
            except Exception:
                pass

    def doc(self, uri):
        with self.state:
            d = self.docs.get(uri)
            if d is None:
                d = self.docs[uri] = {"version": 0, "text": None, "used": time.time(), "lock": threading.Lock()}
            return d

    def sync(self, uri, text, timeout=120.0, offset=0):
        """Atualiza o documento e espera os diagnósticos daquela versão. Retorna a lista de diagnósticos."""
        d = self.doc(uri)
        with d["lock"]:
            d["used"] = self.last_use = time.time()
            d["offset"] = offset
            if d["text"] is None:
                d["version"] = 1
                self.notify("textDocument/didOpen", {"textDocument": {"uri": uri, "languageId": "lean4", "version": 1, "text": text}})
            elif d["text"] != text:
                d["version"] += 1
                self.notify("textDocument/didChange", {"textDocument": {"uri": uri, "version": d["version"]}, "contentChanges": [{"text": text}]})
            d["text"] = text
            ver = d["version"]
            try:
                self.request("textDocument/waitForDiagnostics", {"uri": uri, "version": ver}, timeout=timeout)
            except TimeoutError:
                self.close_doc(uri)  # cancela a elaboração presa; reabre na próxima
                raise
            t0 = time.time()
            while True:
                with self.state:
                    got = self.diags.get(uri)
                if got and (got[0] is None or got[0] >= ver):
                    break
                if time.time() - t0 > 0.5:
                    break
                time.sleep(0.01)
        self._evict(uri)
        return list(got[1]) if got else []

    def plain_goal(self, uri, line, character):
        return self.request("$/lean/plainGoal", {"textDocument": {"uri": uri}, "position": {"line": line, "character": character}}, timeout=20)

    def shutdown(self):
        try:
            self.request("shutdown", None, timeout=2)
            self.notify("exit", None)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
                self.proc.wait(timeout=2)
            except Exception:
                pass
        for pipe in (self.proc.stdin, self.proc.stdout):
            try:
                pipe.close()
            except Exception:
                pass

LSP_SERVERS = {}
LSP_LOCK = threading.Lock()
_SCRATCH = [threading.Lock() for _ in range(3)]

def lsp_reset(sync=False):
    with LSP_LOCK:
        servers = list(LSP_SERVERS.values())
        LSP_SERVERS.clear()
    for s in servers:
        if sync:
            s.shutdown()
        else:
            threading.Thread(target=s.shutdown, daemon=True).start()

def lsp_info():
    with LSP_LOCK:
        return [{"docs": len(s.docs), "alive": s.alive(), "uptime": int(time.time() - s.started)} for s in LSP_SERVERS.values()]

def lsp_server(env):
    key = (env or os.environ).get("LEAN_PATH", "") + "|" + (shutil.which("lean") or "")
    with LSP_LOCK:
        s = LSP_SERVERS.get(key)
        if s and s.alive():
            return s
        if s:
            LSP_SERVERS.pop(key, None)
    s = LeanLSP(dict(env or os.environ), key)
    with LSP_LOCK:
        old = LSP_SERVERS.get(key)
        if old and old.alive():
            threading.Thread(target=s.shutdown, daemon=True).start()
            return old
        LSP_SERVERS[key] = s
    log("lean", "servidor Lean persistente iniciado (verificação rápida)")
    return s

def _lsp_janitor():
    while True:
        time.sleep(60)
        try:
            with LSP_LOCK:
                items = list(LSP_SERVERS.items())
            for key, s in items:
                if not s.alive() or time.time() - s.last_use > 1800:  # 30 min sem uso: libera memória
                    with LSP_LOCK:
                        if LSP_SERVERS.get(key) is s:
                            LSP_SERVERS.pop(key)
                    s.shutdown()
                    continue
                with s.state:
                    idle = [u for u, d in s.docs.items() if time.time() - d["used"] > 600 and not d["lock"].locked()]
                for u in idle:
                    s.close_doc(u)
        except Exception:
            pass

threading.Thread(target=_lsp_janitor, daemon=True).start()

def _doc_uri(doc_key):
    safe_key = re.sub(r"[^A-Za-z0-9_.-]+", "_", doc_key)[:120] or "doc"
    if not safe_key.endswith(".lean"):
        safe_key += ".lean"
    import pathlib
    return pathlib.Path(os.path.join(CACHE_ROOT, "lsp-work", safe_key)).resolve().as_uri()

_SEV = {1: "error", 2: "warning", 3: "information", 4: "information"}

def _lsp_messages(diags, offset):
    msgs = []
    for dg in diags:
        rg = dg.get("range") or {}
        st, en = rg.get("start") or {}, rg.get("end") or {}
        sev = _SEV.get(dg.get("severity"), "information")
        ln = int(st.get("line", 0)) + 1 - offset
        eln = int(en.get("line", st.get("line", 0))) + 1 - offset
        if ln < 1:
            if sev != "error":
                continue
            ln = eln = 1
        msgs.append({"line": ln, "col": int(st.get("character", 0)), "sev": sev, "text": str(dg.get("message", "")),
                     "eline": max(1, eln), "ecol": en.get("character")})
    msgs.sort(key=lambda m: (m["line"], m["col"]))
    return msgs

MATHLIB_BROKEN = {"why": ""}
_ML_BROKEN_RE = re.compile(r"incompatible header|unknown module prefix 'AutoMathlib'|failed to read file '[^']*\.olean'|object file .* does not exist|could not find native implementation", re.I)

def _mathlib_broke(r, prep):
    """A Mathlib automática quebrou (versão do Lean diferente, arquivos faltando…)? Só conta erro no cabeçalho."""
    if not prep or not prep.get("mathlib") or prep.get("offset", 0) < 1 or not isinstance(r, dict):
        return ""
    for m in r.get("messages") or []:
        if m.get("sev") == "error" and m.get("line", 9) <= 1 and _ML_BROKEN_RE.search(m.get("text", "")):
            return m["text"].split("\n")[0][:240]
    return ""

def _prepare(code, project):
    """Decide Mathlib/ambiente e monta o texto efetivo (com 'import AutoMathlib' quando for o caso)."""
    project = project or ""
    disabled_in_file = file_disables_mathlib(code)
    has_explicit_mathlib_import = bool(re.search(r"^\s*import\s+Mathlib\b", code, re.M))
    auto_ok = bool(getattr(ARGS, "auto_mathlib", True)) and not MATHLIB_BROKEN["why"]  # Mathlib quebrada: arquivos simples seguem sem ela
    want_ml = (auto_ok or has_explicit_mathlib_import) and not disabled_in_file
    ml_proj = find_mathlib_project() if want_ml else ""
    ml_ready = has_mathlib_cache(ml_proj)
    active_proj = project or (ml_proj if ml_ready else "")
    offset, run_code = 0, code
    if want_ml and ml_ready and not re.search(r"^\s*import\b", code, re.M):
        if os.path.isfile(auto_mathlib_olean(ml_proj)):
            run_code, offset = "import AutoMathlib\n" + code, 1
        else:
            mods = available_mathlib_imports(ml_proj)
            if mods:
                run_code, offset = "\n".join("import " + m for m in mods) + "\n" + code, len(mods)
    return {"run_code": run_code, "offset": offset, "active_proj": active_proj, "mathlib": bool(want_ml and ml_ready)}

def check_fast(code, project, doc_key=None, prep=None):
    """Verificação pelo servidor persistente. Lança exceção se não der (o chamador usa o modo clássico)."""
    if not getattr(ARGS, "fast_check", True) or not shutil.which("lean"):
        raise RuntimeError("verificação rápida desligada")
    prep = prep or _prepare(code, project)
    ap = prep["active_proj"]
    env = get_lake_env(ap) if ap else None
    if ap and env is None:
        raise RuntimeError("sem ambiente do lake")
    srv = lsp_server(env)
    t0 = time.time()
    if doc_key:
        uri = _doc_uri("f_" + doc_key)
        diags = srv.sync(uri, prep["run_code"], offset=prep["offset"])
    else:
        for i, lk in enumerate(_SCRATCH * 40):
            if lk.acquire(timeout=0.05 if i < len(_SCRATCH) * 39 else 60):
                break
        else:
            raise RuntimeError("ocupado")
        try:
            uri = _doc_uri("scratch_%d" % _SCRATCH.index(lk))
            diags = srv.sync(uri, prep["run_code"], offset=prep["offset"])
        finally:
            lk.release()
    dt = time.time() - t0
    msgs = _lsp_messages(diags, prep["offset"])
    LAST.update({"cmd": "lean --server (" + uri.rsplit("/", 1)[-1] + ")", "cwd": ap, "rc": 0, "secs": round(dt, 3),
                 "mathlib_offset": prep["offset"], "stdout": json.dumps(diags, ensure_ascii=False)[:6000], "stderr": "", "code_chars": len(code)})
    log("lean", "servidor %.2fs off=%d docs=%d" % (dt, prep["offset"], len(srv.docs)))
    return {"messages": msgs, "ok": not any(m["sev"] == "error" for m in msgs), "secs": round(dt, 2),
            "mathlib": prep["mathlib"], "engine": "servidor", "_srv": srv, "_uri": uri}

_WARM = {"t": 0.0, "busy": False}

def prewarm():
    """Aquece o Lean em segundo plano: inicia o servidor persistente e carrega os imports (Mathlib) no cache do sistema,
    para que a primeira verificação do usuário não pague o custo de abrir os .olean. Só roda o Lean local (sem rede)."""
    if _WARM["busy"] or time.time() - _WARM["t"] < 600 or JOB.get("running"):
        return False  # durante instalações o Lean não pode prender arquivos da Mathlib (Windows)
    if not getattr(ARGS, "fast_check", True) or not shutil.which("lean"):
        return False
    _WARM["busy"] = True
    def work():
        t0 = time.time()
        try:
            r = check_fast("example : True := trivial\n", getattr(ARGS, "project", "") or "", doc_key="__aquecimento__")
            srv, uri = r.pop("_srv"), r.pop("_uri")
            srv.close_doc(uri)  # libera o worker (usa bastante memória); o cache de arquivos continua quente
            log("lean", "aquecimento concluído em %.1fs" % (time.time() - t0))
        except Exception as e:
            log("lean", "aquecimento ignorado: %s" % e)
        finally:
            _WARM["t"] = time.time()
            _WARM["busy"] = False
    threading.Thread(target=work, daemon=True).start()
    return True

def partial_state(doc_key):
    """Resultado parcial de uma verificação em andamento: mensagens já publicadas e trechos que o Lean ainda processa."""
    uri = _doc_uri("f_" + doc_key)
    with LSP_LOCK:
        servers = list(LSP_SERVERS.values())
    for srv in servers:
        with srv.state:
            d = srv.docs.get(uri)
            if d is None:
                continue
            got = srv.diags.get(uri)
            prog = list(srv.prog.get(uri) or [])
            ver, off = d["version"], d.get("offset", 0)
        msgs = _lsp_messages(got[1], off) if got and got[0] in (None, ver) else None
        return {"messages": msgs, "busy": [[a + 1 - off, b + 1 - off] for a, b in prog], "version": ver}
    return {"messages": None, "busy": []}

def goal_fast(code, project, doc_key, line):
    """Estado da prova antes e depois da linha `line` (1-based), via $/lean/plainGoal."""
    prep = _prepare(code, project)
    r = check_fast(code, project, doc_key=doc_key, prep=prep)
    srv, uri = r.pop("_srv"), r.pop("_uri")
    lines = prep["run_code"].split("\n")
    li = line - 1 + prep["offset"]
    if li < 0 or li >= len(lines):
        return {"ok": True, "before": None, "after": None, "messages": r["messages"], "secs": r["secs"]}
    L = lines[li]
    first = len(L) - len(L.lstrip())
    def goals(ch):
        res = srv.plain_goal(uri, li, ch)
        return None if res is None else list(res.get("goals") or [])
    # Um caractere após o fim da linha = estado "depois desta linha" no nível de quem lê a prova
    # (num bullet "· exact hp" mostra o que ainda resta, como o antigo trace_state na linha seguinte).
    end = _utf16_len(L.rstrip())
    after = goals(end + 1)
    if after is None:
        after = goals(end)
    before = goals(_utf16_len(L[:first])) if L.strip() else None
    return {"ok": True, "before": before, "after": after, "messages": r["messages"], "secs": r["secs"], "engine": "servidor"}

def check(code, project, doc_key=None):
    r = _check_once(code, project, doc_key)
    if not MATHLIB_BROKEN["why"]:
        why = _mathlib_broke(r, r.get("_prep") if isinstance(r, dict) else None)
        if why:
            MATHLIB_BROKEN["why"] = why
            log("mathlib", "Mathlib automática desligada nesta sessão: " + why)
            lsp_reset()
            r = _check_once(code, project, doc_key)
    if isinstance(r, dict):
        r.pop("_prep", None)
    return r

def _check_once(code, project, doc_key=None):
    prep = _prepare(code, project)
    try:
        r = check_fast(code, project, doc_key=doc_key, prep=prep)
        r.pop("_srv", None)
        r.pop("_uri", None)
        r["_prep"] = prep
        return r
    except Exception as e:
        if getattr(ARGS, "fast_check", True) and shutil.which("lean"):
            log("lean", "verificação rápida indisponível (%s); usando o modo clássico" % e)
    r = check_cli(code, project)
    if isinstance(r, dict):
        r["_prep"] = prep
    return r

def check_cli(code, project):
    project = project or ""
    if project and not os.path.isdir(project):
        return {"error": "Pasta do projeto não existe: " + project}

    disabled_in_file = file_disables_mathlib(code)
    has_explicit_mathlib_import = bool(re.search(r"^\s*import\s+Mathlib\b", code, re.M))
    auto_ok = bool(getattr(ARGS, "auto_mathlib", True)) and not MATHLIB_BROKEN["why"]  # Mathlib quebrada: arquivos simples seguem sem ela
    want_ml = (auto_ok or has_explicit_mathlib_import) and not disabled_in_file

    ml_proj = find_mathlib_project() if want_ml else ""
    ml_ready = has_mathlib_cache(ml_proj)
    active_proj = project or (ml_proj if ml_ready else "")

    offset = 0
    run_code = code
    if want_ml and ml_ready and not re.search(r"^\s*import\b", code, re.M):
        if os.path.isfile(auto_mathlib_olean(ml_proj)):
            run_code = "import AutoMathlib\n" + code
            offset = 1
        else:
            mods = available_mathlib_imports(ml_proj)
            if mods:
                run_code = "\n".join("import " + m for m in mods) + "\n" + code
                offset = len(mods)

    fd, path = tempfile.mkstemp(prefix=TMP_PREFIX, suffix=".lean"); os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(run_code)

        env = get_lake_env(active_proj) if active_proj else None
        if env is not None:
            cmd = [env.get("QED_LEAN") or "lean", "--json", path]
            cwd = active_proj
        elif active_proj:
            cmd = ["lake", "env", "lean", "--json", path]
            cwd = active_proj
        else:
            cmd = ["lean", "--json", path]
            cwd = None

        t0 = time.time()
        rc, out, err = run(cmd, cwd=cwd, env=env)
        dt = time.time() - t0
        extra = (" | " + err.strip()[:200]) if err.strip() else ""
        LAST.update({"cmd": " ".join(cmd), "cwd": cwd or "", "rc": rc, "secs": round(dt, 2),
                     "mathlib_offset": offset, "stdout": out[:6000], "stderr": err[:3000], "code_chars": len(code)})
        log("lean", "rc=%s %.1fs off=%d %s%s" % (rc, dt, offset, " ".join(cmd[:3]), extra))
        msgs = []
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    m = json.loads(line)
                    fn = m.get("fileName")
                    if fn and os.path.basename(str(fn)) != os.path.basename(path):
                        continue  # mensagem de outro arquivo (ex.: um módulo importado): não é deste
                    ln = m["pos"]["line"] - offset
                    eln = (m.get("endPos") or {}).get("line")
                    if eln is not None:
                        eln = eln - offset
                    if ln < 1:
                        if m.get("severity") == "error":
                            ln = 1
                            eln = 1 if eln is not None else None
                        else:
                            continue
                    msgs.append({"line": ln, "col": m["pos"]["column"],
                                 "sev": m.get("severity", "info"), "text": m.get("data", ""),
                                 "eline": eln, "ecol": (m.get("endPos") or {}).get("column")})
                except Exception:
                    pass
            elif line:
                msgs.append({"line": 1, "col": 0, "sev": "info", "text": line})
        if rc in (-1, -2):
            return {"error": err}
        if err.strip() and not msgs:
            msgs.append({"line": 1, "col": 0, "sev": "error", "text": err.strip()})
        return {"messages": msgs, "ok": not any(m["sev"] == "error" for m in msgs), "secs": round(dt, 2), "mathlib": bool(want_ml and ml_ready), "engine": "processo"}
    finally:
        try: os.remove(path)
        except OSError: pass

# ===== Grounding nos manuais oficiais do Lean 4, instalação local e Loogle =====
_LEAN_INDEX = {}

def lean_file_index(base_dir, max_files=25000, budget=4.0):
    """Lista (nome, caminho) dos .lean de uma pasta, montada uma vez e guardada em memória por 10 min."""
    hit = _LEAN_INDEX.get(base_dir)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    out, t0 = [], time.time()
    for dp, dn, fn in os.walk(base_dir):
        dn[:] = [x for x in dn if not x.startswith(".")]
        out.extend((f.lower(), os.path.join(dp, f)) for f in fn if f.endswith(".lean"))
        if len(out) >= max_files or time.time() - t0 > budget:
            break
    _LEAN_INDEX[base_dir] = (time.time(), out)
    return out

def _lean_src_roots():
    roots = []
    ml = find_mathlib_project()
    if ml:
        pkg = os.path.join(ml, ".lake", "packages", "mathlib", "Mathlib")
        if os.path.isdir(pkg):
            roots.append(("Mathlib local", pkg))
    lean = shutil.which("lean")
    cands = []
    if lean:
        cands.append(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(lean))), "src", "lean"))
    elan_tc = os.path.join(os.path.expanduser("~"), ".elan", "toolchains")
    if os.path.isdir(elan_tc):
        cands += [os.path.join(elan_tc, tc, "src", "lean") for tc in sorted(os.listdir(elan_tc))]
    for c in cands:
        if os.path.isdir(os.path.join(c, "Init")):
            roots.append(("Lean stdlib local", c))
            break
    return roots

_PT_STOP = {"como", "para", "usar", "uma", "que", "com", "por", "isso", "este", "esta", "prova", "provar", "erro", "lean",
            "mathlib", "explique", "corrija", "the", "and", "use", "por", "qual", "onde", "quando", "theorem", "lemma", "def", "example"}

def _heuristic_snippets(tokens, budget=2.5):
    """Procura declarações na Mathlib/Lean locais pelo NOME (ex.: Nat.add_comm → arquivos Nat*, decl add_comm)."""
    names = []
    for t in tokens:
        t = t.strip(".")
        if len(t) >= 3 and t.lower() not in _PT_STOP and ("." in t or "_" in t or t[:1].isupper()) and t not in names:
            names.append(t)
    names = names[:6]
    if not names:
        return []
    comps, lasts = set(), set()
    for n in names:
        parts = [p for p in n.split(".") if p]
        comps.update(p.lower() for p in (parts[:-1] or parts))
        lasts.add(parts[-1])
        if len(parts) == 1 and "_" in parts[0]:  # abs_sub_le → procura também em Abs*.lean, Sub*.lean
            comps.update(p.lower() for p in parts[0].split("_") if len(p) >= 3)
    decl_re = re.compile(r"(?s)/--((?:(?!-/).)*)-/\s*(?:@\[[^\]]*\]\s*)?(?:protected\s+|noncomputable\s+)*(theorem|lemma|def|abbrev|structure|class|inductive|instance)\s+([A-Za-z0-9_'.]+)")
    sig_re = {n: re.compile(r"(?m)^\s*(?:@\[[^\]\n]*\]\s*)?(?:protected\s+|private\s+|nonrec\s+|noncomputable\s+)*(theorem|lemma|def|abbrev)\s+((?:[A-Za-z0-9_']+\.)*" + re.escape(n) + r")(?![A-Za-z0-9_'])([^\n]{0,160})") for n in lasts}
    seen = set()
    best, other, t0 = [], [], time.time()
    for src_label, base_dir in _lean_src_roots():
        for low_f, fp in lean_file_index(base_dir):
            if time.time() - t0 > budget or len(best) >= 4:
                break
            stem = low_f[:-5]
            lowp = fp.lower().replace(os.sep, "/")
            if stem not in comps and not any(("/" + c + "/") in lowp for c in comps):
                continue
            try:
                with open(fp, encoding="utf-8", errors="replace") as fh:
                    txt = fh.read(60000)
            except OSError:
                continue
            for n, rx in sig_re.items():
                if n not in txt:
                    continue
                for m in rx.finditer(txt):
                    key = (fp, m.group(2))
                    if key not in seen:
                        seen.add(key)
                        best.append("[%s · %s] %s %s%s" % (src_label, os.path.relpath(fp, base_dir), m.group(1), m.group(2), " ".join(m.group(3).split())))
            for m in decl_re.finditer(txt):
                nm = m.group(3)
                if (fp, nm) in seen:
                    continue
                doc = " ".join(m.group(1).strip().split())[:240]
                item = "[%s · %s] %s %s: %s" % (src_label, os.path.relpath(fp, base_dir), m.group(2), nm, doc)
                if nm.split(".")[-1] in lasts or nm in names:
                    best.append(item)
                elif len(other) < 2 and stem in comps:
                    other.append(item)
    return (best + other)[:4]

# ----- Índice de declarações (nome → arquivo:linha) da Mathlib e da biblioteca do Lean locais -----
_DECL = {"key": None, "files": [], "names": {}, "ready": False, "building": False, "lock": threading.Lock()}
_TA_WORDS = {"mul": "add", "div": "sub", "inv": "neg", "one": "zero", "mabs": "abs", "prod": "sum", "pow": "nsmul",
             "npow": "nsmul", "zpow": "zsmul", "monoid": "addMonoid", "group": "addGroup", "units": "addUnits",
             "smul": "vadd", "mulLeft": "addLeft", "mulRight": "addRight", "oneLePart": "posPart", "leOnePart": "negPart"}
_DECL_RX = re.compile(r"(?m)^((?:[ \t]*@\[[^\]\n]*\][ \t]*\n?)*)[ \t]*(?:(?:protected|private|nonrec|noncomputable|partial|unsafe)[ \t]+)*"
                      r"(theorem|lemma|def|abbrev|structure|class|inductive|instance)[ \t]+([A-Za-z_][A-Za-z0-9_'.]*)")

def _to_additive_name(n):
    out = "_".join(_TA_WORDS.get(p, p) for p in n.split("_"))
    return out if out != n else None

def _decl_index_key(roots):
    parts = []
    for _, base in roots:
        try:
            parts.append("%s:%d" % (base, int(max(os.path.getmtime(os.path.join(base, d)) for d in os.listdir(base)))))
        except (OSError, ValueError):
            parts.append(base)
    return hashlib.sha256(("v2|" + "|".join(parts)).encode()).hexdigest()[:20]

def _build_decl_index(roots, key):
    cache_f = os.path.join(CACHE_ROOT, "decl-index-%s.json" % key)
    try:
        if os.path.isfile(cache_f):
            with open(cache_f, encoding="utf-8") as f:
                d = json.load(f)
            with _DECL["lock"]:
                _DECL.update(key=key, files=d["files"], names=d["names"], ready=True)
            return
    except Exception:
        pass
    files, names, t0 = [], {}, time.time()
    for label, base in roots:
        for low_f, fp in lean_file_index(base, max_files=40000, budget=20.0):
            try:
                with open(fp, encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
            except OSError:
                continue
            fi = len(files)
            files.append([label, fp, os.path.relpath(fp, base)])
            for m in _DECL_RX.finditer(txt):
                full = m.group(3)
                short = full.split(".")[-1]
                line = txt.count("\n", 0, m.start(2)) + 1
                prot = 1 if re.search(r"\b(protected|private)\b", txt[m.start():m.start(2)]) else 0
                names.setdefault(short, []).append([fi, line, full, prot])
                attrs = m.group(1) or ""
                if "to_additive" in attrs:
                    ex = re.search(r"to_additive\s+(?:\([^)]*\)\s*)?([A-Za-z_][A-Za-z0-9_'.]*)", attrs)
                    add = ex.group(1) if ex and ex.group(1) not in ("existing", "self") else _to_additive_name(short)
                    if add:
                        names.setdefault(add.split(".")[-1], []).append([fi, line, add, prot])
    try:
        os.makedirs(CACHE_ROOT, exist_ok=True)
        for old in os.listdir(CACHE_ROOT):
            if old.startswith("decl-index-"):
                os.remove(os.path.join(CACHE_ROOT, old))
        with open(cache_f, "w", encoding="utf-8") as f:
            json.dump({"files": files, "names": names}, f)
    except OSError:
        pass
    with _DECL["lock"]:
        _DECL.update(key=key, files=files, names=names, ready=True)
    log("ia", "índice de declarações: %d nomes em %d arquivos (%.1fs)" % (len(names), len(files), time.time() - t0))

def decl_index(wait=2.5):
    """Índice pronto (ou None). Monta em segundo plano na 1ª vez e guarda em ~/.cache/qed-studio."""
    roots = _lean_src_roots()
    if not roots:
        return None
    key = _decl_index_key(roots)
    with _DECL["lock"]:
        if _DECL["ready"] and _DECL["key"] == key:
            return _DECL
        start = not _DECL["building"]
        if start:
            _DECL.update(building=True, ready=False)
    if start:
        def work():
            try:
                _build_decl_index(roots, key)
            except Exception as e:
                log("ia", "falha no índice de declarações: %s" % e)
            finally:
                with _DECL["lock"]:
                    _DECL["building"] = False
        threading.Thread(target=work, daemon=True).start()
    t0 = time.time()
    while time.time() - t0 < wait:
        with _DECL["lock"]:
            if _DECL["ready"] and _DECL["key"] == key:
                return _DECL
        time.sleep(0.1)
    return None

def _decl_snippet(idx, fi, line, full, *_):
    label, fp, rel = idx["files"][fi]
    try:
        with open(fp, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return None
    i = max(0, line - 1)
    sig = []
    for L in lines[i:i + 6]:
        sig.append(L.strip())
        if ":=" in L or L.rstrip().endswith(" where") or L.strip().startswith("|"):
            break
    sig_txt = " ".join(sig).split(":=")[0].strip()[:220]
    doc = ""
    j = i - 1
    while j >= 0 and lines[j].strip().startswith("@["):
        j -= 1
    if j >= 0 and lines[j].rstrip().endswith("-/"):
        k = j
        while k >= 0 and "/--" not in lines[k] and j - k < 15:
            k -= 1
        if k >= 0 and "/--" in lines[k]:
            doc = " ".join(" ".join(lines[k:j + 1]).replace("/--", "").replace("-/", "").split())[:200]
    shown = sig_txt if full.split(".")[-1] in sig_txt else "%s (gerado por @[to_additive] de: %s)" % (full, sig_txt)
    return "[%s · %s:%d] %s%s" % (label, rel, line, shown, (" — " + doc) if doc else "")

def _local_lean_snippets(tokens, budget=2.5):
    """Referências locais para a IA: busca exata no índice de declarações; heurística se o índice ainda não estiver pronto."""
    names = []
    for t in tokens:
        t = t.strip(".")
        if len(t) >= 3 and t.lower() not in _PT_STOP and ("." in t or "_" in t or t[:1].isupper()) and t not in names:
            names.append(t)
    names = names[:6]
    if not names:
        return []
    idx = decl_index(wait=budget)
    if idx is None:
        return _heuristic_snippets(tokens, budget=budget)
    out = []
    for n in names:
        parts = [p for p in n.split(".") if p]
        cands = idx["names"].get(parts[-1], [])
        ns = [p.lower() for p in parts[:-1]]
        def score(c):
            full = c[2].lower()
            rel = idx["files"][c[0]][2].lower().replace(os.sep, "/")
            s = 0
            if full == n.lower():
                s -= 10
            if ns and all(x in full or ("/" + x + "/") in "/" + rel or rel.endswith("/" + x + ".lean") for x in ns):
                s -= 5
            if idx["files"][c[0]][0].startswith("Lean"):
                s -= 1
            if rel.startswith(("lean/", "init/grind/", "std/tactic/", "lake/")) or "/meta/" in rel:
                s += 3  # internos do compilador/automação: pouco úteis para o aluno
            if not ns and len(c) > 3 and c[3]:
                s += 4  # nome solto: protected/private só vale com o prefixo do namespace
            return (s, len(rel))
        for c in sorted(cands, key=score)[:2 if ns else 1]:
            sn = _decl_snippet(idx, *c)
            if sn and sn not in out:
                out.append(sn)
        if len(out) >= 5:
            break
    return out[:5]

def _cached_docs_snippets(query_text):
    if not os.path.isdir(DOCS_DIR):
        return []
    q_words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_']{2,}", query_text.lower()))
    if not q_words:
        return []
    scored = []
    for fn in sorted(os.listdir(DOCS_DIR)):
        if not fn.endswith(".md") or fn.startswith("_"):
            continue
        p = os.path.join(DOCS_DIR, fn)
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                raw = fh.read()
        except OSError:
            continue
        chunks = re.split(r"\n(?=#+\s)", raw)
        for ch in chunks:
            low = ch.lower()
            hits = sum(1 for w in q_words if w in low)
            if hits > 0:
                scored.append((hits, fn[:-3], " ".join(ch.strip().split())[:420]))
    scored.sort(key=lambda x: -x[0])
    return ["[Manual/GitHub · %s] %s" % (src, txt) for _, src, txt in scored[:4]]

def _loogle_snippets(query_text):
    if getattr(ARGS, "offline_mode", False):
        return []
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_']{2,}", query_text)
    stop = {"para", "como", "isso", "este", "esta", "com", "que", "uma", "por", "em", "de", "da", "do", "provar", "prova", "erro", "lean", "mathlib", "explique", "corrija"}
    q_terms = [w for w in words if w.lower() not in stop][:3]
    if not q_terms:
        return []
    try:
        q = urllib.parse.quote(" ".join(q_terms))
        req = urllib.request.Request("https://loogle.lean-lang.org/json?q=" + q, headers={"User-Agent": "QED-Studio/" + APP_VERSION})
        with urllib.request.urlopen(req, timeout=3.0) as r:
            data = json.load(r)
        hits = data.get("hits") or []
        out = []
        for h in hits[:3]:
            nm = h.get("name", "")
            tp = h.get("type", "")
            doc = " ".join((h.get("doc") or "").split())[:180]
            if nm:
                out.append("[Loogle/Mathlib4] %s : %s%s" % (nm, tp, (" — " + doc) if doc else ""))
        return out
    except Exception:
        return []

def build_grounded_prompt(prompt):
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_'.]*", prompt)
    local_snips = _local_lean_snippets(tokens)
    doc_snips = _cached_docs_snippets(prompt)
    loogle_snips = _loogle_snippets(prompt)
    sources = []
    if local_snips:
        sources.append("Instalação local Lean/Mathlib")
    if doc_snips:
        sources.append("Manuais Lean 4 & GitHub")
    if loogle_snips:
        sources.append("Loogle (Mathlib4)")

    all_snips = (local_snips + doc_snips + loogle_snips)[:8]
    grounding_rule = (
        "DIRETRIZES DE PRECISÃO (LEAN 4 + MATHLIB):\n"
        "- Use exclusivamente sintaxe moderna do Lean 4 e nomes de lemas/táticas verificados nos trechos oficiais abaixo ou na instalação local.\n"
        "- Nunca invente nomes de lemas; se não tiver certeza absoluta, diga isso e sugira `exact?`, `apply?`, `simp?` ou busca no Loogle.\n"
        "- Quando usar recursos da Mathlib4, indique explicitamente.\n"
    )
    if all_snips:
        ref_block = "DOCUMENTAÇÃO OFICIAL E REFERÊNCIAS LOCAIS CONSULTADAS:\n" + "\n".join("- " + s for s in all_snips) + "\n\n"
    else:
        ref_block = "DOCUMENTAÇÃO OFICIAL: sem trechos adicionais em cache para este termo; baseie-se rigorosamente na sintaxe padrão do Lean 4 e Mathlib4.\n\n"
    return grounding_rule + ref_block + prompt, sources

PRESETS = {
    "anthropic": ("anthropic", "https://api.anthropic.com/v1/messages", "claude-sonnet-4-6", "ANTHROPIC_API_KEY"),
    "openai": ("openai", "https://api.openai.com/v1/chat/completions", "gpt-5", "OPENAI_API_KEY"),
    "gemini": ("openai", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "gemini-2.5-flash", "GEMINI_API_KEY"),
    "openrouter": ("openai", "https://openrouter.ai/api/v1/chat/completions", "openrouter/auto", "OPENROUTER_API_KEY"),
    "ollama": ("openai", "http://localhost:11434/v1/chat/completions", recommended_ollama_model(), None),
}
MODEL_CACHE = {}

def ai_conf():
    name = ARGS.ai
    if not name:
        name = next((n for n, c in PRESETS.items() if c[3] and os.environ.get(c[3])), None)
        if not name and (ollama_reachable() or ollama_exe()):
            name = "ollama"
    if not name and not ARGS.url:
        return None
    proto, url, model, envkey = PRESETS.get(name or "openai", PRESETS["openai"])
    eff_model = ARGS.model or (recommended_ollama_model() if name == "ollama" else model)
    return {"name": name or "personalizado", "proto": "openai" if ARGS.url else proto,
            "url": ARGS.url or url, "model": eff_model,
            "key": ARGS.key or (os.environ.get(envkey) if envkey else "")}

def http_json(url, headers=None, body=None, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers=dict({"content-type": "application/json"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)

def list_models(c):
    n, k = c["name"], c["key"]
    if n == "gemini":
        d = http_json("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", {"x-goog-api-key": k})
        return [m["name"].split("/")[-1] for m in d.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
    if n == "openai":
        return [m["id"] for m in http_json("https://api.openai.com/v1/models", {"authorization": "Bearer " + k})["data"]]
    if n == "anthropic":
        return [m["id"] for m in http_json("https://api.anthropic.com/v1/models", {"x-api-key": k, "anthropic-version": "2023-06-01"})["data"]]
    if n == "openrouter":
        return [m["id"] for m in http_json("https://openrouter.ai/api/v1/models")["data"]]
    if n == "ollama":
        return [m["name"] for m in http_json("http://127.0.0.1:11434/api/tags")["models"]]
    return []

def best_model(n, ids):
    def ver(x):
        m = re.search(r"(\d+(?:\.\d+)?)", x)
        return float(m.group(1)) if m else 0.0
    if n == "gemini":
        bad = ("image", "tts", "live", "audio", "embed", "robot", "computer", "aqa", "nano", "learnlm", "gemma")
        c = [i for i in ids if i.startswith("gemini-") and not any(w in i for w in bad)]
        return max(c, key=lambda i: (ver(i), "flash" in i and "lite" not in i, not any(w in i for w in ("preview", "exp")), -len(i)), default=None)
    if n == "openai":
        c = [i for i in ids if re.fullmatch(r"gpt-\d+(?:\.\d+)?(?:-mini)?", i)]
        return max(c, key=lambda i: (ver(i), not i.endswith("-mini")), default=None)
    if n == "anthropic":
        return next((i for i in ids if "sonnet" in i), ids[0] if ids else None)
    return recommended_ollama_model() if n == "ollama" and recommended_ollama_model() in ids else (ids[0] if (n == "ollama" and ids) else None)

def pick_model(c, force=False, ignore_fixed=False):
    if c["model"] and not ignore_fixed:
        return c["model"]
    k = (c["name"], c["url"])
    if force or k not in MODEL_CACHE:
        try:
            MODEL_CACHE[k] = best_model(c["name"], list_models(c))
        except Exception as e:
            log("modelos", "falha ao listar: %s" % e)
            MODEL_CACHE[k] = None
        MODEL_CACHE[k] = MODEL_CACHE[k] or PRESETS.get(c["name"], PRESETS["openai"])[2]
    return MODEL_CACHE[k]

HINTS = {401: "Chave inválida. Abra ⚙ e confira a chave.", 403: "Chave sem permissão para este modelo/serviço.",
         429: "Limite de uso atingido. Aguarde um pouco ou troque o provedor/modelo em ⚙."}

def extract_ai_text(proto, d):
    """Extrai o texto da resposta da IA validando a estrutura (provedores compatíveis variam)."""
    if not isinstance(d, dict):
        raise ValueError("resposta não é um objeto JSON")
    err = d.get("error")
    if err:
        raise ValueError(err.get("message") if isinstance(err, dict) else str(err))
    t = None
    if proto == "anthropic":
        parts = d.get("content")
        if isinstance(parts, list):
            t = "".join(str(b.get("text") or "") for b in parts if isinstance(b, dict))
    else:
        ch = d.get("choices")
        first = ch[0] if isinstance(ch, list) and ch and isinstance(ch[0], dict) else {}
        msg = first.get("message") if isinstance(first.get("message"), dict) else {}
        t = msg.get("content")
        if isinstance(t, list):
            t = "".join(str(p.get("text") or "") for p in t if isinstance(p, dict))
        if not t and isinstance(first.get("text"), str):
            t = first["text"]
        if not t and isinstance(d.get("message"), dict):  # formato nativo do Ollama (/api/chat)
            t = d["message"].get("content")
    if not isinstance(t, str) or not t.strip():
        raise ValueError("a IA respondeu sem texto")
    return t

def _ask_ai(prompt):
    c = ai_conf()
    if not c:
        return {"error": "IA não configurada. Abra ⚙ e ative a IA gratuita local (Ollama) ou cole o cURL/chave de uma IA."}
    if not c["key"] and c["name"] != "ollama" and not ARGS.url:
        return {"error": "Falta a chave de API. Abra ⚙ e cole a chave (ou o cURL com a chave)."}
    if c["name"] == "ollama" and not ARGS.url and not ollama_reachable(max_age=0):
        if not start_ollama_server(wait=12):
            return {"error": "O Ollama não está rodando e não consegui iniciá-lo. Abra 🩺 Check-up → ⬇ Instalar IA Gratuita."}
    grounded_prompt, sources = build_grounded_prompt(prompt)
    note = ""
    for attempt in (0, 1):
        model = pick_model(c, force=attempt == 1, ignore_fixed=attempt == 1)
        msgs = [{"role": "user", "content": grounded_prompt}]
        if c["proto"] == "anthropic":
            body, hd = {"model": model, "max_tokens": 1500, "messages": msgs}, {"x-api-key": c["key"], "anthropic-version": "2023-06-01"}
        else:
            body, hd = {"model": model, "messages": msgs}, ({"authorization": "Bearer " + c["key"]} if c["key"] else {})
        try:
            d = http_json(c["url"], hd, body, timeout=180)
            try:
                t = extract_ai_text(c["proto"], d)
            except ValueError as e:
                return {"error": "Resposta inesperada da IA (%s): %s" % (c["name"], e)}
            return {"text": note + t, "sources": sources}
        except urllib.error.HTTPError as e:
            det = e.read().decode(errors="replace")[:400]
            if attempt == 0 and e.code in (400, 404) and "model" in det.lower():
                note = "(O modelo %s não está disponível; usei o mais recente automaticamente.)\n\n" % model
                continue
            if c["name"] == "ollama" and e.code == 404 and "not found" in det.lower():
                return {"error": "O modelo %s ainda não foi baixado para o Ollama. Abra 🩺 Check-up → “⬇ Baixar modelo e ativar” (gratuito, sem chave)." % model}
            return {"error": "%s (erro %s: %s)" % (HINTS.get(e.code, "A IA respondeu com erro."), e.code, det)}
        except Exception as e:
            return {"error": "Falha ao chamar a IA (%s): %s" % (c["name"], e)}

def ask_ai(prompt):
    t0 = time.time()
    r = _ask_ai(prompt)
    err = (" | " + r["error"][:200]) if "error" in r else ""
    log("ia", "%s %.1fs chars=%d%s" % ("ERRO" if "error" in r else "ok", time.time() - t0, len(prompt), err))
    return r

# ===== Sessões por Aula / Curso / Módulo (CTR com SHA-256 + HMAC-SHA256 em Python puro) =====
SESSIONS_LOCK = threading.Lock()
MAX_ACTIVE_SESSIONS = 40
MAX_STUDENTS_PER_SESSION = 300

class RateLimiter:
    """Janela deslizante por IP; protege as rotas abertas à rede local contra força bruta e abuso."""
    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.hits = {}
        self.lock = threading.Lock()
    def allow(self, key):
        now = time.time()
        with self.lock:
            q = self.hits.setdefault(key, collections.deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            if len(self.hits) > 5000:
                for k in [k for k, v in self.hits.items() if not v or now - v[-1] > self.window][:2500]:
                    self.hits.pop(k, None)
            return True
    def blocked(self, key):
        now = time.time()
        with self.lock:
            q = self.hits.get(key)
            return bool(q) and len([t for t in q if now - t <= self.window]) >= self.limit

RL_PUBLIC = RateLimiter(240, 60.0)   # requisições públicas por IP por minuto
RL_FAIL = RateLimiter(20, 600.0)     # códigos errados / pacotes adulterados por IP em 10 min
ACTIVE_SESSIONS = {}  # code -> {"code": ..., "scope": ..., "title": ..., "track": ..., "students": {sid: {...}}, "created_at": ...}

import functools

@functools.lru_cache(maxsize=256)
def _derive_session_keys(code):
    norm = (code or "").strip().upper().encode("utf-8")
    enc_key = hashlib.pbkdf2_hmac("sha256", norm, b"QED-STUDIO-SESSION-ENC-V1", 40000, dklen=32)
    mac_key = hashlib.pbkdf2_hmac("sha256", norm, b"QED-STUDIO-SESSION-MAC-V1", 40000, dklen=32)
    return enc_key, mac_key

def _ctr_xor(data, enc_key, nonce):
    out = bytearray(len(data))
    blk_idx = 0
    for off in range(0, len(data), 32):
        stream = hashlib.sha256(enc_key + nonce + blk_idx.to_bytes(8, "big")).digest()
        chunk = data[off:off + 32]
        for j, b in enumerate(chunk):
            out[off + j] = b ^ stream[j]
        blk_idx += 1
    return bytes(out)

def encrypt_session_packet(code, payload_obj):
    enc_key, mac_key = _derive_session_keys(code)
    nonce = secrets.token_bytes(12)
    raw = zlib.compress(json.dumps(payload_obj, ensure_ascii=False).encode("utf-8"), level=6)
    cipher = _ctr_xor(raw, enc_key, nonce)
    tag = hmac.new(mac_key, b"QED1" + nonce + cipher, hashlib.sha256).digest()
    env = {"v": 1, "n": base64.urlsafe_b64encode(nonce).decode("ascii"),
           "c": base64.urlsafe_b64encode(cipher).decode("ascii"),
           "t": base64.urlsafe_b64encode(tag).decode("ascii")}
    return "QEDSESS:" + base64.urlsafe_b64encode(json.dumps(env).encode("utf-8")).decode("ascii")

def decrypt_session_packet(code, token_str):
    s = (token_str or "").strip()
    if s.startswith("QEDSESS:"):
        s = s[len("QEDSESS:"):]
    if not s:
        raise ValueError("Pacote de sessão vazio.")
    env = json.loads(base64.urlsafe_b64decode(s.encode("ascii")).decode("utf-8"))
    if env.get("v") != 1:
        raise ValueError("Versão de pacote não suportada.")
    nonce = base64.urlsafe_b64decode(env["n"].encode("ascii"))
    cipher = base64.urlsafe_b64decode(env["c"].encode("ascii"))
    tag = base64.urlsafe_b64decode(env["t"].encode("ascii"))
    enc_key, mac_key = _derive_session_keys(code)
    expected_tag = hmac.new(mac_key, b"QED1" + nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Código da aula/curso/módulo inválido ou pacote adulterado.")
    raw = _ctr_xor(cipher, enc_key, nonce)
    return json.loads(zlib.decompress(raw).decode("utf-8"))

NOT_FOUND_MSG = ("Não encontrei a aula deste código. Confira o código e se você está na mesma rede (Wi-Fi) do professor. "
                 "Se estiver, peça ao professor para usar “Testar a rede” na Sala.")
OLD_CODE_MSG = "Este código é de uma versão antiga. Peça ao professor para abrir a sala de novo no QED Studio 5.1 ou mais novo."

def norm_code(c):
    c = re.sub(r"\s+", "", str(c or "")).upper()[:64]
    if re.fullmatch(r"[A-Z0-9]{12}|[A-Z0-9]{4}(-[A-Z0-9]{4}){2}", c):  # código de aula, com ou sem traços
        b = c.replace("-", "")
        return b[:4] + "-" + b[4:8] + "-" + b[8:]
    if re.fullmatch(r"[A-Z0-9]{8}|[A-Z0-9]{4}-[A-Z0-9]{4}", c):   # código curto da 5.0
        b = c.replace("-", "")
        return b[:4] + "-" + b[4:]
    return c

def _int(v, lo=0, hi=10 ** 7):
    try:
        return max(lo, min(hi, int(v)))
    except Exception:
        return 0

def register_student(code, info, create=False):
    """Registra o resumo (já decifrado e autenticado) de um aluno na sessão."""
    if not isinstance(info, dict):
        raise ValueError("Pacote sem dados de aluno.")
    sid = str(info.get("student_id") or info.get("name") or "aluno")[:40]
    rec = {
        "student_id": sid,
        "name": str(info.get("name") or sid)[:50],
        "mission": str(info.get("mission") or "")[:60],
        "xp": _int(info.get("xp")),
        "stars_total": _int(info.get("stars_total")),
        "done_count": _int(info.get("done_count")),
        "fails": _int(info.get("fails")),
        "hints_used": _int(info.get("hints_used")),
        "sol_used": bool(info.get("sol_used")),
        "last_error": str(info.get("last_error") or "")[:140],
        "updated_at": time.strftime("%H:%M:%S"),
    }
    with SESSIONS_LOCK:
        sess = ACTIVE_SESSIONS.get(code)
        if sess and sid not in sess["students"] and len(sess["students"]) >= MAX_STUDENTS_PER_SESSION:
            raise ValueError("Turma cheia (%d alunos)." % MAX_STUDENTS_PER_SESSION)
        if not sess:
            if not create:
                return None
            if len(ACTIVE_SESSIONS) >= MAX_ACTIVE_SESSIONS:
                raise ValueError("Limite de %d sessões ativas: encerre alguma no Estúdio." % MAX_ACTIVE_SESSIONS)
            sess = ACTIVE_SESSIONS[code] = {"code": code, "scope": "AULA", "title": "Sessão Importada (%s)" % code,
                                            "track": None, "students": {}, "created_at": time.strftime("%Y-%m-%d %H:%M")}
        sess["students"][sid] = rec
        return sess["title"]

def norm_host(h):
    """Normaliza o endereço do professor (ex.: 192.168.0.10:8877 → http://192.168.0.10:8877). None = inválido."""
    h = str(h or "").strip().rstrip("/")
    if not h:
        return ""
    if not re.match(r"^https?://", h, re.I):
        h = "http://" + h
    try:
        p = urllib.parse.urlparse(h)
        port = p.port
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not p.hostname or p.path not in ("", "/") or p.query or p.username:
        return None
    netloc = p.netloc if port else "%s:8877" % p.hostname
    return "%s://%s" % (p.scheme, netloc)

def remote_json(url, body=None, timeout=6):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 headers={"content-type": "application/json", "User-Agent": "QED-Studio/" + APP_VERSION})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read(4000000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read(200000).decode("utf-8", "replace"))
        except Exception:
            return {"error": "O computador do professor respondeu HTTP %s." % e.code}
    except ValueError:
        return {"error": "Resposta inválida do computador do professor."}
    return d if isinstance(d, dict) else {"error": "Resposta inesperada do computador do professor."}

def encode_open_track(tr):
    raw = zlib.compress(json.dumps(tr, ensure_ascii=False).encode("utf-8"), 9)
    return "QEDTRACK:" + base64.urlsafe_b64encode(raw).decode("ascii")

def decode_open_track(tok):
    s = re.sub(r"\s+", "", str(tok or ""))
    if s.startswith("QEDTRACK:"):
        s = s[len("QEDTRACK:"):]
    s = s.replace("+", "-").replace("/", "_")
    s += "=" * (-len(s) % 4)
    raw = base64.urlsafe_b64decode(s.encode("ascii"))
    dobj = zlib.decompressobj()
    data = dobj.decompress(raw, 4000000)
    if dobj.unconsumed_tail:
        raise ValueError("Trilha grande demais.")
    tr = json.loads(data.decode("utf-8"))
    if not isinstance(tr, dict) or not tr.get("n") or not isinstance(tr.get("m"), list):
        raise ValueError("O código não contém uma trilha válida.")
    return tr

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sem 0/O, 1/I: fácil de ditar e de ler no telão

def make_session_code(scope="AULA", label=""):
    """Código curto da aula, ex.: K7Q2-ZX9M (40 bits). É também a chave que cifra os pacotes."""
    rnd = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return rnd[:4] + "-" + rnd[4:]

# ===== Sala de Aula ao vivo: presença dos alunos, mensagens e descoberta na rede =====
CLASS_OFFLINE_S = 40     # sem sinal há mais que isso: desconectado
CLASS_IDLE_S = 180       # sem mexer no app há 3 min: parado
CLASS_STUCK_S = 300      # 5 min com erro sem conseguir: dificuldade
CLASS_FAILS = 3          # 3 verificações seguidas com erro na missão: dificuldade
CLASS_MAX_EVENTS = 40
CLASS_MAX_MSGS = 200

def _cl(v, n):
    return str(v if v is not None else "")[:n]

def _student_event(rec, now, icon, text):
    ev = rec.setdefault("events", [])
    ev.append({"t": now, "at": time.strftime("%H:%M:%S", time.localtime(now)), "i": icon, "x": _cl(text, 140)})
    del ev[:-CLASS_MAX_EVENTS]

def class_ping(code, info):
    """Sinal de presença de um aluno (já decifrado e autenticado pelo código da aula).
    Atualiza onde ele está, dificuldades e tempo parado; devolve as mensagens do professor ainda não lidas."""
    if not isinstance(info, dict):
        raise ValueError("Pacote sem dados de aluno.")
    now = time.time()
    sid = _cl(info.get("student_id") or info.get("name") or "aluno", 40)
    done_ids = [_cl(x, 40) for x in (info.get("done_ids") or [])[:200] if isinstance(x, str)]
    new = {
        "student_id": sid,
        "name": _cl(info.get("name") or sid, 50),
        "view": _cl(info.get("view"), 20),            # editor | aventura | missao | sala
        "where": _cl(info.get("where"), 90),          # texto amigável: "Aventura · Missão 3: Indução"
        "file": _cl(info.get("file"), 80),
        "mission": _cl(info.get("mission"), 60),
        "mission_title": _cl(info.get("mission_title"), 80),
        "errs": _int(info.get("errs"), 0, 9999),
        "warns": _int(info.get("warns"), 0, 9999),
        "fail_streak": _int(info.get("fail_streak"), 0, 9999),
        "stuck_s": _int(info.get("stuck_s"), 0, 10 ** 6),
        "idle_s": _int(info.get("idle_s"), 0, 10 ** 6),
        "hidden": bool(info.get("hidden")),
        "help": bool(info.get("help")),
        "help_at": _int(info.get("help_at"), 0, 10 ** 15),
        "help_text": _cl(info.get("help_text"), 140),
        "xp": _int(info.get("xp")),
        "stars_total": _int(info.get("stars_total")),
        "done_count": _int(info.get("done_count")),
        "done_ids": done_ids,
        "fails": _int(info.get("fails")),
        "hints_used": _int(info.get("hints_used")),
        "sol_used": bool(info.get("sol_used")),
        "last_error": _cl(info.get("last_error"), 140),
        "checks_ok": _int(info.get("checks_ok")),
        "checks_err": _int(info.get("checks_err")),
        "app_version": _cl(info.get("v"), 12),
        "last_seen": now,
        "updated_at": time.strftime("%H:%M:%S"),
    }
    with SESSIONS_LOCK:
        sess = ACTIVE_SESSIONS.get(code)
        if not sess:
            return None
        studs = sess["students"]
        prev = studs.get(sid)
        if prev is None and len(studs) >= MAX_STUDENTS_PER_SESSION:
            raise ValueError("Turma cheia (%d alunos)." % MAX_STUDENTS_PER_SESSION)
        rec = prev if isinstance(prev, dict) else {}
        if not prev or "last_seen" not in prev:
            rec.setdefault("joined_at", now)
            _student_event(rec, now, "👋", "entrou na aula")
            if new["help"]:
                _student_event(rec, now, "✋", "pediu ajuda" + (": " + new["help_text"] if new["help_text"] else ""))
        else:
            if now - prev.get("last_seen", now) > CLASS_OFFLINE_S:
                _student_event(rec, now, "🔌", "voltou a se conectar")
            titles = {m.get("id"): m.get("t") for m in ((sess.get("track") or {}).get("m") or []) if isinstance(m, dict)}
            for mid in done_ids:
                if mid not in (prev.get("done_ids") or []):
                    _student_event(rec, now, "✅", "concluiu " + (titles.get(mid) or mid))
            if new["help"] and (not prev.get("help") or prev.get("help_at") != new["help_at"]):
                _student_event(rec, now, "✋", "pediu ajuda" + (": " + new["help_text"] if new["help_text"] else ""))
            if new["where"] and new["where"] != prev.get("where"):
                _student_event(rec, now, "📍", new["where"])
            if new["last_error"] and new["last_error"] != prev.get("last_error"):
                _student_event(rec, now, "✖", new["last_error"])
        rec.update(new)
        studs[sid] = rec
        last = _int(info.get("last_msg"), 0, 10 ** 9)
        msgs = [m for m in sess.get("msgs", []) if m["id"] > last and m["to"] in ("*", sid)]
        return {"ok": True, "title": sess.get("title"), "scope": sess.get("scope"), "rev": sess.get("rev", 0),
                "msgs": msgs[-20:], "has_track": bool(sess.get("track")), "help_ack": rec.get("ack_for") == new["help_at"] and new["help"]}

def class_status(rec, now=None):
    now = now or time.time()
    if "last_seen" not in rec:
        return "pacote"            # veio por pacote (sem rede) ou de uma versão antiga
    if now - rec["last_seen"] > CLASS_OFFLINE_S:
        return "offline"
    if rec.get("help") and rec.get("ack_for") != rec.get("help_at"):
        return "ajuda"
    if rec.get("fail_streak", 0) >= CLASS_FAILS or rec.get("stuck_s", 0) >= CLASS_STUCK_S:
        return "dificuldade"
    if rec.get("hidden"):
        return "fora"
    if rec.get("idle_s", 0) + (now - rec["last_seen"]) >= CLASS_IDLE_S:
        return "parado"
    return "ativo"

def class_state(code):
    """Retrato da turma para o painel do professor (status calculado agora)."""
    now = time.time()
    with SESSIONS_LOCK:
        sess = ACTIVE_SESSIONS.get(code)
        if not sess:
            return None
        track = sess.get("track") or {}
        mids = [m.get("id") for m in (track.get("m") or []) if isinstance(m, dict)]
        out = []
        for rec in sess["students"].values():
            r = {k: v for k, v in rec.items() if k != "events"}
            r["events"] = list(rec.get("events") or [])[-15:]
            r["status"] = class_status(rec, now)
            r["seen_ago"] = int(now - rec["last_seen"]) if "last_seen" in rec else None
            r["idle_now"] = int(rec.get("idle_s", 0) + (now - rec["last_seen"])) if "last_seen" in rec else None
            r["in_class_s"] = int(now - rec.get("joined_at", now))
            r["track_done"] = len([m for m in (rec.get("done_ids") or []) if m in mids])
            out.append(r)
        snap = {k: v for k, v in sess.items() if k not in ("students", "msgs")}
        snap["code_ok"] = code_address(code) is not None
        snap["msgs"] = list(sess.get("msgs", []))[-30:]
    counts = collections.Counter(r["status"] for r in out)
    total = len(mids)
    return dict(snap, students=out, counts=dict(counts), track_total=total,
                track_missions=[{"id": m.get("id"), "t": m.get("t")} for m in (track.get("m") or []) if isinstance(m, dict)],
                elapsed_s=int(now - sess.get("opened_at", now)))

def class_message(code, text, to="*", kind="msg"):
    text = _cl(text, 280).strip()
    if not text:
        raise ValueError("Mensagem vazia.")
    with SESSIONS_LOCK:
        sess = ACTIVE_SESSIONS.get(code)
        if not sess:
            raise KeyError("Sessão não encontrada.")
        msgs = sess.setdefault("msgs", [])
        mid = (msgs[-1]["id"] + 1) if msgs else 1
        msgs.append({"id": mid, "to": _cl(to or "*", 40), "text": text, "kind": kind, "at": time.strftime("%H:%M")})
        del msgs[:-CLASS_MAX_MSGS]
        return mid

# ===== Conexão aluno → professor só pelo código =====
# O código da aula (12 caracteres, ex.: K7Q2-ZX9M-4PAB) leva 40 bits secretos (a chave que cifra tudo) e,
# embaralhados com eles, o final do endereço do computador do professor na rede e a porta do app.
# Assim ninguém precisa ver nem digitar endereço; o app do aluno completa o início do endereço
# com o da própria rede (professor e alunos na mesma rede local, como o Wi-Fi da escola).
CODE_PORT_BASE = 8877  # portas 8877–8892 cabem no código
RESOLVED = {}          # código → "ip:porta" do professor já encontrado

def _code_mask(secret):
    return int.from_bytes(hashlib.sha256(b"QED-ADDR-V1" + secret.to_bytes(5, "big")).digest()[:3], "big") & 0xFFFFF

def _code_from_value(val, n):
    out = []
    for _ in range(n):
        out.append(CODE_ALPHABET[val & 31])
        val >>= 5
    c = "".join(reversed(out))
    return "-".join(c[k:k + 4] for k in range(0, n, 4))

def make_session_code(scope="AULA", label="", ip=None, port=None):
    """Código curto da aula com o caminho até este computador embutido (ver acima)."""
    ip = ip or get_lan_ip()
    port = port or (SRV.server_address[1] if SRV else CODE_PORT_BASE)
    off = port - CODE_PORT_BASE
    if not 0 <= off < 16:
        log("sala", "porta %s fora de 8877–8892: alunos só conseguirão entrar neste computador" % port)
        off = 15
    try:
        a = [int(x) for x in ip.split(".")]
        low16 = (a[2] << 8) | a[3]
    except (ValueError, IndexError):
        low16 = 1
    secret = secrets.randbits(40)
    addr = ((low16 << 4) | off) ^ _code_mask(secret)
    return _code_from_value((secret << 20) | addr, 12)

def code_address(code):
    """(final do endereço de 16 bits, porta) embutidos num código de 12 caracteres; None para outros formatos."""
    c = norm_code(code).replace("-", "")
    if len(c) != 12 or any(ch not in CODE_ALPHABET for ch in c):
        return None
    val = 0
    for ch in c:
        val = (val << 5) | CODE_ALPHABET.index(ch)
    secret, addr = val >> 20, val & 0xFFFFF
    addr ^= _code_mask(secret)
    return addr >> 4, CODE_PORT_BASE + (addr & 15)

_LAN_CACHE = {"t": 0.0, "v": []}

def _host_ips(timeout=0.8):
    """IPs do nome deste computador; em algumas redes essa consulta espera o DNS por vários segundos, então tem tempo-limite."""
    out = []
    def work():
        try:
            out.extend(inf[4][0] for inf in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
        except OSError:
            pass
    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(timeout)
    return list(out)

def lan_ips(fresh=False):
    """Endereços IPv4 deste computador nas redes locais, do mais provável (Wi-Fi/cabo da escola) ao menos.
    Evita adaptadores virtuais de VPN (ex.: Cloudflare WARP, Tailscale) quando há uma rede comum."""
    if not fresh and time.time() - _LAN_CACHE["t"] < 30:
        return list(_LAN_CACHE["v"])
    found = []
    for target in ("8.8.8.8", "192.168.0.1", "192.168.1.1", "10.0.0.1", "172.16.0.1"):
        try:
            sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sk.connect((target, 80))  # não envia nada: só pergunta ao sistema qual interface seria usada
            found.append(sk.getsockname()[0])
            sk.close()
        except OSError:
            pass
    found += _host_ips()
    def score(ip):
        try:
            a, b = [int(x) for x in ip.split(".")[:2]]
        except ValueError:
            return -9
        if a == 127 or a == 0 or (a == 169 and b == 254):
            return -9
        if ip == "172.16.0.2" or (a == 100 and 64 <= b <= 127):  # WARP / CGNAT / Tailscale
            return 0
        if a == 192 and b == 168:
            return 3
        if a == 10:
            return 2
        return 1
    uniq = []
    for ip in found:
        if ip not in uniq and score(ip) > -9:
            uniq.append(ip)
    res = sorted(uniq, key=lambda ip: -score(ip))
    _LAN_CACHE.update(t=time.time(), v=res)
    return list(res)

def teacher_candidates(code):
    ca = code_address(code)
    if not ca:
        return []
    low16, port = ca
    tail = "%d.%d" % (low16 >> 8, low16 & 255)
    own = lan_ips()
    out = []
    if any(ip.endswith("." + tail) for ip in own) or tail == "0.1":
        out.append("127.0.0.1:%d" % port)  # o professor pode ser este mesmo computador
    for ip in own:
        h = "%s.%s:%d" % (".".join(ip.split(".")[:2]), tail, port)
        if h not in out:
            out.append(h)
    return out

def probe_teacher(host, code, timeout=2.0):
    """Pergunta a um endereço se ele tem a aula deste código (resposta cifrada com o código)."""
    try:
        r = remote_json("http://" + host + "/api/class/ping",
                        {"code": code, "packet": encrypt_session_packet(code, {"probe": True})}, timeout=timeout)
    except Exception:
        return False
    if not r.get("packet"):
        return "ended" if r.get("ended") else False
    try:
        return bool(decrypt_session_packet(code, r["packet"]).get("ok"))
    except Exception:
        return False

def resolve_teacher(code):
    """'' = aula aberta neste mesmo app; 'ip:porta' = professor na rede; None = não encontrado."""
    code = norm_code(code)
    with SESSIONS_LOCK:
        if code in ACTIVE_SESSIONS:
            return ""
    h = RESOLVED.get(code)
    if h:
        pr = probe_teacher(h, code, 2.5)
        if pr == "ended":
            return "ENDED"  # o computador do professor respondeu: a aula foi encerrada
        if pr:
            return h
    for h in teacher_candidates(code):
        if probe_teacher(h, code) is True:
            RESOLVED[code] = h
            log("sala", "professor encontrado pelo código")
            return h
    RESOLVED.pop(code, None)
    return None

def class_net_check():
    """Teste de rede do professor (para o painel e para os scripts de teste)."""
    lan_ips(fresh=True)
    ip = get_lan_ip()
    port = SRV.server_address[1] if SRV else 0
    out = {"lan_ip_ok": not ip.startswith("127."), "listener": SRV_LAN is not None, "port_in_code": 0 <= port - CODE_PORT_BASE < 16,
           "adapters": len(lan_ips()), "self_reach": False, "profile": ""}
    with SESSIONS_LOCK:
        code = next(iter(ACTIVE_SESSIONS), "")
    if code and SRV_LAN is not None:
        out["self_reach"] = probe_teacher("%s:%d" % (ip, port), code)
    if os.name == "nt":
        rc, o, _ = run(["powershell", "-NoProfile", "-Command", "(Get-NetConnectionProfile | Select-Object -ExpandProperty NetworkCategory) -join ','"], timeout=15)
        out["profile"] = (o or "").strip()
    return out

def sessions_dir():
    d = os.path.join(ARGS.project or os.path.expanduser("~"), "sessoes_aula")
    os.makedirs(d, exist_ok=True)
    return d

def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def _read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()

def list_saved_sessions():
    d = sessions_dir()
    out = []
    try:
        for fn in sorted(os.listdir(d), reverse=True):
            if fn.endswith(".json"):
                try:
                    obj = _read_json(os.path.join(d, fn))
                    out.append({"file": fn, "code": obj.get("code", ""), "scope": obj.get("scope", "AULA"),
                                "title": obj.get("title", ""), "saved_at": obj.get("saved_at", ""),
                                "students": obj.get("students", {}), "closed": bool(obj.get("closed"))})
                except Exception:
                    pass
    except OSError:
        pass
    return out

def get_lan_ip():
    ips = lan_ips()
    return ips[0] if ips else "127.0.0.1"

# ===== Arquivos, Imutabilidade de Críticos e Trilhas =====
CRITICAL_FILENAMES = {"lakefile.toml", "lakefile.lean", "lake-manifest.json", "lean-toolchain", "AutoMathlib.lean"}
CRITICAL_DIRS = {".git", ".lake", "mathlib_pronto"}
SKIP = {".git", ".lake", "build", "__pycache__", "node_modules", ".trash"}
TREE_EXT = (".lean", ".md", ".toml", ".json", ".txt")
_MLDIR_CACHE = {}

def is_mathlib_dir_cached(d):
    now = time.time()
    hit = _MLDIR_CACHE.get(d)
    if hit and now - hit[0] < 5:
        return hit[1]
    v = is_mathlib_dir(d)
    if len(_MLDIR_CACHE) > 5000:
        _MLDIR_CACHE.clear()
    _MLDIR_CACHE[d] = (now, v)
    return v

def contains_protected(p, depth=4):
    """True se uma pasta do usuário contém algo crítico (impede mover/apagar o crítico junto)."""
    if not os.path.isdir(p):
        return False
    base_depth = p.rstrip(os.sep).count(os.sep)
    seen = 0
    for dp, dn, fn in os.walk(p):
        seen += 1
        if seen > 3000:
            return True  # pasta enorme: por segurança trata como protegida
        if is_mathlib_dir_cached(dp):
            return True
        if any(d in CRITICAL_DIRS for d in dn) or any(f in CRITICAL_FILENAMES for f in fn):
            return True
        if dp.count(os.sep) - base_depth >= depth:
            dn[:] = []
    return False

def is_protected_rel(rel):
    norm = (rel or "").replace("\\", "/").strip("/")
    if not norm or norm == ".":
        return False
    parts = norm.split("/")
    if parts[-1] in CRITICAL_FILENAMES:
        return True
    for part in parts:
        if part in CRITICAL_DIRS:
            return True
    base = ARGS.project or ""
    for i in range(1, len(parts) + 1):
        if is_mathlib_dir_cached(os.path.join(base, *parts[:i])):
            return True
    return False

def safe(rel):
    root = os.path.realpath(ARGS.project)
    p = os.path.realpath(os.path.join(root, rel))
    if p != root and not p.startswith(root + os.sep):
        raise ValueError("Caminho fora da pasta de trabalho.")
    return p

def rel_from_safe(p):
    root = os.path.realpath(ARGS.project)
    return os.path.relpath(os.path.realpath(p), root).replace(os.sep, "/")

def tree():
    root, out, dirs = ARGS.project, [], []
    for dp, dn, fn in os.walk(root):
        rel = os.path.relpath(dp, root)
        dn[:] = sorted(d for d in dn if d not in SKIP and not d.startswith("."))
        if rel != "." and rel.count(os.sep) >= 4:
            dn[:] = []
        if rel != ".":
            rr = rel.replace(os.sep, "/")
            dirs.append({"path": rr, "dir": True, "protected": is_protected_rel(rr)})
        for f in sorted(fn):
            if f.endswith(TREE_EXT) and not f.startswith("."):
                rpath = (f if rel == "." else os.path.join(rel, f)).replace(os.sep, "/")
                out.append({"path": rpath, "protected": is_protected_rel(rpath)})
        if len(out) > 600:
            break
    return out, dirs

def project_root(path):
    d, home = os.path.dirname(path), os.path.expanduser("~")
    while True:
        if os.path.isfile(os.path.join(d, "lakefile.lean")) or os.path.isfile(os.path.join(d, "lakefile.toml")):
            return d
        n = os.path.dirname(d)
        if n == d or len(d) <= len(home):
            return ""
        d = n

def unsafe_workspace(path):
    """Pastas do sistema nunca podem virar a pasta de trabalho (o app grava exemplos nela)."""
    p = os.path.normcase(os.path.abspath(os.path.expanduser(path))).rstrip("\\/")
    if os.name == "nt":
        if len(p) <= 3:  # C:, C:\
            return True
        bad = [os.environ.get(k, "") for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")]
    else:
        if p in ("", "/"):
            return True
        bad = ["/etc", "/usr", "/bin", "/sbin", "/boot", "/dev", "/proc", "/sys", "/lib", "/lib64", "/var", "/root", "/run", "/snap"]
    for b in bad:
        b = os.path.normcase(os.path.abspath(b)).rstrip("\\/") if b else ""
        if b and (p == b or p.startswith(b + os.sep)):
            return True
    return False

def seed_workspace():
    os.makedirs(ARGS.project, exist_ok=True)
    os.makedirs(os.path.join(ARGS.project, "trilhas"), exist_ok=True)
    if not any(f.endswith(".lean") for f in os.listdir(ARGS.project)):
        with open(os.path.join(ARGS.project, "exemplo.lean"), "w", encoding="utf-8") as f:
            f.write("-- Bem-vindo ao QED Studio! O Mathlib entra automaticamente (clique em 'Mathlib' embaixo se quiser pausar).\n"
                    "theorem soma_comm (a b : Nat) : a + b = b + a := by\n  omega\n\n"
                    "-- Quando o Mathlib estiver pronto, ℝ, ring, linarith e normas funcionam direto sem import:\n"
                    "-- theorem quad_soma (x y : ℝ) : (x + y) ^ 2 = x ^ 2 + 2 * x * y + y ^ 2 := by ring\n\n"
                    "#eval 2 + 2\n")

def list_custom_tracks():
    tdir = os.path.join(ARGS.project or "", "trilhas")
    out = []
    if not os.path.isdir(tdir):
        return out
    for fn in sorted(os.listdir(tdir)):
        if fn.endswith(".json"):
            try:
                obj = _read_json(os.path.join(tdir, fn))
                if isinstance(obj, dict) and obj.get("n"):
                    obj["_file"] = fn
                    out.append(obj)
            except Exception:
                pass
    return out

def public_cfg():
    c = ai_conf()
    return {"ai": ARGS.ai, "model": ARGS.model, "url": ARGS.url, "has_key": bool(c and c["key"]), "workspace": ARGS.project,
            "theme": getattr(ARGS, "theme", "aurora"), "fs": getattr(ARGS, "fs", 14),
            "progress": getattr(ARGS, "progress", {}), "auto_mathlib": bool(getattr(ARGS, "auto_mathlib", True)),
            "show_preflight": bool(getattr(ARGS, "show_preflight", True)),
            "offline_mode": bool(getattr(ARGS, "offline_mode", False)),
            "projector_mode": bool(getattr(ARGS, "projector_mode", False)),
            "proj_fs": getattr(ARGS, "proj_fs", 22),
            "hidden_files": getattr(ARGS, "hidden_files", []),
            "share_lan": bool(getattr(ARGS, "share_lan", False)),
            "student_session": getattr(ARGS, "student_session", {}) or {},
            "ram_gb": detect_ram_gb(), "ollama_rec": recommended_ollama_model(),
            "ollama_up": ollama_reachable(), "docs_ready": docs_ready()}

def parse_curl(text):
    t = text.replace("\\\n", " ")
    m = re.search(r"https?://[^\s'\x22\\]+", t)
    if not m:
        return None
    url = m.group(0)
    host = urllib.parse.urlparse(url).netloc
    ai = ("gemini" if "generativelanguage" in host else "anthropic" if "anthropic" in host else "openai" if "openai.com" in host
          else "openrouter" if "openrouter" in host else "ollama" if "11434" in host else "")
    key = ""
    m2 = re.search(r"(?i)(?:x-goog-api-key|x-api-key|authorization)\s*:\s*(?:bearer\s+)?([^\s'\x22]+)", t)
    m3 = re.search(r"[?&]key=([^&\s'\x22]+)", t)
    if m2: key = m2.group(1)
    if m3: key = m3.group(1)
    if key.startswith("$") or re.fullmatch(r"[A-Z0-9_]+", key) or key.upper().startswith("YOUR"):
        key = ""
    m4 = re.search(r"/models/([^/:?\s'\x22]+)", url) or re.search(r"\x22model\x22\s*:\s*\x22([^\x22]+)\x22", t)
    return {"ai": ai, "url": "" if ai else url, "key": key, "model": m4.group(1) if m4 else ""}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def local_host(self):
        """Rotas administrativas: só do próprio computador (IP de loopback) e com Host local (anti DNS-rebinding)."""
        ip = (self.client_address or ("",))[0]
        if ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return False
        hh = (self.headers.get("host") or "").strip().lower()
        if hh.startswith("["):
            hh = hh[1:hh.find("]")] if "]" in hh else hh
        elif hh.count(":") == 1:
            hh = hh.split(":", 1)[0]
        return hh in ("127.0.0.1", "localhost", "::1")
    def origin_ok(self):
        """Bloqueia POSTs vindos de outros sites abertos no navegador (CSRF)."""
        o = self.headers.get("origin")
        if o:
            try:
                host = urllib.parse.urlparse(o).hostname
            except ValueError:
                return False
            if host not in ("127.0.0.1", "localhost", "::1"):
                return False
        return (self.headers.get("content-type") or "").lower().startswith("application/json")
    def _parse_body(self, limit=4000000):
        try:
            n = int(self.headers.get("content-length", 0) or 0)
            if n < 0 or n > limit:
                return None
            d = json.loads(self.rfile.read(n) if n else b"{}")
            return d if isinstance(d, dict) else None
        except Exception:
            return None
    def read_json(self, limit=4000000):
        self._body_read = True
        return self._parse_body(limit)
    def _drain_body(self):
        """No Windows, responder sem ler o corpo do pedido faz o sistema cortar a conexão (o cliente não vê o 403)."""
        if getattr(self, "_body_read", False) or self.command != "POST":
            return
        self._body_read = True
        try:
            n = int(self.headers.get("content-length", 0) or 0)
            if 0 < n <= 1000000:
                self.rfile.read(n)
        except Exception:
            pass
    def send(self, obj, code=200, ctype="application/json"):
        self._drain_body()
        b = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("content-type", ctype + "; charset=utf-8")
        self.send_header("cache-control", "no-store"); self.send_header("x-content-type-options", "nosniff")
        self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        # Rota pública de leitura de trilhas na rede local quando habilitada pelo professor
        ip = (self.client_address or ("?",))[0]
        if u.path in ("/api/public-tracks", "/api/session/track") and not self.local_host():
            if RL_FAIL.blocked(ip) or not RL_PUBLIC.allow(ip):
                return self.send({"error": "Muitas requisições. Aguarde um pouco."}, 429)
        if u.path == "/api/public-tracks":
            if not self.local_host() and not getattr(ARGS, "share_lan", False):
                return self.send({"error": "Compartilhamento na rede local desativado pelo professor."}, 403)
            return self.send({"tracks": list_custom_tracks()})
        # Trilha da sessão, sempre cifrada com o código da aula/curso/módulo (só quem tem o código decifra)
        if u.path == "/api/session/track":
            code = norm_code(q.get("code", [""])[0])
            with SESSIONS_LOCK:
                sess = ACTIVE_SESSIONS.get(code)
                snap = {"track": sess.get("track"), "title": sess.get("title"), "scope": sess.get("scope")} if sess else None
            if not code or not snap:
                RL_FAIL.allow(ip)
                return self.send({"error": "Sessão não encontrada ou inativa no computador do professor."}, 404)
            return self.send({"packet": encrypt_session_packet(code, snap)})
        if u.path.startswith("/api/") and not self.local_host():
            return self.send({"error": "forbidden"}, 403)
        if u.path == "/api/status": return self.send(status(ARGS.project))
        if u.path == "/api/debug": return self.send(debug_info())
        if u.path == "/api/job": return self.send(job_snapshot())
        if u.path == "/api/tree":
            files, dirs = tree()
            return self.send({"root": ARGS.project, "files": files, "dirs": dirs})
        if u.path == "/api/config": return self.send(public_cfg())
        if u.path == "/api/tracks": return self.send({"tracks": list_custom_tracks()})
        if u.path == "/api/class/state":
            st = class_state(norm_code(q.get("code", [""])[0]))
            return self.send(st if st else {"error": "Sessão não encontrada."}, 200 if st else 404)
        if u.path == "/api/sessions":
            with SESSIONS_LOCK:
                active = list(ACTIVE_SESSIONS.values())
            return self.send({"active": active, "saved": list_saved_sessions(), "lan_ip": get_lan_ip()})
        if u.path == "/api/file":
            try:
                p = safe(q.get("path", [""])[0])
                rp = rel_from_safe(p)
                with open(p, encoding="utf-8", errors="replace") as f:
                    return self.send({"content": f.read(), "protected": is_protected_rel(rp)})
            except Exception as e:
                return self.send({"error": str(e)}, 400)
        if u.path in ("/", "/index.html"): return self.send(PAGE.encode("utf-8"), ctype="text/html")
        self.send({"error": "not found"}, 404)
    def do_POST(self):
        global JOB_CANCEL
        # Endpoint de envio cifrado/assinado por código da aula/curso/módulo (pode receber de alunos na rede local)
        if self.path == "/api/session/report":
            ip = (self.client_address or ("?",))[0]
            if not self.local_host() and (RL_FAIL.blocked(ip) or not RL_PUBLIC.allow(ip)):
                return self.send({"error": "Muitas requisições. Aguarde um pouco."}, 429)
            d = self.read_json(limit=200000)
            if d is None:
                return self.send({"error": "json inválido"}, 400)
            code = norm_code(d.get("code"))
            pkt = str(d.get("packet", "")).strip()
            with SESSIONS_LOCK:
                active = code in ACTIVE_SESSIONS
            if not code or not active:
                RL_FAIL.allow(ip)
                return self.send({"error": "Sessão não encontrada ou inativa neste computador."}, 404)
            try:
                info = decrypt_session_packet(code, pkt)
            except Exception as e:
                RL_FAIL.allow(ip)
                return self.send({"error": str(e)}, 403)
            try:
                title = register_student(code, info)
            except ValueError as e:
                return self.send({"error": str(e)}, 429)
            if title is None:
                return self.send({"error": "Sessão encerrada."}, 404)
            return self.send({"ok": True, "session": title})

        if self.path == "/api/class/ping":
            ip = (self.client_address or ("?",))[0]
            if not self.local_host() and (RL_FAIL.blocked(ip) or not RL_PUBLIC.allow(ip)):
                return self.send({"error": "Muitas requisições. Aguarde um pouco."}, 429)
            d = self.read_json(limit=200000)
            if d is None:
                return self.send({"error": "json inválido"}, 400)
            code = norm_code(d.get("code"))
            with SESSIONS_LOCK:
                active = code in ACTIVE_SESSIONS
            if not code or not active:
                RL_FAIL.allow(ip)
                return self.send({"error": "Aula não encontrada ou já encerrada neste computador. Confira o código.", "ended": True}, 404)
            try:
                info = decrypt_session_packet(code, str(d.get("packet", "")))
            except Exception:
                RL_FAIL.allow(ip)
                return self.send({"error": "Código da aula incorreto."}, 403)
            if isinstance(info, dict) and info.get("probe"):
                return self.send({"packet": encrypt_session_packet(code, {"ok": True})})
            try:
                r = class_ping(code, info)
            except ValueError as e:
                return self.send({"error": str(e)}, 429)
            if r is None:
                return self.send({"error": "Aula encerrada."}, 404)
            return self.send({"packet": encrypt_session_packet(code, r)})

        if not self.local_host() or not self.origin_ok():
            return self.send({"error": "forbidden"}, 403)
        d = self.read_json()
        if d is None:
            return self.send({"error": "json inválido"}, 400)

        if self.path == "/api/prewarm":
            return self.send({"ok": True, "started": bool(prewarm())})

        if self.path == "/api/prefs":
            if "theme" in d: ARGS.theme = str(d["theme"])[:20]
            if "fs" in d: ARGS.fs = max(11, min(26, int(d["fs"])))
            if "proj_fs" in d: ARGS.proj_fs = max(16, min(40, int(d["proj_fs"])))
            if "fast_check" in d:
                ARGS.fast_check = bool(d["fast_check"])
                if not ARGS.fast_check:
                    lsp_reset()
            if "show_preflight" in d: ARGS.show_preflight = bool(d["show_preflight"])
            if "offline_mode" in d: ARGS.offline_mode = bool(d["offline_mode"])
            if "projector_mode" in d: ARGS.projector_mode = bool(d["projector_mode"])
            if "share_lan" in d:
                ARGS.share_lan = bool(d["share_lan"])
                if ARGS.share_lan:
                    ensure_lan_listener()
            if isinstance(d.get("student_session"), dict):
                ss = d["student_session"]
                ARGS.student_session = {k: str(ss.get(k) or "")[:120] for k in ("name", "code", "host", "student_id", "joined", "title", "rev",
                                                                                 "last_msg", "teacher", "track_file", "track_name")}
            if isinstance(d.get("hidden_files"), list):
                ARGS.hidden_files = [str(x)[:160] for x in d["hidden_files"][:300]]
            if isinstance(d.get("progress"), dict):
                ARGS.progress = {str(k)[:30]: int(v) for k, v in list(d["progress"].items())[:300] if str(v).lstrip("-").isdigit() and 0 <= int(v) <= 3}
            save_cfg()
            return self.send({"ok": True})

        if self.path == "/api/mathlib":
            if "auto" in d:
                ARGS.auto_mathlib = bool(d["auto"])
                save_cfg()
                if not ARGS.auto_mathlib and JOB["running"] and JOB.get("auto"):
                    set_cancel(True)
            return self.send(status(ARGS.project))

        if self.path == "/api/file":
            try:
                p = safe(d.get("path", ""))
                rp = rel_from_safe(p)
                if is_protected_rel(rp):
                    return self.send({"error": "Arquivo crítico protegido contra alteração (%s)." % rp}, 403)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    f.write(d.get("content", ""))
                return self.send({"ok": True})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/folder":
            try:
                rel_d = str(d.get("path", "")).strip().strip("/")
                if not rel_d or is_protected_rel(rel_d):
                    return self.send({"error": "Pasta inválida ou protegida."}, 403)
                p = safe(rel_d)
                os.makedirs(p, exist_ok=True)
                return self.send({"ok": True})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/file/rename":
            try:
                p_old = safe(d.get("from", ""))
                p_new = safe(d.get("to", ""))
                r_old, r_new = rel_from_safe(p_old), rel_from_safe(p_new)
                root_rp = os.path.realpath(ARGS.project)
                if p_old == root_rp or p_new == root_rp or is_protected_rel(r_old) or is_protected_rel(r_new) or contains_protected(p_old):
                    return self.send({"error": "Arquivos ou pastas críticas não podem ser renomeados."}, 403)
                if not os.path.exists(p_old):
                    return self.send({"error": "Item não encontrado."}, 404)
                if os.path.exists(p_new):
                    return self.send({"error": "Já existe um item com esse nome."}, 409)
                os.makedirs(os.path.dirname(p_new), exist_ok=True)
                os.rename(p_old, p_new)
                return self.send({"ok": True, "to": r_new})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/file/delete":
            try:
                p = safe(d.get("path", ""))
                rp = rel_from_safe(p)
                if p == os.path.realpath(ARGS.project) or is_protected_rel(rp) or contains_protected(p):
                    return self.send({"error": "Item crítico protegido contra remoção (%s)." % rp}, 403)
                if not os.path.exists(p):
                    return self.send({"error": "Arquivo não encontrado."}, 404)
                trash_root = os.path.join(os.path.realpath(ARGS.project), ".trash")
                tid = "%d_%s" % (int(time.time() * 1000), os.path.basename(p))
                dest = os.path.join(trash_root, tid)
                os.makedirs(trash_root, exist_ok=True)
                shutil.move(p, dest)
                return self.send({"ok": True, "trash_id": tid, "orig_path": rp})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/file/restore":
            try:
                tid = os.path.basename(str(d.get("trash_id", "")))
                orig = str(d.get("orig_path", "")).strip("/")
                if not tid or not orig or is_protected_rel(orig):
                    return self.send({"error": "Restauração inválida."}, 400)
                trash_p = os.path.join(os.path.realpath(ARGS.project), ".trash", tid)
                dest_p = safe(orig)
                if os.path.exists(dest_p):
                    return self.send({"error": "Já existe um item em %s; renomeie-o antes de restaurar." % orig}, 409)
                if os.path.exists(trash_p):
                    os.makedirs(os.path.dirname(dest_p), exist_ok=True)
                    shutil.move(trash_p, dest_p)
                return self.send({"ok": True, "path": orig})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/tracks/save":
            try:
                tr = d.get("track") or {}
                name = str(tr.get("n") or "").strip()
                if not name or not isinstance(tr.get("m"), list):
                    return self.send({"error": "Trilha precisa de nome e lista de missões."}, 400)
                slug = re.sub(r"[^a-z0-9_-]+", "_", name.lower()).strip("_") or "trilha_aula"
                tdir = os.path.join(ARGS.project, "trilhas")
                os.makedirs(tdir, exist_ok=True)
                col = str(tr.get("c") or "")
                clean_tr = {
                    "id": re.sub(r"[^A-Za-z0-9_-]", "", str(tr.get("id") or "custom_" + slug))[:50] or "custom_" + slug,
                    "n": name[:80],
                    "e": re.sub(r"[<>\"'&`]", "", str(tr.get("e") or "🎓"))[:8] or "🎓",
                    "c": col if re.fullmatch(r"#[0-9a-fA-F]{3,8}", col) else "#8b7bff",
                    "d": str(tr.get("d") or "Trilha personalizada criada no QED Studio")[:220],
                    "custom": True,
                    "m": [x for x in tr["m"][:80] if isinstance(x, dict)],
                }
                fp = os.path.join(tdir, slug + ".json")
                with open(fp, "w", encoding="utf-8") as f:
                    json.dump(clean_tr, f, ensure_ascii=False, indent=2)
                return self.send({"ok": True, "track": clean_tr, "file": slug + ".json"})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/tracks/delete":
            try:
                slug = re.sub(r"[^a-z0-9_-]+", "_", str(d.get("slug") or "").lower()).strip("_")
                if not slug:
                    return self.send({"error": "Slug inválido."}, 400)
                fp = safe(os.path.join("trilhas", slug + ".json"))
                if os.path.isfile(fp):
                    os.remove(fp)
                return self.send({"ok": True})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/session/create":
            ensure_lan_listener()
            scope = str(d.get("scope") or "AULA").upper()
            title = str(d.get("title") or "Aula ao Vivo")[:80]
            code = norm_code(d.get("code")) or make_session_code(scope, title)
            track = d.get("track") if isinstance(d.get("track"), dict) else None
            with SESSIONS_LOCK:
                if code not in ACTIVE_SESSIONS and len(ACTIVE_SESSIONS) >= MAX_ACTIVE_SESSIONS:
                    return self.send({"error": "Limite de %d sessões ativas: encerre alguma antes." % MAX_ACTIVE_SESSIONS}, 429)
                ACTIVE_SESSIONS[code] = {
                    "code": code,
                    "scope": scope if scope in ("AULA", "CURSO", "MODULO") else "AULA",
                    "title": title,
                    "track": track,
                    "students": {},
                    "created_at": time.strftime("%Y-%m-%d %H:%M"),
                    "opened_at": time.time(),
                    "teacher": _cl(d.get("teacher"), 40),
                    "rev": 1,
                    "msgs": [],
                }
            return self.send({"ok": True, "code": code, "session": ACTIVE_SESSIONS[code]})

        if self.path == "/api/class/message":
            try:
                mid = class_message(norm_code(d.get("code")), d.get("text"), d.get("to") or "*")
            except KeyError as e:
                return self.send({"error": str(e.args[0])}, 404)
            except ValueError as e:
                return self.send({"error": str(e)}, 400)
            return self.send({"ok": True, "id": mid})

        if self.path == "/api/class/ack":
            code, sid = norm_code(d.get("code")), _cl(d.get("sid"), 40)
            with SESSIONS_LOCK:
                sess = ACTIVE_SESSIONS.get(code)
                rec = sess and sess["students"].get(sid)
                if not rec:
                    return self.send({"error": "Aluno não encontrado."}, 404)
                rec["ack_for"] = rec.get("help_at")
                _student_event(rec, time.time(), "👀", "professor viu o pedido de ajuda")
            class_message(code, str(d.get("text") or "O professor viu seu pedido e já vai te ajudar.")[:200], sid, kind="ack")
            return self.send({"ok": True})

        if self.path == "/api/class/track":
            code = norm_code(d.get("code"))
            tr = d.get("track") if isinstance(d.get("track"), dict) else None
            with SESSIONS_LOCK:
                sess = ACTIVE_SESSIONS.get(code)
                if not sess:
                    return self.send({"error": "Sessão não encontrada."}, 404)
                sess["track"] = tr
                sess["rev"] = sess.get("rev", 0) + 1
            if tr:
                class_message(code, "Nova trilha da aula: %s. Ela já está na sua Aventura." % _cl(tr.get("n"), 60), "*", kind="track")
            return self.send({"ok": True, "rev": sess["rev"]})

        if self.path == "/api/class/remove":
            code, sid = norm_code(d.get("code")), _cl(d.get("sid"), 40)
            with SESSIONS_LOCK:
                sess = ACTIVE_SESSIONS.get(code)
                ok = bool(sess and sess["students"].pop(sid, None))
            return self.send({"ok": ok})

        if self.path == "/api/class/netcheck":
            return self.send(class_net_check())

        if self.path == "/api/class/beat":
            # Aluno: cifra o sinal de presença com o código e entrega ao professor (rede local ou este PC)
            code = norm_code(d.get("code"))
            host = norm_host(d.get("host"))
            if not code:
                return self.send({"error": "Sem código de aula."}, 400)
            if host is None:
                return self.send({"error": "Endereço inválido."}, 400)
            if not host:
                host = resolve_teacher(code)
                if host == "ENDED":
                    return self.send({"error": "A aula foi encerrada pelo professor.", "ended": True})
                if host is None:
                    return self.send({"error": NOT_FOUND_MSG if code_address(code) else OLD_CODE_MSG, "unreachable": True})
            payload = d.get("payload") if isinstance(d.get("payload"), dict) else {}
            payload["v"] = APP_VERSION
            if not host:
                try:
                    r = class_ping(code, payload)
                except ValueError as e:
                    return self.send({"error": str(e)})
                if r is None:
                    return self.send({"error": "Esta aula não está aberta neste computador. Procure a aula na rede ou informe o endereço do professor.", "ended": True})
                return self.send(dict(r, via="local"))
            pkt = encrypt_session_packet(code, payload)
            if not host.startswith("http"):
                host = "http://" + host
            try:
                r = remote_json(host + "/api/class/ping", {"code": code, "packet": pkt}, timeout=5)
            except Exception:
                RESOLVED.pop(code, None)
                return self.send({"error": "Sem conexão com o computador do professor (tentando de novo…).", "offline": True})
            if r.get("error") == "not found":  # professor com versão antiga: usa o envio antigo
                r = remote_json(host + "/api/session/report", {"code": code, "packet": pkt}, timeout=5)
                return self.send(dict(r, legacy=True))
            if r.get("error"):
                return self.send({"error": r["error"], "ended": bool(r.get("ended"))})
            try:
                data = decrypt_session_packet(code, r.get("packet", ""))
            except Exception as e:
                return self.send({"error": "Resposta do professor inválida (%s)." % e})
            return self.send(dict(data if isinstance(data, dict) else {}, via="rede"))

        if self.path == "/api/session/close":
            code = norm_code(d.get("code"))
            with SESSIONS_LOCK:
                sess = ACTIVE_SESSIONS.pop(code, None)
            if not sess:
                return self.send({"error": "Sessão não encontrada."}, 404)
            fname = None
            if d.get("archive", True):
                snap = dict(sess, saved_at=time.strftime("%Y-%m-%d %H:%M:%S"), closed=True)
                fname = "%s_%s_final.json" % (re.sub(r"[^A-Z0-9_-]+", "_", code), time.strftime("%Y%m%d_%H%M%S"))
                with open(os.path.join(sessions_dir(), fname), "w", encoding="utf-8") as f:
                    json.dump(snap, f, ensure_ascii=False, indent=2)
            return self.send({"ok": True, "file": fname, "saved": list_saved_sessions()})

        if self.path == "/api/session/save":
            code = str(d.get("code") or "").strip().upper()
            with SESSIONS_LOCK:
                sess = ACTIVE_SESSIONS.get(code)
                if not sess:
                    return self.send({"error": "Sessão não encontrada."}, 404)
                snap = dict(sess)
                snap["saved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            fname = "%s_%s.json" % (re.sub(r"[^A-Z0-9_-]+", "_", code), time.strftime("%Y%m%d_%H%M%S"))
            with open(os.path.join(sessions_dir(), fname), "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=2)
            return self.send({"ok": True, "file": fname, "saved": list_saved_sessions()})

        if self.path == "/api/session/packet/encode":
            try:
                code = norm_code(d.get("code"))
                if not code:
                    return self.send({"error": "Informe o código da aula/curso/módulo."}, 400)
                pkt = encrypt_session_packet(code, d.get("payload") or {})
                return self.send({"ok": True, "packet": pkt})
            except Exception as e:
                return self.send({"error": str(e)}, 400)

        if self.path == "/api/session/packet/decode":
            try:
                code = norm_code(d.get("code"))
                pkt = str(d.get("packet") or "").strip()
                data = decrypt_session_packet(code, pkt)
                if d.get("register_student"):
                    if not isinstance(data, dict) or "track" in data:
                        return self.send({"error": "Este pacote é uma trilha, não um relatório de aluno."}, 400)
                    register_student(code, data, create=True)
                return self.send({"ok": True, "data": data})
            except Exception as e:
                return self.send({"error": str(e)}, 403)

        if self.path == "/api/session/relay":
            code = norm_code(d.get("code"))
            pkt = str(d.get("packet") or "")
            host = norm_host(d.get("host"))
            if host is None:
                return self.send({"error": "Endereço do professor inválido (use IP:porta, ex.: 192.168.0.10:8877)."}, 400)
            if not host:
                try:
                    title = register_student(code, decrypt_session_packet(code, pkt))
                except Exception as e:
                    return self.send({"error": str(e)}, 403)
                if title is None:
                    return self.send({"error": "Sessão não está ativa neste computador. Informe o endereço do professor."}, 404)
                return self.send({"ok": True, "session": title, "via": "local"})
            try:
                r = remote_json(host + "/api/session/report", {"code": code, "packet": pkt})
            except Exception as e:
                return self.send({"error": "Não consegui falar com o professor em %s (%s)." % (host, e)})
            return self.send(dict(r if isinstance(r, dict) else {}, via=host))

        if self.path == "/api/session/fetch":
            code = norm_code(d.get("code"))
            host = norm_host(d.get("host"))
            if not code:
                return self.send({"error": "Informe o código da aula/curso/módulo."}, 400)
            if host is None:
                return self.send({"error": "Endereço inválido."}, 400)
            if not host:
                host = resolve_teacher(code)
                if host is None or host == "ENDED":
                    return self.send({"error": NOT_FOUND_MSG if code_address(code) else OLD_CODE_MSG})
                if host and not host.startswith("http"):
                    host = "http://" + host
            try:
                if host:
                    r = remote_json(host + "/api/session/track?code=" + urllib.parse.quote(code))
                    if r.get("error"):
                        return self.send({"error": r["error"]})
                    data = decrypt_session_packet(code, r.get("packet", ""))
                else:
                    with SESSIONS_LOCK:
                        sess = ACTIVE_SESSIONS.get(code)
                        data = {"track": sess.get("track"), "title": sess.get("title"), "scope": sess.get("scope")} if sess else None
                    if not data:
                        return self.send({"error": "Sessão não encontrada neste computador. Informe o endereço do professor na rede local."})
            except ValueError as e:
                return self.send({"error": str(e)})
            except Exception as e:
                return self.send({"error": "Não consegui falar com o professor em %s (%s)." % (host, e)})
            tr = data.get("track") if isinstance(data, dict) else None
            return self.send({"ok": True, "track": tr if isinstance(tr, dict) else None,
                              "title": data.get("title"), "scope": data.get("scope"), "via": "rede" if host else "local"})

        if self.path == "/api/remote/public-tracks":
            host = norm_host(d.get("host"))
            if not host:
                return self.send({"error": "Informe o endereço do professor (ex.: 192.168.0.10:8877)."}, 400)
            try:
                r = remote_json(host + "/api/public-tracks")
            except Exception as e:
                return self.send({"error": "Não consegui falar com o professor em %s (%s)." % (host, e)})
            if r.get("error"):
                return self.send({"error": r["error"]})
            return self.send({"tracks": [t for t in (r.get("tracks") or []) if isinstance(t, dict) and t.get("n")]})

        if self.path == "/api/track/encode":
            tr = d.get("track")
            if not isinstance(tr, dict) or not tr.get("n") or not isinstance(tr.get("m"), list):
                return self.send({"error": "Trilha precisa de nome e missões."}, 400)
            tr = {k: v for k, v in tr.items() if not str(k).startswith("_")}
            return self.send({"ok": True, "token": encode_open_track(tr)})

        if self.path == "/api/track/decode":
            try:
                return self.send({"ok": True, "track": decode_open_track(d.get("token"))})
            except Exception as e:
                return self.send({"error": "Não foi possível ler o código QEDTRACK (%s)." % e}, 400)

        if self.path == "/api/curl":
            r = parse_curl(str(d.get("text", "")))
            if not r:
                return self.send({"error": "Não encontrei uma URL no texto colado."})
            ARGS.ai, ARGS.url, ARGS.model = r["ai"], r["url"], ""
            if r["key"]: ARGS.key = r["key"]
            save_cfg()
            return self.send(dict(r, key="", has_key=bool(ARGS.key or (ai_conf() or {}).get("key"))))

        if self.path == "/api/models":
            c = ai_conf()
            try:
                ids = list_models(c) if c else []
            except Exception as e:
                return self.send({"error": "Não consegui listar modelos: %s" % e})
            return self.send({"models": sorted(ids), "auto": best_model(c["name"], ids) if c else None})

        if self.path == "/api/check/partial":
            try:
                return self.send(partial_state(str(d.get("path") or "")))
            except Exception as e:
                return self.send({"messages": None, "busy": [], "error": str(e)[:200]})

        if self.path == "/api/check":
            proj = ""
            if d.get("path"):
                try:
                    proj = project_root(safe(d["path"]))
                except Exception as e:
                    return self.send({"error": str(e)})
            return self.send(check(d.get("code", ""), proj or d.get("project", ""), doc_key=None if d.get("scratch") else (d.get("path") or None)))

        if self.path == "/api/goal":
            proj = ""
            try:
                if d.get("path"):
                    proj = project_root(safe(d["path"]))
                return self.send(goal_fast(str(d.get("code", "")), proj, str(d.get("path") or "goal"), int(d.get("line") or 1)))
            except Exception as e:
                return self.send({"ok": False, "error": str(e)[:300]})

        if self.path == "/api/job":
            kind = d.get("kind")
            started = False
            if kind == "install":
                started = job_install()
            elif kind == "mathlib":
                started = job_mathlib(d.get("name") or "mathlib_pronto", cache_only=bool(d.get("cache_only")), olean_only=bool(d.get("olean_only")))
            elif kind == "ollama":
                started = job_ollama(d.get("model") or None)
            elif kind == "docs":
                started = job_docs()
            elif kind == "cancel":
                set_cancel(True)
                started = True
            return self.send({"started": bool(started)})

        if self.path == "/api/win_speedup":
            return self.send(windows_defender_speedup())
        if self.path == "/api/shortcuts":
            return self.send(windows_shortcuts(bool(d.get("desktop", True)), bool(d.get("startmenu", True))))

        if self.path == "/api/selftest":
            return self.send(selftest())
        if self.path == "/api/log":
            log("página", str(d.get("msg", ""))[:300])
            return self.send({"ok": True})
        if self.path == "/api/quit":
            self.send({"ok": True})
            threading.Timer(0.3, request_quit).start()
            return
        if self.path == "/api/config":
            ai = str(d.get("ai", "") or "")
            if ai and ai not in PRESETS:
                return self.send({"error": "provedor inválido"}, 400)
            model = str(d.get("model", "") or "").strip()
            if model and not re.fullmatch(r"[A-Za-z0-9._:/@+-]{1,100}", model):
                return self.send({"error": "Nome de modelo inválido."}, 400)
            url = str(d.get("url", "") or "").strip() if "url" in d else None
            if url and not re.match(r"^https?://[^\s]{3,290}$", url):
                return self.send({"error": "A URL da IA deve começar com http:// ou https://."}, 400)
            ws_in = str(d.get("workspace", "") or "").strip()
            if ws_in:
                wp = os.path.realpath(os.path.abspath(os.path.expanduser(ws_in)))
                sysdirs = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/proc", "/sbin", "/sys", "/usr")
                if len(ws_in) > 400 or wp in ("/", "/var", "/run", "/home", "/media", "/mnt", "/tmp") or any(wp == b or wp.startswith(b + os.sep) for b in sysdirs) or os.path.isfile(wp):
                    return self.send({"error": "Pasta de trabalho inválida: escolha uma pasta sua (ex.: ~/lean-projetos)."}, 400)
            ARGS.ai, ARGS.model = ai, model
            if url is not None: ARGS.url = url
            if d.get("key"): ARGS.key = str(d["key"]).strip()[:300]
            if "auto_mathlib" in d:
                ARGS.auto_mathlib = bool(d["auto_mathlib"])
            if "show_preflight" in d:
                ARGS.show_preflight = bool(d["show_preflight"])
            if "offline_mode" in d:
                ARGS.offline_mode = bool(d["offline_mode"])
            if "fast_check" in d:
                ARGS.fast_check = bool(d["fast_check"])
                if not ARGS.fast_check:
                    lsp_reset()
            if "projector_mode" in d:
                ARGS.projector_mode = bool(d["projector_mode"])
            if "share_lan" in d:
                ARGS.share_lan = bool(d["share_lan"])
                if ARGS.share_lan:
                    ensure_lan_listener()
            ws = str(d.get("workspace", "")).strip()
            if ws and unsafe_workspace(ws):
                return self.send({"error": "Escolha uma pasta sua (Documentos, Área de Trabalho…), não uma pasta do sistema."}, 400)
            if ws:
                try:
                    ARGS.project = os.path.abspath(os.path.expanduser(ws))
                    seed_workspace()
                except OSError as e:
                    return self.send({"error": "Pasta inválida: %s" % e})
            save_cfg()
            if not ARGS.auto_mathlib and JOB["running"] and JOB.get("auto"):
                set_cancel(True)
            return self.send({"ok": True})

        if self.path == "/api/ai":
            return self.send(ask_ai(str(d.get("prompt", ""))[:20000]))
        self.send({"error": "not found"}, 404)

QUIT_EVENT = threading.Event()
GUI_QUIT = []  # funções para fechar a janela nativa (GTK) a partir de outra thread

def request_quit(*_):
    """Encerramento limpo: para o servidor, fecha a janela e apaga temporários."""
    if QUIT_EVENT.is_set():
        return
    QUIT_EVENT.set()
    try:
        for s in (SRV, SRV_LAN):
            if s:
                threading.Thread(target=s.shutdown, daemon=True).start()
    except Exception:
        pass
    for fn in GUI_QUIT:
        try:
            fn()
        except Exception:
            pass

def final_cleanup():
    lsp_reset(sync=True)
    n = cleanup_temp()
    for s in (SRV, SRV_LAN):
        try:
            if s:
                s.server_close()
        except Exception:
            pass
    log("fim", "encerrado (temporários removidos: %d)" % n)

SRV_LAN = None

def windows_defender_speedup():
    """Pede ao Windows (com o aviso de administrador) para o Defender não examinar as pastas do Lean/Mathlib.
    A Mathlib tem dezenas de milhares de arquivos: o exame em tempo real de cada um deixa a instalação e a
    primeira verificação várias vezes mais lentas. Só as pastas do Lean/Mathlib entram na exclusão."""
    if os.name != "nt":
        return {"error": "Disponível só no Windows."}
    home = os.path.expanduser("~")
    paths = [os.environ.get("ELAN_HOME") or os.path.join(home, ".elan"),
             ARGS.project or os.path.join(home, "lean-projetos"), mathlib_base(),
             os.path.join(home, ".cache", "mathlib"), CACHE_ROOT]
    q = ",".join("'" + p.replace("'", "''") + "'" for p in paths)
    ps = "Add-MpPreference -ExclusionPath " + q
    try:
        import ctypes
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe",
                                                "-NoProfile -WindowStyle Hidden -Command \"" + ps + "\"", None, 0)
    except Exception as e:
        return {"error": str(e)}
    if r <= 32:
        return {"error": "O Windows não autorizou (pedido de administrador recusado ou bloqueado)."}
    cfg_set("defender_done", True)
    log("windows", "exclusões do Defender pedidas: %s" % paths)
    return {"ok": True, "paths": paths}

WINDOW_MODE = ["?"]

def _win_native_window(url):
    """Windows: abre a janela própria do QED Studio (motor WebView2 do sistema, dentro do QED Studio.exe).
    Devolve True se a janela abriu; None para cair na janela do Edge."""
    exe = os.environ.get("QED_LAUNCHER") or ""
    if os.name != "nt" or not exe or not os.path.isfile(exe):
        return None
    cfg = load_cfg()
    mark = cfg.get("janela") or {}
    if mark.get("v") == APP_VERSION and mark.get("ok") is False and time.time() - mark.get("t", 0) < 7 * 86400:
        return None  # já falhou nesta versão: não perder tempo a cada abertura (tenta de novo em 7 dias)
    data = os.path.join(CACHE_ROOT, "webview2")
    os.makedirs(data, exist_ok=True)
    ok_flag = os.path.join(data, "qed-janela.ok")
    try:
        os.remove(ok_flag)
    except OSError:
        pass
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # a janela nova pode vir para a frente
    except Exception:
        pass
    try:
        proc = subprocess.Popen([exe, "--janela", url, data])
    except OSError as e:
        log("janela", "não consegui iniciar a janela própria: %s" % e)
        return None
    t0 = time.time()
    while time.time() - t0 < 25:
        if os.path.exists(ok_flag):
            break
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    rc = proc.poll()
    if not os.path.exists(ok_flag) and (rc is None or rc != 0):
        if rc is None:
            try:
                proc.kill()
            except Exception:
                pass
        why = {3: "WebView2 não encontrado neste Windows", 4: "WebView2 não respondeu"}.get(rc, "código %s" % rc)
        log("janela", "janela própria indisponível (%s); usando a janela do Edge" % why)
        cfg_set("janela", {"v": APP_VERSION, "ok": False, "t": time.time(), "why": why})
        return None
    if not mark.get("ok"):
        cfg_set("janela", {"v": APP_VERSION, "ok": True, "t": time.time()})
    WINDOW_MODE[0] = "nativa (WebView2)"
    GUI_QUIT.append(lambda: proc.terminate() if proc.poll() is None else None)
    threading.Thread(target=lambda: (proc.wait(), request_quit()), daemon=True).start()
    return True

def ensure_lan_listener():
    """Abre a porta na rede local (IP da máquina) só quando o professor usa sala/compartilhamento."""
    global SRV_LAN
    if SRV_LAN is not None or SRV is None:
        return SRV_LAN is not None
    ip = get_lan_ip()
    if not ip or ip.startswith("127."):
        return False
    try:
        SRV_LAN = ThreadingHTTPServer((ip, SRV.server_address[1]), H)
    except OSError as e:
        log("rede", "não consegui abrir a porta na rede local (%s): %s" % (ip, e))
        return False
    threading.Thread(target=SRV_LAN.serve_forever, daemon=True).start()
    log("rede", "atendendo também na rede local: http://%s:%d" % (ip, SRV.server_address[1]))
    return True

def open_window(url, force_browser=False):
    if not force_browser and os.name == "nt":
        if _win_native_window(url):
            return True
    if not force_browser and os.name != "nt":
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            try:
                gi.require_version("WebKit2", "4.1")
            except ValueError:
                gi.require_version("WebKit2", "4.0")
            from gi.repository import Gtk, WebKit2
        except Exception as e:
            log("janela", "GTK/WebKit indisponível: %s" % e)
        else:
            try:
                from gi.repository import GLib
                GLib.set_prgname(APP_SLUG)
                GLib.set_application_name(APP_NAME)
            except Exception:
                pass
            w = Gtk.Window(title=APP_NAME)
            w.set_default_size(1360, 840)
            try:
                icon_p = "/usr/share/icons/hicolor/scalable/apps/%s.svg" % APP_SLUG
                if not os.path.isfile(icon_p):
                    icon_p = os.path.join(CACHE_ROOT, APP_SLUG + ".svg")
                    os.makedirs(CACHE_ROOT, exist_ok=True)
                    with open(icon_p, "w", encoding="utf-8") as f:
                        f.write(owl_svg("i"))
                w.set_icon_from_file(icon_p)
            except Exception as e:
                log("janela", "ícone indisponível: %s" % e)
            v = WebKit2.WebView()
            w.add(v)
            def policy(view, dec, typ):
                if typ == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
                    webbrowser.open(dec.get_navigation_action().get_request().get_uri())
                    dec.ignore()
                    return True
                return False
            v.connect("decide-policy", policy)
            w.connect("destroy", lambda *_: (QUIT_EVENT.set(), Gtk.main_quit()))
            from gi.repository import GLib as _GLib
            GUI_QUIT.append(lambda: _GLib.idle_add(Gtk.main_quit))
            v.load_uri(url)
            WINDOW_MODE[0] = "nativa (GTK/WebKit)"
            w.show_all()
            Gtk.main()
            return True
        cands = ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "microsoft-edge", "brave-browser", "msedge"]
        cands += [os.path.join(os.environ.get(e, ""), r"Microsoft\Edge\Application\msedge.exe") for e in ("ProgramFiles(x86)", "ProgramFiles")]
        cands += [os.path.join(os.environ.get(e, ""), r"Google\Chrome\Application\chrome.exe") for e in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        for c in cands:
            exe = shutil.which(c) or (c if os.path.isabs(c) and os.path.isfile(c) else None)
            if exe:
                prof = os.path.join(os.path.dirname(LOGFILE), "perfil")
                WINDOW_MODE[0] = "navegador (%s)" % os.path.basename(exe)
                proc = subprocess.Popen([exe, "--app=" + url, "--user-data-dir=" + prof, "--window-size=1360,840", "--class=" + APP_SLUG,
                                         "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"])
                GUI_QUIT.append(lambda: proc.terminate() if proc.poll() is None else None)
                threading.Thread(target=lambda: (proc.wait(), request_quit()), daemon=True).start()
                return True
    WINDOW_MODE[0] = "navegador padrão"
    webbrowser.open(url)
    return False

def main():
    global ARGS, SRV
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="", help="pasta de trabalho (padrão: ~/lean-projetos)")
    ap.add_argument("--port", type=int, default=8877)
    ap.add_argument("--browser", action="store_true", help="abrir no navegador em vez de janela própria")
    ap.add_argument("--ai", choices=sorted(PRESETS), default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--key", default="")
    ap.add_argument("--no-mathlib", action="store_true", help="iniciar com o Mathlib automático pausado")
    ARGS = ap.parse_args()
    cfg = load_cfg()
    for k in ("ai", "model", "url", "key"):
        if not getattr(ARGS, k):
            setattr(ARGS, k, cfg.get(k, ""))
    ARGS.project = os.path.abspath(os.path.expanduser(ARGS.project or cfg.get("workspace") or os.path.join(os.path.expanduser("~"), "lean-projetos")))
    ARGS.theme, ARGS.fs = cfg.get("theme", "aurora"), cfg.get("fs", 14)
    ARGS.progress = cfg.get("progress", {})
    ARGS.auto_mathlib = False if ARGS.no_mathlib else cfg.get("auto_mathlib", True)
    ARGS.show_preflight = cfg.get("show_preflight", True)
    ARGS.offline_mode = cfg.get("offline_mode", False)
    ARGS.projector_mode = cfg.get("projector_mode", False)
    ARGS.proj_fs = cfg.get("proj_fs", 22)
    ARGS.fast_check = cfg.get("fast_check", True)
    ARGS.hidden_files = cfg.get("hidden_files", [])
    ARGS.share_lan = cfg.get("share_lan", False)
    ARGS.student_session = cfg.get("student_session") or {}
    seed_workspace()
    add_elan_path()
    cleanup_temp(max_age=3600)  # restos de execuções anteriores interrompidas
    if (os.name == "nt" and os.environ.get("QED_LAUNCHER") and not cfg.get("shortcuts_done")
            and not os.path.exists(os.path.join(os.path.dirname(os.environ["QED_LAUNCHER"]), "installed.flag"))):  # instalado: o Setup já criou os atalhos
        def _first_run_shortcut():
            r = windows_shortcuts(desktop=True, startmenu=True)
            if r.get("ok"):
                try:
                    c2 = load_cfg()
                    c2["shortcuts_done"] = True
                    p = cfg_path()
                    with open(p, "w", encoding="utf-8") as f:
                        json.dump(c2, f)
                except Exception:
                    pass
        threading.Thread(target=_first_run_shortcut, daemon=True).start()
    if ARGS.fast_check and shutil.which("lean"):
        threading.Timer(1.5, prewarm).start()
    # Sem downloads ou instalações automáticas na abertura: apenas diagnóstico rápido na janela inicial
    log("início", "%s v%s %s | lean=%s | auto_mathlib=%s" % (APP_NAME, APP_VERSION, platform.platform(), shutil.which("lean"), ARGS.auto_mathlib))
    srv = None
    for port in range(ARGS.port, ARGS.port + 10):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), H)
            break
        except OSError:
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/api/status" % port, timeout=2) as r:
                    if json.load(r).get("app") in (APP_SLUG, "assistente-lean"):
                        open_window("http://127.0.0.1:%d" % port, ARGS.browser)
                        return
            except Exception:
                pass
    if not srv:
        print("Nenhuma porta livre entre %d e %d." % (ARGS.port, ARGS.port + 9))
        return
    SRV = srv
    if getattr(ARGS, "share_lan", False):
        ensure_lan_listener()
    url = "http://127.0.0.1:%d" % port
    print(APP_NAME, "em", url, "(Ctrl+C para sair)")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        import signal
        signal.signal(signal.SIGTERM, lambda *_: request_quit())
    except Exception:
        pass
    try:
        native = open_window(url, ARGS.browser)
        if native is True and QUIT_EVENT.is_set():
            pass  # a janela GTK já foi fechada
        else:
            while not QUIT_EVENT.wait(0.5):
                pass
    except KeyboardInterrupt:
        print("\nAté logo!")
    request_quit()
    final_cleanup()
    os._exit(0)

OWL_SVG_TEMPLATE = (
'<svg viewBox="0 0 128 128" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="QED Studio">'
'<defs>'
'<linearGradient id="__ID__bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#6d28d9"/><stop offset=".52" stop-color="#4338ca"/><stop offset="1" stop-color="#1d4ed8"/></linearGradient>'
'<radialGradient id="__ID__gl" cx=".26" cy=".14" r=".8"><stop offset="0" stop-color="#ffffff" stop-opacity=".30"/><stop offset=".55" stop-color="#ffffff" stop-opacity="0"/></radialGradient>'
'<linearGradient id="__ID__bd" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#e4dcff"/><stop offset="1" stop-color="#a78bfa"/></linearGradient>'
'<linearGradient id="__ID__wg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8b5cf6"/><stop offset="1" stop-color="#6d28d9"/></linearGradient>'
'<radialGradient id="__ID__ir" cx=".42" cy=".38" r=".7"><stop offset="0" stop-color="#818cf8"/><stop offset=".5" stop-color="#4338ca"/><stop offset="1" stop-color="#1e1b4b"/></radialGradient>'
'<linearGradient id="__ID__bk" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fef08a"/><stop offset="1" stop-color="#f59e0b"/></linearGradient>'
'</defs>'
'<rect x="4" y="4" width="120" height="120" rx="30" fill="url(#__ID__bg)"/>'
'<rect x="4" y="4" width="120" height="120" rx="30" fill="url(#__ID__gl)"/>'
'<rect x="5.25" y="5.25" width="117.5" height="117.5" rx="28.75" fill="none" stroke="#ffffff" stroke-opacity=".22" stroke-width="1.5"/>'
'<ellipse cx="64" cy="111" rx="27" ry="4" fill="#0b0a2a" opacity=".3"/>'
'<path d="M33 21 Q46 25 54 32 Q64 28.5 74 32 Q82 25 95 21 Q99.5 38 97.5 56 C97.5 84 83 107 64 107 C45 107 30.5 84 30.5 56 Q28.5 38 33 21 Z" fill="url(#__ID__bd)"/>'
'<path d="M32.5 62 C27 77 32 95 47 102.5 C41 91 38.5 77 40.5 64 Z M95.5 62 C101 77 96 95 81 102.5 C87 91 89.5 77 87.5 64 Z" fill="url(#__ID__wg)" opacity=".7"/>'
'<ellipse cx="64" cy="92" rx="17.5" ry="12.5" fill="#faf5ff" opacity=".92"/>'
'<path d="M55 90 q4.5 3.4 9 0 q4.5 3.4 9 0 M59.5 97 q4.5 3.4 9 0" fill="none" stroke="#c4b5fd" stroke-width="1.6" stroke-linecap="round"/>'
'<path d="M38 33 Q47 29 56 34 M72 34 Q81 29 90 33" fill="none" stroke="#7c3aed" stroke-opacity=".45" stroke-width="2" stroke-linecap="round"/>'
'<circle cx="47" cy="56" r="19" fill="#f3efff"/><circle cx="81" cy="56" r="19" fill="#f3efff"/>'
'<circle cx="47" cy="56" r="13" fill="#ffffff" stroke="#d8cffc" stroke-width="1"/><circle cx="81" cy="56" r="13" fill="#ffffff" stroke="#d8cffc" stroke-width="1"/>'
'<circle cx="48.2" cy="57" r="8.6" fill="url(#__ID__ir)"/><circle cx="79.8" cy="57" r="8.6" fill="url(#__ID__ir)"/>'
'<circle cx="48.2" cy="57.3" r="4.3" fill="#0f0a2e"/><circle cx="79.8" cy="57.3" r="4.3" fill="#0f0a2e"/>'
'<circle cx="51.3" cy="53.6" r="2.5" fill="#ffffff"/><circle cx="82.9" cy="53.6" r="2.5" fill="#ffffff"/>'
'<circle cx="45.4" cy="60.6" r="1.15" fill="#ffffff" opacity=".85"/><circle cx="77" cy="60.6" r="1.15" fill="#ffffff" opacity=".85"/>'
'<path d="M38.5 46.5 Q47 41.2 55.5 46.5 M72.5 46.5 Q81 41.2 89.5 46.5" fill="none" stroke="#a78bfa" stroke-opacity=".8" stroke-width="1.5" stroke-linecap="round"/>'
'<path d="M56 68.5 L64 88 L72 68.5 M58.9 75.5 H69.1" fill="none" stroke="#7c2d12" stroke-opacity=".32" stroke-width="7.6" stroke-linecap="round" stroke-linejoin="round" transform="translate(0 1)"/>'
'<path d="M56 68.5 L64 88 L72 68.5 M58.9 75.5 H69.1" fill="none" stroke="url(#__ID__bk)" stroke-width="5.2" stroke-linecap="round" stroke-linejoin="round"/>'
'<path d="M57.4 70 L62.6 82.6" fill="none" stroke="#fffbeb" stroke-opacity=".75" stroke-width="1.2" stroke-linecap="round"/>'
'<path d="M54 105 v3 M58 105 v3 M70 105 v3 M74 105 v3" fill="none" stroke="#f59e0b" stroke-width="2.6" stroke-linecap="round"/>'
'</svg>')

def owl_svg(prefix):
    """Logo oficial (coruja ∀) com IDs de gradiente únicos por uso na página."""
    return OWL_SVG_TEMPLATE.replace("__ID__", prefix)

def owl_favicon_uri():
    return "data:image/svg+xml," + urllib.parse.quote(owl_svg("f"), safe="")

PAGE = r'''<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" type="image/svg+xml" href="__FAVICON__">
<title>QED Studio</title>
<style>
:root{--fs:14px;--lh:23px;--font-sans:system-ui,"Segoe UI",Roboto,sans-serif;--font-mono:ui-monospace,"JetBrains Mono","Fira Code",Menlo,Consolas,monospace;--font-serif:Georgia,"Times New Roman",serif;color-scheme:dark}
:root,:root[data-theme=aurora]{--bg:#14131f;--bg2:#1b1a2b;--bg3:#25243b;--bd:#34325a;--tx:#e6e4ff;--mu:#918fb8;--ac:#8b7bff;--ac2:#c084fc;--er:#ff6b81;--wa:#f5c451;--ok:#4ade80;--k:#c792ea;--t:#82aaff;--c:#6b6a8f;--s:#c3e88d;--n:#f78c6c;--m:#ffcb6b;--y:#89ddff;--o:#ff9ac1}
:root[data-theme=meianoite]{--bg:#0b1220;--bg2:#101a2e;--bg3:#17233d;--bd:#25365a;--tx:#dbe7ff;--mu:#7f93b8;--ac:#38bdf8;--ac2:#818cf8;--k:#7dd3fc;--t:#a5b4fc;--c:#5b6f94;--s:#86efac;--n:#fdba74;--m:#fde68a;--y:#67e8f9;--o:#f0abfc}
:root[data-theme=floresta]{--bg:#101a16;--bg2:#15221c;--bg3:#1d2f26;--bd:#2c4a3b;--tx:#e1f5ea;--mu:#86a898;--ac:#34d399;--ac2:#a3e635;--k:#6ee7b7;--t:#7dd3fc;--c:#5f7f70;--s:#fde68a;--n:#fdba74;--m:#fcd34d;--y:#5eead4;--o:#f9a8d4}
:root[data-theme=solar]{--bg:#1c1512;--bg2:#251c17;--bg3:#33261f;--bd:#4d3a2f;--tx:#ffeedd;--mu:#b89d8a;--ac:#ff8a4c;--ac2:#ffd166;--onac:#2a1608;--k:#ff9e64;--t:#ffd166;--c:#8a7060;--s:#a9dc76;--n:#ff6188;--m:#fc9867;--y:#78dce8;--o:#ff6188}
:root[data-theme=neon]{--bg:#0a0a14;--bg2:#10101e;--bg3:#1a1a30;--bd:#2c2c52;--tx:#e8f0ff;--mu:#7f86b2;--ac:#00f5d4;--ac2:#f15bb5;--onac:#06101a;--k:#f15bb5;--t:#00bbf9;--c:#5a5f8a;--s:#9bf6a3;--n:#fee440;--m:#fee440;--y:#00f5d4;--o:#ff7ad9}
:root[data-theme=claro]{color-scheme:light;--bg:#fbfbfe;--bg2:#f1f2f9;--bg3:#e6e8f4;--bd:#d3d6e8;--tx:#1d2033;--mu:#6b7090;--ac:#5b5bf0;--ac2:#8b5cf6;--er:#d92d4b;--wa:#b7791f;--ok:#16a34a;--k:#7c3aed;--t:#2563eb;--c:#8a8fa8;--s:#15803d;--n:#c2410c;--m:#b45309;--y:#0e7490;--o:#be185d}
*{box-sizing:border-box}html,body{height:100%;margin:0;overflow:hidden}
body{color:var(--tx);font:14px/1.55 var(--font-sans);background:radial-gradient(1000px 500px at 0 -10%,color-mix(in srgb,var(--ac) 16%,transparent),transparent 60%),radial-gradient(800px 400px at 100% 110%,color-mix(in srgb,var(--ac2) 12%,transparent),transparent 60%),var(--bg)}
button,input,textarea,select{font:inherit;color:var(--tx)}
button{background:var(--bg3);border:1px solid var(--bd);padding:5px 12px;border-radius:9px;cursor:pointer;transition:transform .16s ease,border-color .16s ease,background-color .16s ease}button:hover{border-color:var(--ac);transform:translateY(-1px)}button:disabled{opacity:.5;cursor:not-allowed;transform:none}
button.pri{background:linear-gradient(135deg,var(--ac),var(--ac2));border:0;color:#fff;font-weight:600;box-shadow:0 4px 14px color-mix(in srgb,var(--ac) 34%,transparent)}
input,select,textarea.fld{width:100%;background:var(--bg);border:1px solid var(--bd);border-radius:10px;padding:7px 11px;outline:0;transition:border-color .16s ease,box-shadow .16s ease}input:focus,select:focus,textarea.fld:focus{border-color:var(--ac);box-shadow:0 0 0 3px color-mix(in srgb,var(--ac) 22%,transparent)}
code{background:var(--bg3);padding:0 5px;border-radius:5px;font-family:var(--font-mono)}pre{margin:0;white-space:pre-wrap;word-break:break-word;font:13px/1.5 var(--font-mono)}
.hint{color:var(--mu);font-size:12px}.row{display:flex;gap:6px;margin:8px 0;align-items:center;flex-wrap:wrap}.h{font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--mu);margin:2px 0 8px;font-weight:600}
#app{display:grid;height:100vh;grid-template-columns:64px 270px minmax(0,1fr) 360px;grid-template-rows:46px minmax(0,1fr) 28px}
#app.nochat{grid-template-columns:64px 270px minmax(0,1fr)}#app.nochat #chat{display:none}
#app.noside{grid-template-columns:64px minmax(0,1fr) 360px}#app.noside #side{display:none}
#app.nochat.noside{grid-template-columns:64px minmax(0,1fr)}
body.proj{--mu:color-mix(in srgb,var(--tx) 74%,var(--bg));--c:color-mix(in srgb,var(--tx) 64%,var(--bg));--bd:color-mix(in srgb,var(--tx) 26%,var(--bg))}
body.proj #app{grid-template-rows:54px minmax(0,1fr) 34px}body.proj #status{font-size:14px}
body.proj #top .brand{font-size:18px}body.proj .modes button,body.proj #top .tb2{font-size:16px}
body.proj .tb{font-size:15px;padding:7px 14px}body.proj #ptabs button{font-size:16px;padding:6px 14px}
body.proj .pb{font-size:16px;padding:9px 13px}body.proj .pb pre,body.proj #o_txt{font-size:16px;line-height:1.5}body.proj .verdict{font-size:17px}body.proj .verdict small{font-size:14px}
body.proj .gl pre,body.proj .gg{font-size:19px;line-height:1.55}body.proj .dl{font-size:16px}body.proj .dsum,body.proj .hint{font-size:14px}
body.proj #sh{font-size:15px}body.proj #sh pre{font-size:15px}body.proj #ac .ai{font-size:16px;padding:8px 14px}
body.proj .m.u,body.proj .m.a{font-size:16px}body.proj #ci{font-size:16px}
body.proj #cl{background:color-mix(in srgb,var(--ac) 16%,transparent);box-shadow:inset 5px 0 var(--ac)}
body.proj .sq{text-decoration-thickness:3px;text-underline-offset:6px}body.proj #lh .b{border-left-width:5px}
body.proj #gut div.e,body.proj #gut div.w{font-weight:800}
body.proj .bubble{font-size:18px}body.proj .opt{font-size:18px;padding:14px 18px}body.proj .lcard{font-size:17px}body.proj .mitem{font-size:17px}body.proj .fill-box{font-size:19px}body.proj .nt{font-size:14px}body.proj .gl2{font-size:28px}body.proj .mc h3{font-size:21px}body.proj .goalbox{font-size:16px}
body.proj #act button{color:var(--tx)}
body.proj #mid{--ph:clamp(300px,44vh,620px)}
body.proj .pb pre,body.proj #o_txt{font-size:18px}body.proj .gl pre,body.proj .gg{font-size:22px}body.proj .dl{font-size:19px;line-height:1.5}body.proj .gl{padding:12px 16px}
body.proj .sg button{font-size:16px;padding:5px 14px}
body.proj #game{padding:26px 40px}body.proj .ms{max-width:min(1250px,94%)}body.proj #game .hint{font-size:16px}
body.proj .bubble{font-size:22px;padding:16px 20px}body.proj .bubble .mas{width:52px;height:52px;flex-basis:52px}body.proj .q{font-size:26px}
body.proj .opt{font-size:22px;padding:16px 22px}body.proj .lcard{font-size:20px}body.proj .lcard h4{font-size:21px}body.proj .sym-tbl{font-size:19px}body.proj .sym-tbl td:first-child{font-size:24px}
body.proj .mitem{font-size:20px;padding:14px 18px}body.proj .fill-box{font-size:24px}body.proj .blank{min-width:110px}body.proj .blk{font-size:19px}body.proj pre.ex,body.proj pre.head,body.proj .slots .blk pre,body.proj .bank .blk pre{font-size:20px}
body.proj .res{font-size:20px}body.proj .big{font-size:19px;padding:13px 18px}body.proj .gl2{font-size:34px}body.proj .nd{width:170px}body.proj .nt{font-size:15px}body.proj .wd .wh b{font-size:18px}
body.proj .wc{transform:scale(1.25)}body.proj #studio_view{font-size:16px}
.projbar{display:flex;align-items:center;gap:6px;background:color-mix(in srgb,var(--ac) 18%,var(--bg));border:1px solid var(--ac);border-radius:99px;padding:3px 6px 3px 12px;font-weight:600;white-space:nowrap}.projbar[hidden]{display:none}.projbar button{padding:2px 10px;border-radius:99px;font-size:13px}.projbar b{min-width:42px;text-align:center;font-family:var(--font-mono)}
#act{background:var(--bg2);border-right:1px solid var(--bd);display:flex;flex-direction:column;align-items:center;gap:5px;padding:8px 0;overflow-y:auto}
#act button{width:56px;height:50px;padding:0;border:0;background:none;font-size:18px;color:var(--mu);border-radius:12px;position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;flex-shrink:0}#act button .al{font:600 9.5px/1 var(--font-sans);letter-spacing:.01em}#act .grp{font:700 8.5px/1 var(--font-sans);text-transform:uppercase;letter-spacing:.09em;color:var(--mu);opacity:.75;margin:8px 0 2px}#act .sep{width:34px;height:1px;background:var(--bd);margin:6px 0;flex-shrink:0}
#top{grid-column:1/-1;display:flex;align-items:center;gap:12px;padding:0 12px;background:var(--bg2);border-bottom:1px solid var(--bd);min-width:0;overflow:hidden}
#top .brand{display:flex;align-items:center;gap:8px;font-weight:700;letter-spacing:-.01em;white-space:nowrap;font-size:15px}#top .brand .bl{width:30px;height:30px;display:block;flex-shrink:0}#top .brand .bl svg{width:100%;height:100%;display:block}
.modes{display:flex;gap:3px;background:var(--bg);padding:3px;border-radius:12px;border:1px solid var(--bd)}.modes button{border:0;background:none;color:var(--mu);border-radius:9px;padding:5px 14px;font-weight:600;white-space:nowrap}.modes button:hover{color:var(--tx);transform:none;background:var(--bg3)}.modes button.on{background:linear-gradient(135deg,var(--ac),var(--ac2));color:var(--onac,#fff);box-shadow:0 3px 12px color-mix(in srgb,var(--ac) 35%,transparent)}
#top .ver{font:600 11px/1 var(--font-mono);color:var(--mu);border:1px solid var(--bd);border-radius:99px;padding:3px 8px;cursor:pointer;background:var(--bg);white-space:nowrap}#top .ver:hover{color:var(--tx);border-color:var(--ac)}
#about{width:min(560px,94vw)}#about .ab-head{display:flex;align-items:center;gap:14px;margin-bottom:10px}#about .ab-head .logo{width:72px;height:72px}#about .ab-ver{font:700 15px var(--font-mono);color:var(--ac2)}
#about table{width:100%;border-collapse:collapse;font-size:13px;margin:6px 0 10px}#about td{padding:6px 8px;border-bottom:1px solid var(--bd);vertical-align:top}#about td:first-child{color:var(--mu);white-space:nowrap;width:150px}#about td:last-child{word-break:break-all;font-family:var(--font-mono);font-size:12px}
#top .sp{flex:1}#top .tb2{background:none;border:1px solid transparent;color:var(--mu);white-space:nowrap;padding:5px 10px}#top .tb2:hover{color:var(--tx);border-color:var(--bd);background:var(--bg3);transform:none}
.verdict{border-radius:10px;padding:8px 12px;margin:0 0 8px;font-weight:600;font-size:13px;border:1px solid}.verdict.ok{color:var(--ok);border-color:color-mix(in srgb,var(--ok) 45%,transparent);background:color-mix(in srgb,var(--ok) 10%,transparent)}.verdict.part{color:var(--wa);border-color:color-mix(in srgb,var(--wa) 45%,transparent);background:color-mix(in srgb,var(--wa) 10%,transparent)}.verdict.bad{color:var(--er);border-color:color-mix(in srgb,var(--er) 45%,transparent);background:color-mix(in srgb,var(--er) 10%,transparent)}.verdict small{display:block;font-weight:400;color:var(--mu);margin-top:2px}#act button:hover{color:var(--tx);background:var(--bg3);transform:none}
#act button.on{color:#fff;background:linear-gradient(135deg,var(--ac),var(--ac2));box-shadow:0 4px 14px color-mix(in srgb,var(--ac) 38%,transparent)}
#act svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
#side{background:var(--bg2);border-right:1px solid var(--bd);overflow:auto;padding:14px}.v{display:none}.v.on{display:block;animation:in .2s ease}@keyframes in{from{opacity:0;transform:translateX(-5px)}to{opacity:1}}
.f,.d{padding:4px 9px;border-radius:7px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:flex;align-items:center;gap:5px}.f{cursor:pointer}.f:hover,.f.on{background:var(--bg3)}.f.on{box-shadow:inset 3px 0 var(--ac)}.d{color:var(--mu);font-size:12px;cursor:pointer}.d:hover{color:var(--tx);background:var(--bg3)}
.fname{flex:1;overflow:hidden;text-overflow:ellipsis}.fbtns{display:none;gap:2px}.f:hover .fbtns{display:flex}.fbtns button{padding:1px 5px;font-size:11px;border-radius:6px;line-height:1.2}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:7px;margin-top:10px}.sym{text-align:center;padding:7px 2px}.sym b{display:block;font-size:21px;font-weight:400;color:var(--o)}.sym span{font-size:11px;color:var(--mu)}
#dlg .card h3,#studio_view .card h3{font:600 14px var(--font-sans);color:var(--tx);margin-bottom:6px}.st-row{display:flex;align-items:center;gap:10px;padding:5px 0;border-bottom:1px dashed var(--bd);font-size:13px}.st-row:last-child{border-bottom:0}.st-row>span:first-child{width:150px;color:var(--mu);flex-shrink:0}.st-row>b{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.card{background:var(--bg3);border:1px solid var(--bd);border-radius:12px;padding:10px 12px;margin:10px 0}.card h3{margin:0 0 2px;font:600 13px var(--font-mono);color:var(--t)}.card pre{background:var(--bg);border-radius:8px;padding:7px 9px;margin:7px 0}
#mid{display:grid;grid-template-rows:auto auto minmax(0,1fr) var(--ph,clamp(240px,35vh,430px));min-width:0;position:relative}
#tabs{display:flex;background:var(--bg2);border-bottom:1px solid var(--bd);overflow-x:auto;min-height:38px;padding:5px 8px 0;gap:3px;align-items:center}
.tb{padding:6px 12px;color:var(--mu);cursor:pointer;white-space:nowrap;border-radius:10px 10px 0 0;font-size:13px}.tb:hover{background:var(--bg3)}.tb.on{background:var(--bg);color:var(--tx);box-shadow:inset 0 2px var(--ac)}.tb i{margin-left:8px;font-style:normal;opacity:.55}.tb i:hover{opacity:1;color:var(--er)}
#ro_bar{background:color-mix(in srgb,var(--wa) 16%,var(--bg2));border-bottom:1px solid color-mix(in srgb,var(--wa) 40%,transparent);padding:5px 14px;font-size:12px;color:var(--wa);display:flex;align-items:center;gap:8px}
#ro_bar[hidden]{display:none}
#edwrap{display:flex;min-height:0;background:var(--bg)}
#gut{background:var(--bg2);color:var(--mu);text-align:right;padding:12px 10px 40px;min-width:50px;overflow:hidden;font:var(--fs)/var(--lh) var(--font-mono);user-select:none}#gut div.e{color:var(--er);font-weight:700}#gut div.p{background:linear-gradient(90deg,var(--wa) 0 3px,transparent 3px)}#gut div.w{color:var(--wa)}
#ed{position:relative;flex:1;min-width:0}
#hl,#code,#lh{position:absolute;inset:0;margin:0}
#hl,#code{font:var(--fs)/var(--lh) var(--font-mono);font-variant-ligatures:none;letter-spacing:0;padding:12px 14px 40px;white-space:pre;word-break:normal;tab-size:2;border:0}
#hl{overflow:hidden;pointer-events:none;color:var(--tx)}#hl i{font-style:normal}
#code{resize:none;background:transparent;color:transparent;caret-color:var(--tx);overflow:auto;outline:0}#code::placeholder{color:var(--mu)}#code::selection{background:color-mix(in srgb,var(--ac) 38%,transparent)}
#lh{overflow:hidden;pointer-events:none}#lh .b{position:absolute;left:0;right:0;height:var(--lh);background:color-mix(in srgb,var(--er) 13%,transparent);border-left:3px solid var(--er)}#lh .b.w{background:color-mix(in srgb,var(--wa) 12%,transparent);border-color:var(--wa)}
.c{color:var(--c);font-style:italic!important}.s{color:var(--s)}.n{color:var(--n)}.m{color:var(--m)}.k{color:var(--k);font-weight:600}.t{color:var(--t)}.y{color:var(--y)}.o{color:var(--o)}
#wel{position:absolute;inset:0;background:var(--bg);display:flex;flex-direction:column;align-items:center;justify-content:flex-start;text-align:center;padding:20px;animation:in .3s ease;overflow:auto}#wel>:nth-child(2){margin-top:auto}#wel>:last-child{margin-bottom:auto}#wel[hidden]{display:none}
.logo{width:92px;height:92px;display:grid;place-items:center;filter:drop-shadow(0 12px 24px color-mix(in srgb,var(--ac) 42%,transparent))}.logo svg{width:100%;height:100%;display:block}
#wel h1{margin:14px 0 2px;font-size:28px;letter-spacing:-.02em;background:linear-gradient(90deg,var(--tx),var(--ac));-webkit-background-clip:text;background-clip:text;color:transparent}#wel p{color:var(--mu);margin:0 0 18px}
.wg{display:grid;grid-template-columns:repeat(2,minmax(150px,200px));gap:12px}.wg button{padding:13px;text-align:left;border-radius:14px;background:var(--bg2)}.wg b{display:block;font-size:19px}.wg small{color:var(--mu);display:block;margin-top:2px}
#panel{border-top:1px solid var(--bd);background:var(--bg2);display:flex;flex-direction:column;min-height:0;position:relative}
#ptabs{display:flex;gap:2px;padding:5px 10px;border-bottom:1px solid var(--bd);align-items:center;flex-wrap:wrap}#ptabs button{border:0;background:none;color:var(--mu);border-radius:8px}#ptabs button.on{color:var(--tx);background:var(--bg3);box-shadow:inset 0 -2px var(--ac)}#ptabs .pri{margin-left:6px;color:#fff;background:linear-gradient(135deg,var(--ac),var(--ac2))}
.pv{display:none;overflow:auto;padding:10px 14px;flex:1}.pv.on{display:block;animation:in .2s ease}
.pb{border-left:3px solid var(--mu);background:var(--bg3);border-radius:8px;padding:7px 11px;margin:7px 0;cursor:pointer}.pb:hover{filter:brightness(1.08)}.pb.error{border-color:var(--er)}.pb.warning{border-color:var(--wa)}.pb b.error{color:var(--er)}.pb b.warning{color:var(--wa)}
.tip{background:var(--bg);border-radius:8px;padding:6px 10px;margin-top:7px}
.gl{background:var(--bg3);border:1px solid var(--bd);border-radius:12px;padding:10px 12px;margin:8px 0}.gh{color:var(--t)}.gg{margin-top:8px;padding:9px 12px;border-radius:9px;background:linear-gradient(90deg,color-mix(in srgb,var(--ac) 22%,transparent),transparent);font:600 14px var(--font-mono)}.gg b{color:var(--ac2)}
.prev-box{background:var(--bg);border:1px dashed var(--bd);border-radius:9px;padding:7px 10px;margin-bottom:8px;font-size:12px;color:var(--mu)}.prev-box del{color:var(--er);opacity:.85}
#chat{background:var(--bg2);border-left:1px solid var(--bd);display:flex;flex-direction:column;min-height:0;padding:14px}
#msgs{flex:1;overflow:auto}.m.u,.m.a{margin:8px 0;padding:9px 12px;border-radius:14px;white-space:pre-wrap;word-break:break-word;color:var(--tx);font-style:normal;font-weight:400}.m.u{background:linear-gradient(135deg,var(--ac),var(--ac2));color:#fff;margin-left:30px;border-bottom-right-radius:4px}.m.a{background:var(--bg3);margin-right:12px;border-bottom-left-radius:4px}
.src-tag{margin-top:6px;font-size:11px;color:var(--mu);border-top:1px dashed var(--bd);padding-top:4px}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 8px}.chips button{font-size:12px;padding:3px 11px;border-radius:99px}
#ci{width:100%;height:66px;resize:none;background:var(--bg);border:1px solid var(--bd);border-radius:12px;padding:9px;outline:0;margin-top:6px}#ci:focus{border-color:var(--ac)}
#status{grid-column:1/-1;background:linear-gradient(90deg,var(--ac),var(--ac2));color:#fff;font-size:12px;display:flex;gap:10px;align-items:center;padding:0 12px;overflow:hidden;white-space:nowrap}#status>span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;flex-shrink:1}#status>#s_ml,#status>#s_rank,#status>span:last-child{flex-shrink:0}#status .sp{flex:1;min-width:8px}#status b{cursor:pointer;padding:0 3px}
#s_ml{cursor:pointer;padding:2px 9px;border-radius:99px;background:rgba(255,255,255,.16);font-weight:600;transition:.15s;white-space:nowrap}#s_ml:hover{background:rgba(255,255,255,.28)}#s_ml.off{opacity:.82;background:rgba(0,0,0,.22);font-weight:400}
dialog{background:var(--bg2);color:var(--tx);border:1px solid var(--bd);border-radius:18px;padding:20px;width:min(560px,94vw);box-shadow:0 24px 60px rgba(0,0,0,.45)}dialog::backdrop{background:rgba(5,6,15,.55);backdrop-filter:blur(4px)}dialog label{display:block;margin:10px 0;font-size:12px;color:var(--mu)}dialog label>*{margin-top:4px}
dialog{max-height:calc(100vh - 32px);overflow:auto}dialog.wide{width:min(840px,95vw);height:min(720px,calc(100vh - 32px));max-height:calc(100vh - 32px);flex-direction:column;overflow:hidden}dialog.wide[open]{display:flex}
.ctabs{display:flex;gap:4px;background:var(--bg);padding:4px;border-radius:12px;margin:8px 0 12px;flex-wrap:wrap}.ctabs button{flex:1;min-width:120px;border:0;background:none;color:var(--mu);border-radius:9px;padding:6px 10px;font-size:13px}.ctabs button.on{background:var(--bg3);color:var(--tx);font-weight:600;box-shadow:inset 0 -2px var(--ac)}
.cbody{overflow:auto;flex:1 1 auto;min-height:0;padding-right:4px}.cpanel{display:none}.cpanel.on{display:block}
.chk-item{display:flex;align-items:center;justify-content:space-between;gap:12px;background:var(--bg3);border:1px solid var(--bd);border-radius:12px;padding:10px 14px;margin:8px 0}
.badge-ok{color:var(--ok);font-weight:600;font-size:12px}.badge-wa{color:var(--wa);font-weight:600;font-size:12px}
#pal{padding:0;margin:12vh auto 0;width:min(580px,92vw);overflow:hidden}#pal input{border:0;border-bottom:1px solid var(--bd);border-radius:0;padding:15px 18px;font-size:15px}#pal input:focus{box-shadow:none}#pl{max-height:50vh;overflow:auto}.pi{display:flex;justify-content:space-between;gap:12px;padding:8px 18px;cursor:pointer}.pi.on,.pi:hover{background:var(--bg3)}
#toast{position:fixed;bottom:44px;left:50%;transform:translate(-50%,16px);background:var(--bg3);border:1px solid var(--ac);padding:8px 18px;border-radius:99px;opacity:0;pointer-events:none;transition:.25s;box-shadow:0 8px 24px rgba(0,0,0,.35);z-index:220;max-width:92vw;text-align:center}#toast.on{opacity:1;transform:translate(-50%,0)}
#toast a{color:var(--ac2);font-weight:700;margin-left:8px;cursor:pointer;text-decoration:underline}
#ac{position:absolute;z-index:5;min-width:330px;max-width:min(540px,92%);background:var(--bg2);border:1px solid var(--ac);border-radius:12px;box-shadow:0 14px 40px rgba(0,0,0,.45);overflow:hidden}#ac[hidden],#sh[hidden]{display:none}
#ac .ai{display:flex;gap:10px;align-items:baseline;padding:6px 12px;cursor:pointer;font:13px var(--font-mono)}#ac .ai.on{background:linear-gradient(90deg,color-mix(in srgb,var(--ac) 30%,transparent),transparent)}#ac .ai b{color:var(--t);font-weight:600}#ac .ai span{color:var(--mu);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}#ac .ai small{color:var(--ac2);font-size:10px;text-transform:uppercase}#ac .ax{padding:7px 12px;border-top:1px solid var(--bd);color:var(--mu);font:12px var(--font-sans)}
#sh{position:absolute;left:12px;right:12px;bottom:10px;background:color-mix(in srgb,var(--bg3) 92%,transparent);backdrop-filter:blur(6px);border:1px solid var(--bd);border-left:3px solid var(--ac);border-radius:10px;padding:7px 12px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;pointer-events:none}#sh b{color:var(--t)}#sh pre{background:var(--bg);padding:2px 8px;border-radius:6px;font-size:12px}#sh small{color:var(--mu)}
.sg{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}.sg button{font:12px var(--font-mono);border-radius:99px;border-color:var(--ac)}
::-webkit-scrollbar{width:10px;height:10px}::-webkit-scrollbar-thumb{background:var(--bd);border-radius:10px;border:2px solid transparent;background-clip:content-box}::-webkit-scrollbar-thumb:hover{background:var(--mu);border:2px solid transparent;background-clip:content-box}::-webkit-scrollbar-corner{background:transparent}
#cl{position:absolute;left:0;right:0;height:var(--lh);background:color-mix(in srgb,var(--tx) 5%,transparent);border-top:1px solid color-mix(in srgb,var(--tx) 5%,transparent);border-bottom:1px solid color-mix(in srgb,var(--tx) 5%,transparent);pointer-events:none}
.il{position:absolute;white-space:pre;font-family:var(--font-mono);font-style:italic;font-size:calc(var(--fs) - 1px);line-height:var(--lh);height:var(--lh);padding:0 10px;border-radius:6px}
.il.e{color:var(--er);background:color-mix(in srgb,var(--er) 13%,transparent)}.il.w{color:var(--wa);background:color-mix(in srgb,var(--wa) 12%,transparent)}.il.i{color:var(--ok);background:color-mix(in srgb,var(--ok) 11%,transparent)}
#rz{position:absolute;left:0;right:0;top:-3px;height:7px;cursor:row-resize;z-index:4}#rz:hover{background:var(--ac);opacity:.55}
#tabs{grid-row:1}#ro_bar{grid-row:2}#edwrap{grid-row:3}#panel{grid-row:4}
.sq{position:absolute;white-space:pre;color:transparent;font-family:var(--font-mono);font-size:var(--fs);line-height:var(--lh);height:var(--lh);text-decoration:underline wavy;text-decoration-thickness:1.5px;text-underline-offset:5px}.sq.e{text-decoration-color:var(--er)}.sq.w{text-decoration-color:var(--wa)}
.m.a.r{white-space:normal}.m .tx{white-space:pre-wrap;margin:4px 0}.m .cb{margin:8px 0;border:1px solid var(--bd);border-radius:10px;overflow:hidden;background:var(--bg)}.m .cb pre{padding:8px 10px;overflow-x:auto;white-space:pre}.m .cbar{display:flex;gap:6px;padding:5px 8px;border-top:1px solid var(--bd);background:var(--bg2)}.m .cbar button{font-size:12px;padding:2px 10px}
#wst{display:flex;gap:8px;flex-wrap:wrap;justify-content:center;margin-top:16px}.chip{font-size:12px;padding:3px 12px;border-radius:99px;border:1px solid var(--bd);color:var(--mu);cursor:pointer}.chip.ok{color:var(--ok);border-color:color-mix(in srgb,var(--ok) 50%,transparent)}
.kt{border-collapse:collapse;width:100%}.kt td{padding:5px 8px;border-bottom:1px solid var(--bd);font-size:13px}.kt td:first-child{white-space:nowrap}kbd{background:var(--bg3);border:1px solid var(--bd);border-radius:5px;padding:0 6px;font:12px var(--font-mono)}

button.pri,#act button.on,.m.u,#status,.nd.cur .ni,.nd.done .ni,.rt button.on{color:var(--onac,#fff)}.rt button.on{color:var(--tx)}
body,#side,#act,#chat,#panel,#tabs,#gut,#code,.card{transition:background-color .22s ease,border-color .22s ease}
#wel::before{content:"";position:absolute;inset:-20%;background:radial-gradient(400px 300px at 20% 30%,color-mix(in srgb,var(--ac) 20%,transparent),transparent 70%),radial-gradient(420px 300px at 80% 70%,color-mix(in srgb,var(--ac2) 18%,transparent),transparent 70%);pointer-events:none}#wel>*{position:relative}
.wgame{grid-column:1/-1;background:linear-gradient(135deg,color-mix(in srgb,var(--ac) 28%,var(--bg2)),var(--bg2))!important;border-color:var(--ac)!important}
#game{position:absolute;inset:0;z-index:20;overflow:auto;padding:20px 26px;background:radial-gradient(700px 360px at 10% 0,color-mix(in srgb,var(--ac) 16%,transparent),transparent 70%),radial-gradient(600px 300px at 100% 100%,color-mix(in srgb,var(--ac2) 14%,transparent),transparent 70%),var(--bg)}#game[hidden]{display:none}
#gm_h{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:16px}.gt{flex:1;min-width:150px}.gl2{font-size:23px;font-weight:700;letter-spacing:-.02em;background:linear-gradient(90deg,var(--tx),var(--ac2));-webkit-background-clip:text;background-clip:text;color:transparent}
.rk{display:flex;gap:12px;align-items:center;background:var(--bg2);border:1px solid var(--bd);border-radius:16px;padding:8px 14px}.rb{font-size:28px}.xb{height:8px;width:160px;background:var(--bg3);border-radius:9px;overflow:hidden;margin:3px 0}.xb i{display:block;height:100%;background:linear-gradient(90deg,var(--ac),var(--ac2));border-radius:9px;transition:width .5s}
.wd{background:var(--bg2);border:1px solid var(--bd);border-top:3px solid var(--wc);border-radius:18px;padding:14px 18px 18px;margin-bottom:16px;box-shadow:0 8px 24px rgba(0,0,0,.16)}.wh{display:flex;align-items:center;gap:12px;margin-bottom:12px}.we{font-size:28px}.wp{margin-left:auto;font-weight:700;color:var(--wc)}
.nodes{display:flex;gap:12px;flex-wrap:wrap}.nd{width:142px;display:flex;flex-direction:column;align-items:center;gap:4px;padding:11px 8px;border-radius:16px;background:var(--bg);border:2px solid var(--bd)}.nd:hover{transform:translateY(-2px);border-color:var(--wc)}
.ni{width:44px;height:44px;border-radius:50%;display:grid;place-items:center;font-size:19px;font-weight:700;background:var(--bg3)}.nt{font-size:12.5px;font-weight:600;text-align:center;line-height:1.25}.ns{font-size:11px;color:var(--mu)}
.nd.done .ni{background:var(--wc)}.nd.done .ns{color:#fbbf24;letter-spacing:2px}.nd.cur{border-color:var(--wc);animation:pulse 1.8s infinite}.nd.cur .ni{background:linear-gradient(135deg,var(--ac),var(--ac2))}.nd.lock{opacity:.52}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 color-mix(in srgb,var(--wc) 50%,transparent)}50%{box-shadow:0 0 0 9px transparent}}
.ms{max-width:780px;margin:0 auto}.bubble{display:flex;gap:12px;align-items:flex-start;background:var(--bg2);border:1px solid var(--bd);border-radius:16px;padding:12px 14px;margin:10px 0}.bubble .mas{font-size:32px;line-height:1}.bubble.big{font-size:15px}
pre.ex{background:var(--bg2);border:1px solid var(--bd);border-radius:12px;padding:10px 14px;margin:10px 0}pre.head{background:var(--bg2);border-radius:12px 12px 0 0;padding:10px 14px;border:1px solid var(--bd);border-bottom:0;margin-top:14px}
.slots{min-height:60px;border:2px dashed var(--bd);border-radius:0 0 12px 12px;padding:8px;background:var(--bg)}.slotph{padding:12px}
.bank{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.blk{background:var(--bg3);border:1px solid var(--bd);border-radius:10px;padding:4px 12px;cursor:pointer;transition:.15s}.blk:hover{border-color:var(--ac);transform:translateY(-1px)}.slots .blk{display:block;margin:4px 0}.blk.bad{border-color:var(--er);background:color-mix(in srgb,var(--er) 15%,var(--bg3))}.blk.good{border-color:var(--ok);background:color-mix(in srgb,var(--ok) 15%,var(--bg3))}
.q{margin:16px 0 8px}.opts{display:grid;gap:10px}.opt{text-align:left;padding:12px 16px;border-radius:14px;font-size:15px}.opt.ok{border-color:var(--ok);background:color-mix(in srgb,var(--ok) 18%,var(--bg3))}.opt.no{border-color:var(--er);animation:shake .35s}@keyframes shake{25%{transform:translateX(-6px)}75%{transform:translateX(6px)}}
.res{margin:10px 0;padding:10px 12px;border-radius:12px;font-weight:600}.res.ok{background:color-mix(in srgb,var(--ok) 16%,var(--bg3));color:var(--ok)}.res.no{background:color-mix(in srgb,var(--er) 14%,var(--bg3));color:var(--er)}
.lcard{background:var(--bg2);border:1px solid var(--bd);border-left:4px solid var(--ac);border-radius:14px;padding:14px 16px;margin:12px 0;font-family:var(--font-serif)}.lcard h4{margin:0 0 6px;font-size:15.5px;color:var(--t);font-family:var(--font-sans)}.lcard pre,.lcard code{font-family:var(--font-mono)}
.sym-tbl{width:100%;border-collapse:collapse;margin:8px 0;font-size:13px;font-family:var(--font-sans)}.sym-tbl td,.sym-tbl th{padding:6px 10px;border-bottom:1px solid var(--bd);text-align:left}.sym-tbl td:first-child{font:700 18px var(--font-mono);color:var(--o);text-align:center;width:44px}
.match-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:14px 0}.match-col{display:flex;flex-direction:column;gap:8px}
.mitem{padding:11px 14px;border-radius:12px;background:var(--bg2);border:2px solid var(--bd);text-align:left;transition:.15s;font-size:14px}.mitem:hover:not(:disabled){border-color:var(--ac);transform:translateY(-1px)}.mitem.sel{border-color:var(--ac);background:color-mix(in srgb,var(--ac) 20%,var(--bg3))}.mitem.done{border-color:var(--ok);background:color-mix(in srgb,var(--ok) 16%,var(--bg3));color:var(--ok);opacity:.85;cursor:default}.mitem.err{border-color:var(--er);background:color-mix(in srgb,var(--er) 18%,var(--bg3));animation:shake .35s}
.fill-box{background:var(--bg2);border:1px solid var(--bd);border-radius:14px;padding:14px 16px;margin:14px 0;font:15px/2 var(--font-mono);white-space:pre-wrap}
.blank{display:inline-block;min-width:74px;padding:1px 10px;margin:0 3px;border-radius:8px;border:2px dashed var(--bd);background:var(--bg);color:var(--mu);text-align:center;cursor:pointer;vertical-align:baseline;font-weight:600;transition:.15s}.blank.act{border-color:var(--ac);box-shadow:0 0 0 3px color-mix(in srgb,var(--ac) 24%,transparent)}.blank.filled{border-style:solid;border-color:var(--ac2);color:var(--tx);background:var(--bg3)}.blank.good{border-color:var(--ok);color:var(--ok);background:color-mix(in srgb,var(--ok) 15%,var(--bg3))}.blank.bad{border-color:var(--er);color:var(--er);background:color-mix(in srgb,var(--er) 15%,var(--bg3))}
.steps-list{margin:8px 0;padding-left:18px;font-size:13px}.steps-list li{margin:4px 0}
#chatbox{display:flex;flex-direction:column;flex:1;min-height:0}#chatbox[hidden],#mission[hidden]{display:none}#mission{flex:1;overflow:auto}.rt{display:flex;gap:4px;margin-bottom:10px;background:var(--bg);padding:4px;border-radius:12px}.rt button{flex:1;border:0;background:none;border-radius:9px;color:var(--mu)}.rt button.on{background:var(--bg3);box-shadow:inset 0 -2px var(--ac)}
.mc h3{margin:2px 0 4px;font-size:18px}.mw{font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.06em}.goalbox{background:linear-gradient(90deg,color-mix(in srgb,var(--ac) 20%,transparent),transparent);border-radius:10px;padding:8px 12px;margin:6px 0}.big{padding:10px 16px;font-size:15px;margin-top:8px;width:100%}.mc pre{margin:6px 0}.mc .hl{background:var(--bg3);border-radius:8px;padding:6px 10px;margin:4px 0}
.tag-ml{display:inline-block;font-size:11px;padding:1px 7px;border-radius:99px;background:color-mix(in srgb,var(--ac2) 22%,transparent);color:var(--ac2);border:1px solid color-mix(in srgb,var(--ac2) 45%,transparent);margin-left:6px;vertical-align:middle}
#win{position:fixed;inset:0;z-index:120;background:rgba(5,6,15,.6);backdrop-filter:blur(4px);display:grid;place-items:center}#win[hidden]{display:none}#cf{position:absolute;inset:0;pointer-events:none}.wc{position:relative;background:var(--bg2);border:1px solid var(--ac);border-radius:24px;padding:28px 40px;text-align:center;box-shadow:0 24px 80px rgba(0,0,0,.5);animation:pop .35s ease}@keyframes pop{from{transform:scale(.92);opacity:0}}.wbig{font-size:52px}.wst span{font-size:42px;color:var(--bd);display:inline-block;margin:0 4px}.wst span.on{color:#fbbf24}.wxp{font-size:18px;margin:8px 0 4px;font-weight:600}#s_rank{cursor:pointer;font-weight:600;white-space:nowrap}
table.stbl{width:100%;border-collapse:collapse;margin:8px 0;font-size:12.5px}table.stbl th,table.stbl td{padding:6px 8px;border-bottom:1px solid var(--bd);text-align:left}
code,pre,kbd,.mono{font-variant-ligatures:none}
#preflight{width:min(680px,94vw)}.pf-head{display:flex;align-items:center;gap:14px;margin-bottom:8px}.pf-head .logo{width:62px;height:62px}
.chk-item .ci-l{min-width:0;flex:1}.chk-item .ci-r{display:flex;gap:6px;align-items:center;flex-wrap:wrap;justify-content:flex-end}.badge-op{color:var(--mu);font-weight:600;font-size:12px}.chk-item{flex-wrap:wrap}
.bubble .mas{width:40px;height:40px;flex:0 0 40px;font-size:0}.bubble .mas svg{width:100%;height:100%;display:block}
.dsum{font-size:12px;color:var(--mu);margin:0 0 6px}.diff{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px}.dcol{background:var(--bg);border:1px solid var(--bd);border-radius:10px;padding:6px 8px;min-width:0}.dcol .h{margin:0 0 4px}
.dl{font:12.5px/1.55 var(--font-mono);white-space:pre-wrap;word-break:break-word;border-radius:5px;padding:0 5px}.dl.same{color:var(--mu)}.dl.del{color:var(--er);background:color-mix(in srgb,var(--er) 12%,transparent)}.dl.add{color:var(--ok);background:color-mix(in srgb,var(--ok) 12%,transparent)}
.st-head{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:6px}.st-head>div:first-child{flex:1;min-width:220px}.st-mode{margin:0!important;min-width:230px}.st-mode button{white-space:nowrap}
.st-2{display:grid;grid-template-columns:1fr 1fr;gap:10px}.mono{font-family:var(--font-mono)!important;font-size:12.5px}
.st-mi{display:flex;gap:8px;align-items:center;background:var(--bg);border:1px solid var(--bd);border-radius:9px;padding:5px 10px;margin:5px 0}.st-mi b{flex:1;font-weight:600}.st-mi button{padding:1px 8px;font-size:12px}
.sess-code{font:700 20px var(--font-mono);letter-spacing:.04em;color:var(--ac2);user-select:all}details.sv{background:var(--bg);border:1px solid var(--bd);border-radius:9px;padding:5px 10px;margin:5px 0}details.sv summary{cursor:pointer;font-size:12.5px}
.f.hid,.d.hid{opacity:.55}.d:hover .fbtns{display:flex}.d .fname{flex:1}
@media (max-width:900px){.diff,.st-2{grid-template-columns:1fr}#top .tb2 span,#top .brand b{display:none}}
@media (max-width:740px){#top .ver{display:none}#act button .al,#act .grp{display:none}#act button{width:42px;height:42px}#top{gap:6px;padding:0 6px}.modes button{padding:5px 9px}}
@media (max-width:520px){.modes button span{display:none}}
@media (max-width:1180px){body.proj .modes button span,body.proj #top .tb2 span{display:none}}
@media (max-width:900px){.projbar{padding:3px 4px 3px 8px;gap:3px}.projbar .pjl{display:none}.projbar button{padding:2px 6px}#pj_t{font-size:0}#pj_t::first-letter{font-size:14px}}
#chat_x{display:none;border:0;background:none;color:var(--mu);padding:0 8px;font-size:15px}
@media (max-width:1400px){#app{grid-template-columns:64px 240px minmax(0,1fr) 320px}#app.nochat{grid-template-columns:64px 240px minmax(0,1fr)}#app.noside{grid-template-columns:64px minmax(0,1fr) 320px}}
@media (max-width:1180px){#app,#app.nochat{grid-template-columns:60px 220px minmax(0,1fr)}#app.noside,#app.nochat.noside{grid-template-columns:60px minmax(0,1fr)}#chat{display:none}#app.forcechat #chat{display:flex;position:fixed;right:0;top:46px;bottom:28px;width:min(380px,90vw);z-index:60;box-shadow:-12px 0 36px rgba(0,0,0,.4)}#app.forcechat #chat_x{display:block}#s_ws,#s_pos{display:none}}
@media (max-width:740px){#app,#app.nochat,#app.noside,#app.nochat.noside{grid-template-columns:52px minmax(0,1fr)}#s_ai,#s_chk{display:none}.ctabs button{min-width:0;font-size:12px;padding:6px}#side{display:none}#app.forceside #side{display:block;position:fixed;left:52px;top:46px;bottom:28px;width:min(280px,78vw);z-index:60;box-shadow:12px 0 36px rgba(0,0,0,.4)}.match-grid{grid-template-columns:1fr}}
/* ===== Sala de Aula 5.0 ===== */
.sala{position:fixed;top:46px;left:0;right:0;bottom:28px;z-index:40;display:grid;grid-template-columns:236px minmax(0,1fr);background:var(--bg);color:var(--tx)}
.sala[hidden]{display:none}
.sl-nav{display:flex;flex-direction:column;gap:14px;padding:18px 14px;background:linear-gradient(180deg,color-mix(in srgb,var(--ac) 10%,var(--bg2)),var(--bg2) 55%);border-right:1px solid var(--bd);min-height:0;overflow:auto}
.sl-brand{display:flex;gap:10px;align-items:center}.sl-brand b{display:block;font-size:16px}.sl-brand small{color:var(--mu);font-size:11.5px}
.sl-logo{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;font-size:22px;background:linear-gradient(135deg,var(--ac),var(--ac2));box-shadow:0 6px 18px color-mix(in srgb,var(--ac) 40%,transparent)}
.sl-role{display:grid;grid-template-columns:1fr 1fr;gap:4px;background:var(--bg);border:1px solid var(--bd);border-radius:12px;padding:4px}
.sl-role button{border:0;background:none;color:var(--mu);border-radius:9px;padding:7px 4px;font-weight:600;font-size:12.5px;cursor:pointer}
.sl-role button.on{background:var(--ac);color:var(--onac,#fff);box-shadow:0 2px 10px color-mix(in srgb,var(--ac) 45%,transparent)}
#sl_menu{display:flex;flex-direction:column;gap:3px}
#sl_menu button{display:flex;align-items:center;gap:10px;border:0;background:none;color:var(--tx);text-align:left;padding:10px 12px;border-radius:10px;font-size:14px;cursor:pointer;position:relative}
#sl_menu button:hover{background:var(--bg3)}#sl_menu button.on{background:color-mix(in srgb,var(--ac) 20%,var(--bg3));font-weight:700}
#sl_menu .mi{font-size:17px;width:22px;text-align:center}
.live-dot{margin-left:auto;width:9px;height:9px;border-radius:50%;background:#ff4d6d;box-shadow:0 0 0 0 #ff4d6d88;animation:livep 1.6s infinite}
@keyframes livep{0%{box-shadow:0 0 0 0 #ff4d6d88}70%{box-shadow:0 0 0 8px #ff4d6d00}100%{box-shadow:0 0 0 0 #ff4d6d00}}
.sl-foot{margin-top:auto}.sl-foot button{width:100%}
.sl-main{position:relative;overflow:auto;padding:26px 32px 40px;min-width:0}
.sala .eyebrow{text-transform:uppercase;letter-spacing:.12em;font-size:11px;font-weight:700;color:var(--ac2)}
.sala h1{font-size:28px;margin:2px 0 6px;letter-spacing:-.02em;line-height:1.15}.sala h2{font-size:17px;margin:0 0 10px}.sala h3{margin:0 0 10px;font-size:15px}
.hero{padding:22px 24px;border-radius:18px;margin-bottom:18px;background:radial-gradient(120% 140% at 0% 0%,color-mix(in srgb,var(--ac) 26%,transparent),transparent 60%),radial-gradient(90% 120% at 100% 0%,color-mix(in srgb,var(--ac2) 18%,transparent),transparent 60%),var(--bg2);border:1px solid var(--bd)}
.hero p{color:var(--mu);margin:0;max-width:720px;line-height:1.5}.hero.slim{padding:16px 22px}.hero.slim h1{font-size:23px}
.step{display:flex;gap:16px;margin:0 0 16px;padding:18px 20px;border:1px solid var(--bd);border-radius:16px;background:var(--bg2)}
.sn{flex:none;width:32px;height:32px;border-radius:50%;display:grid;place-items:center;font-weight:800;background:color-mix(in srgb,var(--ac) 25%,var(--bg3));color:var(--tx);border:1px solid var(--ac)}
.sb{flex:1;min-width:0}
.sala .card{background:var(--bg2);border:1px solid var(--bd);border-radius:16px;padding:16px 18px;margin:0 0 14px}
.sala input,.sala select,.sala textarea.fld{background:var(--bg);border:1px solid var(--bd);border-radius:10px;color:var(--tx);padding:9px 12px;font-size:14px}
.sala input:focus,.sala textarea:focus,.sala select:focus{outline:2px solid color-mix(in srgb,var(--ac) 60%,transparent);border-color:var(--ac)}
.sala button.bb{padding:10px 18px;font-size:14.5px;border-radius:12px;width:auto}.sala .sa-side button.bb,.sa-main button.bb{width:100%}#lv_sort{width:auto;min-width:240px}
.sala button.huge{padding:14px 28px;font-size:17px;border-radius:14px;margin:6px 0 4px;box-shadow:0 8px 24px color-mix(in srgb,var(--ac) 35%,transparent)}
.sala button.danger{color:var(--er);border-color:color-mix(in srgb,var(--er) 45%,var(--bd))}
.sala button.link{background:none;border:0;color:var(--ac2);padding:8px 0;cursor:pointer;text-decoration:underline;text-underline-offset:3px}
.seg{display:inline-flex;gap:3px;background:var(--bg);border:1px solid var(--bd);border-radius:11px;padding:3px;margin-top:8px}
.seg button{border:0;background:none;color:var(--mu);padding:6px 12px;border-radius:8px;cursor:pointer;font-weight:600}.seg button.on{background:var(--bg3);color:var(--tx);box-shadow:inset 0 0 0 1px var(--ac)}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.chip{display:inline-flex;align-items:center;gap:6px;background:var(--bg);border:1px solid var(--bd);border-radius:99px;padding:4px 10px;font-size:12.5px;color:var(--tx)}
.rec{width:8px;height:8px;border-radius:50%;background:#ff4d6d;animation:livep 1.6s infinite}
.tcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px}
.tcard{display:flex;flex-direction:column;align-items:flex-start;gap:3px;text-align:left;padding:14px;border-radius:14px;border:1px solid var(--bd);background:var(--bg);color:var(--tx);cursor:pointer;transition:.15s;min-height:96px}
.tcard:hover{transform:translateY(-2px);border-color:var(--ac)}.tcard.on{border-color:var(--ac);box-shadow:0 0 0 2px var(--ac),0 8px 22px color-mix(in srgb,var(--ac) 25%,transparent);background:color-mix(in srgb,var(--ac) 10%,var(--bg))}
.tcard .te,.trc .te,.sa-tr .te{font-size:24px}.tcard small{color:var(--mu);font-size:12px;line-height:1.35}
.sess-switch{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:12px}.sess-switch button.on{border-color:var(--ac);background:color-mix(in srgb,var(--ac) 18%,var(--bg2))}
/* painel ao vivo */
.lv-head{display:flex;gap:16px;align-items:flex-end;flex-wrap:wrap;margin-bottom:14px}.lv-title{flex:1;min-width:240px}
.lv-act{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.menu-wrap{position:relative}.menu{position:absolute;right:0;top:calc(100% + 6px);z-index:5;min-width:250px;background:var(--bg2);border:1px solid var(--bd);border-radius:12px;padding:6px;box-shadow:0 14px 40px rgba(0,0,0,.4);display:flex;flex-direction:column}
.menu[hidden]{display:none}.menu button{border:0;background:none;text-align:left;padding:9px 10px;border-radius:8px;color:var(--tx);cursor:pointer}.menu button:hover{background:var(--bg3)}.menu hr{border:0;border-top:1px solid var(--bd);margin:4px 0}
.join-strip{display:flex;gap:12px;align-items:stretch;flex-wrap:wrap;margin-bottom:14px;padding:12px 14px;border-radius:14px;border:1px dashed color-mix(in srgb,var(--ac) 55%,var(--bd));background:color-mix(in srgb,var(--ac) 7%,var(--bg2))}
.js-step{flex:1;min-width:240px;color:var(--mu);font-size:13px;line-height:1.5}.js-step>b:first-child{display:block;color:var(--tx);font-size:13.5px}
.js-code,.js-addr{display:flex;align-items:center;gap:8px;background:var(--bg);border:1px solid var(--bd);border-radius:12px;padding:6px 8px 6px 12px}
.js-code small,.js-addr small{color:var(--mu);font-size:10.5px;text-transform:uppercase;letter-spacing:.08em}
.js-code span{font:800 22px var(--font-mono);letter-spacing:.08em;color:var(--ac2)}.js-addr span{font:600 14px var(--font-mono)}
.js-code button,.js-addr button{padding:3px 8px}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(120px,1fr)) minmax(200px,1.6fr);gap:10px;margin-bottom:14px}
.kpi{background:var(--bg2);border:1px solid var(--bd);border-radius:14px;padding:12px 14px;transition:.2s}
.kv{font-size:24px;font-weight:800;letter-spacing:-.02em}.kv small{font-size:14px;color:var(--mu);font-weight:600}.kt{color:var(--mu);font-size:12px;margin-top:2px}
.kpi.hot{border-color:#ff5c8a;background:color-mix(in srgb,#ff5c8a 14%,var(--bg2))}.kpi.warn{border-color:var(--er);background:color-mix(in srgb,var(--er) 10%,var(--bg2))}.kpi.amber{border-color:var(--wa);background:color-mix(in srgb,var(--wa) 9%,var(--bg2))}
.kpi.pulse{animation:kpulse 1.4s infinite}@keyframes kpulse{50%{box-shadow:0 0 0 4px color-mix(in srgb,#ff5c8a 35%,transparent)}}
.bar{height:7px;border-radius:99px;background:var(--bg3);overflow:hidden;margin-top:7px}.bar i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--ac),var(--ac2));transition:width .5s}
.lv-tools{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px}.lv-tools .seg{margin:0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.sc{--c:var(--ok);position:relative;background:var(--bg2);border:1px solid var(--bd);border-left:4px solid var(--c);border-radius:14px;padding:12px 14px;cursor:pointer;transition:transform .15s,box-shadow .15s;display:flex;flex-direction:column;gap:8px}
.sc:hover{transform:translateY(-2px);box-shadow:0 10px 26px rgba(0,0,0,.28)}.sc.sel{box-shadow:0 0 0 2px var(--ac)}
.sc.s-ajuda{--c:#ff5c8a;background:color-mix(in srgb,#ff5c8a 9%,var(--bg2));animation:helpg 1.8s infinite}@keyframes helpg{50%{box-shadow:0 0 0 3px color-mix(in srgb,#ff5c8a 40%,transparent)}}
.sc.s-dificuldade{--c:var(--er)}.sc.s-parado,.sc.s-fora{--c:var(--wa)}.sc.s-offline{--c:#6b7280;opacity:.62}.sc.s-concluiu{--c:#fbbf24}.sc.s-pacote{--c:#60a5fa}
.sc-top{display:flex;gap:10px;align-items:center}.sc-n{flex:1;min-width:0}.sc-n b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sc-n small{display:block;color:var(--mu);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pill{flex:none;font-size:11.5px;font-weight:700;padding:3px 9px;border-radius:99px;background:color-mix(in srgb,var(--c,var(--ok)) 18%,var(--bg));color:var(--tx);border:1px solid color-mix(in srgb,var(--c,var(--ok)) 55%,transparent);white-space:nowrap}
.pill.s-ajuda{--c:#ff5c8a}.pill.s-dificuldade{--c:var(--er)}.pill.s-parado,.pill.s-fora{--c:var(--wa)}.pill.s-offline{--c:#6b7280}.pill.s-concluiu{--c:#fbbf24}.pill.s-pacote{--c:#60a5fa}
.av{flex:none;width:36px;height:36px;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:13px;color:#fff;background:linear-gradient(135deg,hsl(var(--h) 70% 55%),hsl(calc(var(--h) + 40) 65% 45%));text-shadow:0 1px 2px rgba(0,0,0,.3)}
.av.big{width:56px;height:56px;font-size:19px}
.sc-prog{display:flex;align-items:center;gap:8px}.sc-prog .bar{flex:1;margin:0;min-width:40px}.sc-prog small{color:var(--mu);font-size:12px}
.sc-meta{display:flex;flex-wrap:wrap;gap:5px}.sc-meta span{font-size:11.5px;background:var(--bg);border:1px solid var(--bd);border-radius:7px;padding:2px 7px;color:var(--mu)}
.sc-err{font:12px var(--font-mono);color:var(--er);background:color-mix(in srgb,var(--er) 8%,var(--bg));border-radius:8px;padding:5px 8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sc-help{display:flex;align-items:center;gap:8px;justify-content:space-between;font-size:12.5px;font-style:italic;color:var(--tx)}.sc-help button{font-style:normal;flex:none}
.empty{text-align:center;padding:48px 20px;border:1px dashed var(--bd);border-radius:18px;background:var(--bg2)}.empty.small{padding:24px}
.em-i{font-size:52px;margin-bottom:6px}.empty p{color:var(--mu);max-width:540px;margin:6px auto 16px;line-height:1.5}
.mapa{overflow:auto;background:var(--bg2);border:1px solid var(--bd);border-radius:14px;padding:6px}
.mapa table{border-collapse:separate;border-spacing:0;width:100%;font-size:13px}
.mapa th{position:sticky;top:0;background:var(--bg2);font-weight:600;color:var(--mu);padding:6px;text-align:center;vertical-align:bottom}.mapa th span{display:block;color:var(--tx);font-weight:800}.mapa th small{font-size:10.5px}
.mapa th:first-child{text-align:left}.mapa td{padding:5px 6px;border-top:1px solid var(--bd);text-align:center}.mapa tr[data-sid]{cursor:pointer}.mapa tr[data-sid]:hover td{background:var(--bg3)}
.mp-n{display:flex;align-items:center;gap:8px;white-space:nowrap;text-align:left}.mp-n .av{width:26px;height:26px;font-size:10px}.mp-w{text-align:left!important;color:var(--mu);font-size:12px;white-space:nowrap}
.sdot{width:9px;height:9px;border-radius:50%;background:var(--ok)}.sdot.s-ajuda{background:#ff5c8a}.sdot.s-dificuldade{background:var(--er)}.sdot.s-parado,.sdot.s-fora{background:var(--wa)}.sdot.s-offline{background:#6b7280}.sdot.s-concluiu{background:#fbbf24}
.cell{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:8px;background:var(--bg3);font-weight:800;font-size:13px}
.cell.ok{background:color-mix(in srgb,var(--ok) 30%,var(--bg3));color:var(--ok)}.cell.now{background:color-mix(in srgb,var(--ac) 30%,var(--bg3));color:var(--ac2);box-shadow:inset 0 0 0 1px var(--ac)}.cell.bad{background:color-mix(in srgb,var(--er) 30%,var(--bg3));color:var(--er);box-shadow:inset 0 0 0 1px var(--er)}
.legend{display:flex;gap:8px;align-items:center;color:var(--mu);font-size:12px;padding:8px 6px 2px}.legend .cell{width:20px;height:20px;font-size:11px}
.timeline{background:var(--bg2);border:1px solid var(--bd);border-radius:14px;padding:6px 10px}
.tl-row{display:flex;align-items:center;gap:10px;padding:7px 4px;border-bottom:1px solid var(--bd);cursor:pointer;font-size:13px}.tl-row:last-child{border:0}.tl-row .av{width:24px;height:24px;font-size:9.5px}
.tl-at{font:12px var(--font-mono);color:var(--mu);width:62px}.tl-x{color:var(--mu);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.drawer{position:fixed;top:46px;right:0;bottom:28px;width:min(400px,92vw);z-index:45;background:var(--bg2);border-left:1px solid var(--bd);box-shadow:-18px 0 40px rgba(0,0,0,.35);padding:20px;overflow:auto;animation:drin .2s}
.drawer[hidden]{display:none}@keyframes drin{from{transform:translateX(30px);opacity:0}}
.dr-x{position:absolute;top:12px;right:12px}.dr-h{display:flex;gap:12px;align-items:center;margin-bottom:12px}.dr-h h2{margin:0 0 4px}
.dr-where{background:var(--bg);border:1px solid var(--bd);border-radius:12px;padding:10px 12px;margin-bottom:12px}.dr-where small{display:block;color:var(--mu);font:12px var(--font-mono);margin-top:3px}
.dgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-bottom:12px}.dbx{background:var(--bg);border:1px solid var(--bd);border-radius:10px;padding:7px 6px;text-align:center}
.dbx b{display:block;font-size:15px}.dbx small{color:var(--mu);font-size:10.5px;line-height:1.2;display:block}
.dr-err{font:12px var(--font-mono);color:var(--er);background:var(--bg);border-radius:10px;padding:8px 10px;white-space:pre-wrap;margin:4px 0 12px}
.dr-help{font-style:italic;background:color-mix(in srgb,#ff5c8a 10%,var(--bg));border-radius:10px;padding:8px 10px;margin-bottom:12px}
.dr-act{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:14px}.dr-ev div{font-size:12.5px;padding:5px 0;border-bottom:1px solid var(--bd)}.dr-ev span{font:11.5px var(--font-mono);color:var(--mu);margin-right:8px}
.sala .h{font-size:11.5px;text-transform:uppercase;letter-spacing:.08em;color:var(--mu);font-weight:700;margin:4px 0 6px}
dialog.sala-modal{max-width:560px;width:92vw;border-radius:18px}.tpl{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 10px}.tpl button{font-size:12.5px;border-radius:99px;padding:5px 11px}
dialog.sala-modal textarea{width:100%;box-sizing:border-box}
/* telão de entrada */
.pj-join{position:fixed;inset:0;z-index:300;display:grid;place-items:center;background:radial-gradient(80% 80% at 20% 10%,color-mix(in srgb,var(--ac) 40%,transparent),transparent 60%),radial-gradient(70% 70% at 90% 90%,color-mix(in srgb,var(--ac2) 30%,transparent),transparent 60%),var(--bg);color:var(--tx);overflow:auto;padding:30px}
.pj-x{position:fixed;top:16px;right:16px}.pj-in{text-align:center;max-width:1100px}
.pj-eb{text-transform:uppercase;letter-spacing:.2em;color:var(--ac2);font-weight:800;font-size:clamp(13px,1.6vw,20px)}
.pj-join h1{font-size:clamp(30px,5vw,64px);margin:6px 0 22px;letter-spacing:-.03em;line-height:1.05}
.pj-steps{display:flex;justify-content:center;gap:clamp(10px,2vw,28px);flex-wrap:wrap;font-size:clamp(14px,1.7vw,22px);color:var(--mu)}
.pj-steps div{display:flex;align-items:center;gap:10px}.pj-steps b{color:var(--tx)}.pj-steps span{display:grid;place-items:center;width:1.8em;height:1.8em;border-radius:50%;background:var(--ac);color:var(--onac,#fff);font-weight:800}
.pj-code{font:900 clamp(34px,7.4vw,124px)/1.1 var(--font-mono);letter-spacing:.06em;white-space:nowrap;margin:clamp(16px,3vw,34px) 0 8px;background:linear-gradient(90deg,var(--tx),var(--ac2));-webkit-background-clip:text;background-clip:text;color:transparent;user-select:all}
.pj-addr{color:var(--mu);font-size:clamp(13px,1.4vw,18px)}.pj-addr b{font-family:var(--font-mono);color:var(--tx)}
.pj-who{margin-top:clamp(18px,3vw,36px)}.pj-n{font-size:clamp(16px,2vw,26px);font-weight:700;margin-bottom:12px}
.pj-chips{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}.pj-chips span{display:inline-flex;align-items:center;gap:8px;background:var(--bg2);border:1px solid var(--bd);border-radius:99px;padding:5px 14px 5px 5px;font-size:clamp(13px,1.4vw,18px);animation:popin .35s}
.pj-chips .av{width:30px;height:30px;font-size:11px}@keyframes popin{from{transform:scale(.6);opacity:0}}
/* trilhas */
.tr-layout{display:grid;grid-template-columns:260px minmax(0,1fr);gap:16px;align-items:start}
.tr-list{display:flex;flex-direction:column;gap:6px;position:sticky;top:0}.tr-list>.pri{margin-bottom:6px}
.trc{display:flex;gap:10px;align-items:center;text-align:left;padding:10px 12px;border-radius:12px;border:1px solid var(--bd);background:var(--bg2);color:var(--tx);cursor:pointer;width:100%}
.trc b{display:block;font-size:13.5px}.trc small{color:var(--mu);font-size:11.5px}.trc.on{border-color:var(--ac);background:color-mix(in srgb,var(--ac) 14%,var(--bg2))}
details.imp{margin-top:8px;background:var(--bg2);border:1px solid var(--bd);border-radius:12px;padding:8px 12px}details.imp textarea{width:100%;box-sizing:border-box;margin:6px 0}
.sala input.emo{width:58px;text-align:center;font-size:20px;flex:none}.tr-edit #tr_desc{width:100%;box-sizing:border-box;margin-top:8px}
.st-mi{display:flex;gap:8px;align-items:center;background:var(--bg);border:1px solid var(--bd);border-radius:10px;padding:6px 10px;margin:5px 0}.st-mi.on{border-color:var(--ac)}.st-mi b{flex:1;font-weight:600}
.mnum{width:22px;height:22px;border-radius:50%;display:grid;place-items:center;background:var(--bg3);font-size:11.5px;font-weight:800}
.tr-save{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.ms-form textarea{width:100%;box-sizing:border-box}
.hist{display:flex;flex-direction:column;gap:8px;margin-bottom:16px}details.hcard{background:var(--bg2);border:1px solid var(--bd);border-radius:14px;padding:10px 14px}
details.hcard summary{display:flex;gap:12px;align-items:center;cursor:pointer;list-style:none}details.hcard summary::-webkit-details-marker{display:none}
.hc-i{font-size:22px}details.hcard b{display:block}details.hcard small{color:var(--mu)}
/* aluno */
.found{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
.fcard{display:flex;gap:12px;align-items:center;text-align:left;padding:14px;border-radius:14px;border:1px solid var(--bd);background:var(--bg);color:var(--tx);cursor:pointer;transition:.15s}
.fcard:hover{border-color:var(--ac)}.fcard.on{border-color:var(--ac);box-shadow:0 0 0 2px var(--ac);background:color-mix(in srgb,var(--ac) 10%,var(--bg))}
.fc-i{font-size:28px}.fcard b{display:block;font-size:15px}.fcard small{color:var(--mu);font-size:12px}.fc-ok{margin-left:auto;opacity:0;font-weight:800;color:var(--ac2)}.fcard.on .fc-ok{opacity:1}
.found-empty{color:var(--mu);background:var(--bg);border:1px dashed var(--bd);border-radius:12px;padding:14px;font-size:13px}
.scan{font-size:12px;color:var(--mu);font-weight:500;margin-left:6px}.spin{display:inline-block;width:10px;height:10px;border:2px solid var(--ac);border-right-color:transparent;border-radius:50%;animation:sp .8s linear infinite;vertical-align:-1px}@keyframes sp{to{transform:rotate(360deg)}}
.sala input.codein{font:800 26px var(--font-mono);letter-spacing:.1em;text-transform:uppercase;text-align:center}.join-card{max-width:520px;margin:0 auto;display:flex;flex-direction:column;gap:14px;padding:26px;border-radius:20px;background:var(--bg2);border:1px solid var(--bd);box-shadow:0 18px 50px rgba(0,0,0,.25)}.join-card label{display:flex;flex-direction:column;gap:6px;font-weight:600;font-size:13px;color:var(--mu)}.join-card input{width:100%;box-sizing:border-box}.join-card .huge{align-self:stretch}.join-st{min-height:20px;text-align:center;color:var(--mu);font-size:13.5px}.nc{padding:9px 12px;border-radius:10px;border:1px solid var(--bd);margin:6px 0;background:var(--bg)}.nc b{display:block}.nc small{color:var(--mu)}.nc.ok{border-color:color-mix(in srgb,var(--ok) 50%,var(--bd))}.nc.bad{border-color:var(--er);background:color-mix(in srgb,var(--er) 8%,var(--bg))}
.privacy{font-size:12px;color:var(--mu);background:var(--bg);border:1px solid var(--bd);border-radius:12px;padding:10px 12px;line-height:1.5;margin-top:12px}
.sa-grid{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(260px,1fr);gap:14px}.sa-side textarea{width:100%;box-sizing:border-box;margin-bottom:8px}
.sa-tr{display:flex;gap:12px;align-items:center;margin-bottom:10px}.sa-tr>div{flex:1}.sa-tr small{color:var(--mu)}
.sa-ms{list-style:none;padding:0;margin:0 0 12px}.sa-ms li{display:flex;gap:10px;align-items:center;padding:7px 4px;border-bottom:1px solid var(--bd);color:var(--mu)}
.sa-ms li span{width:24px;height:24px;border-radius:50%;display:grid;place-items:center;background:var(--bg3);font-size:12px;font-weight:800}
.sa-ms li.ok{color:var(--tx)}.sa-ms li.ok span{background:color-mix(in srgb,var(--ok) 30%,var(--bg3));color:var(--ok)}.sa-ms li.now{color:var(--tx);font-weight:700}.sa-ms li.now span{background:var(--ac);color:var(--onac,#fff)}.sa-ms em{color:var(--ac2);font-style:normal;font-weight:600;font-size:12px}
.msgi{background:var(--bg);border:1px solid var(--bd);border-radius:10px;padding:8px 10px;margin-bottom:6px;font-size:13.5px}.msgi small{display:block;color:var(--mu);font-size:11px}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;vertical-align:1px}.dot.on{background:var(--ok);box-shadow:0 0 0 3px color-mix(in srgb,var(--ok) 25%,transparent)}.dot.off{background:var(--wa)}
/* faixa da aula no topo (aluno) e recados */
#class_pill{display:flex;align-items:center;gap:8px;padding:3px 4px 3px 12px;border-radius:99px;border:1px solid color-mix(in srgb,var(--ac) 60%,var(--bd));background:color-mix(in srgb,var(--ac) 14%,var(--bg));cursor:pointer;white-space:nowrap;max-width:320px;font-size:13px}
#class_pill[hidden]{display:none}.cp-t{overflow:hidden;text-overflow:ellipsis;font-weight:600}
#class_pill button{border-radius:99px;padding:3px 10px;font-size:12.5px}#class_pill button.on{background:#ff5c8a;border-color:#ff5c8a;color:#fff;animation:kpulse 1.4s infinite}
#class_msg{position:fixed;top:58px;left:50%;transform:translate(-50%,-20px);z-index:260;display:flex;gap:12px;align-items:center;min-width:320px;max-width:min(640px,92vw);padding:12px 14px;border-radius:16px;background:var(--bg2);border:1px solid var(--ac);box-shadow:0 18px 50px rgba(0,0,0,.45);opacity:0;pointer-events:none;transition:.3s}
#class_msg.show{opacity:1;transform:translate(-50%,0);pointer-events:auto}.cm-i{font-size:26px}.cm-t{flex:1;font-size:15px}.cm-t small{color:var(--ac2);font-weight:700;font-size:11.5px}
@media (max-width:1100px){.kpis{grid-template-columns:repeat(2,1fr)}.kpi.wide{grid-column:1/-1}.tr-layout,.sa-grid{grid-template-columns:1fr}.tr-list{position:static}}
@media (max-width:820px){.sala{grid-template-columns:1fr;grid-template-rows:auto minmax(0,1fr)}.sl-nav{flex-direction:row;flex-wrap:wrap;align-items:center;padding:10px;gap:8px}.sl-brand small,.sl-foot{display:none}#sl_menu{flex-direction:row;flex-wrap:wrap}.sl-main{padding:16px}.step{flex-direction:column}.dgrid{grid-template-columns:repeat(2,1fr)}#class_pill .cp-t{max-width:90px}#class_pill button span{display:none}}
body.proj .sala{font-size:16px}body.proj .sc-n b{font-size:17px}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;transition-duration:.01ms!important}}
</style></head><body>
<div id="app">
<header id="top">
  <div class="brand" title="QED Studio"><span class="bl">__OWL_TOP__</span><b>QED Studio</b></div>
  <span class="ver" id="app_ver" title="Sobre o QED Studio (versão, Lean, Mathlib e pastas)">v__APP_VERSION__</span>
  <nav class="modes" aria-label="Áreas do QED Studio">
    <button id="mode_ed" class="on" data-mode="editor" title="Editor de provas">✏️ <span>Editor</span></button>
    <button id="gmb" data-mode="aventura" title="Aventura Lean: aprenda jogando">🎮 <span>Aventura</span></button>
    <button id="stub" data-mode="estudio" title="Sala de Aula: professor acompanha a turma ao vivo; aluno entra na aula">🎓 <span>Sala</span></button>
  </nav>
  <span id="class_pill" hidden role="button" tabindex="0"></span>
  <span class="sp"></span>
  <span id="proj_bar" class="projbar" hidden title="Modo Projetor: fonte grande e alto contraste para telão">📽<span class="pjl"> Projetor</span> <button id="pj_m" title="Diminuir fonte (Ctrl −)">A−</button><b id="pj_v">22px</b><button id="pj_p" title="Aumentar fonte (Ctrl +)">A+</button><button id="pj_t" title="Alternar tema claro (projetores costumam “lavar” temas escuros)">☀ Claro</button><button id="pj_x" title="Sair do Modo Projetor (Alt+P)">✕ Sair</button></span>
  <button id="pbt" class="tb2" title="Paleta de comandos (Ctrl+K)">⌘ <span>Comandos</span></button>
  <button id="preb" class="tb2" title="Check-up do ambiente">🩺 <span>Check-up</span></button>
  <button id="cfg" class="tb2" title="Configurações">⚙ <span>Configurações</span></button>
</header>
<nav id="act" aria-label="Ferramentas">
  <span class="grp">Explorar</span>
  <button data-v="files" class="on" title="Arquivos do workspace"><svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg><span class="al">Arquivos</span></button>
  <button data-v="sym" title="Símbolos (digite \forall + espaço → ∀)"><b style="font-size:19px;line-height:1">∀</b><span class="al">Símbolos</span></button>
  <button data-v="tat" title="Táticas"><svg viewBox="0 0 24 24"><path d="M13 2 4 14h7l-1 8 9-12h-7z"/></svg><span class="al">Táticas</span></button>
  <button data-v="ex" title="Exemplos para aprender"><svg viewBox="0 0 24 24"><path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 19a2 2 0 0 1 2-2h13"/></svg><span class="al">Exemplos</span></button>
  <span class="sep"></span><span class="grp">Painéis</span>
  <button id="tg" title="Mostrar/ocultar o painel de IA e Missão"><svg viewBox="0 0 24 24"><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z"/></svg><span class="al">IA</span></button>
  <button id="prjb" title="Modo Projetor (fonte grande para telão)">📽<span class="al">Projetor</span></button>
  <button id="thb" title="Trocar tema">🎨<span class="al">Tema</span></button>
  <i style="flex:1"></i>
  <button id="qt" title="Encerrar o QED Studio">⏻<span class="al">Sair</span></button>
</nav>
<aside id="side">
  <div class="v on" id="v_files">
    <div class="h">Arquivos do Workspace</div>
    <div class="row"><input id="nf" placeholder="novo.lean"><button id="nfb" title="Criar arquivo">＋</button><button id="ndb" title="Nova pasta">📁+</button><button id="impb" title="Importar .lean/.md/.json">📥</button><input type="file" id="impf" multiple accept=".lean,.md,.json,.txt" hidden></div>
    <div class="row" style="margin-top:2px"><label class="hint" style="display:flex;align-items:center;gap:5px;cursor:pointer"><input type="checkbox" id="show_hid" style="width:auto"> mostrar ocultos</label></div>
    <div id="tree"></div>
    <div class="h" style="margin-top:16px">Estrutura do arquivo</div>
    <div id="outline"></div>
  </div>
  <div class="v" id="v_sym"><div class="h">Símbolos</div><input id="sq" placeholder="Buscar: forall, seta, alfa…"><div class="grid" id="sg"></div><p class="hint">No editor, digite <code>\forall</code> e espaço: vira ∀.</p></div>
  <div class="v" id="v_tat"><div class="h">Táticas</div><input id="tq" placeholder="Buscar: intro, indução…"><div id="tl"></div></div>
  <div class="v" id="v_ex"><div class="h">Exemplos para aprender</div><div id="exl"></div></div>
</aside>
<div id="mid">
  <div id="game" hidden><div id="gm_h"></div><div id="gm_b"></div></div>
  <div id="tabs"><div id="tablist" style="display:flex;gap:3px;flex:1;overflow-x:auto"></div><button id="close_all_tabs" style="padding:2px 8px;font-size:11px;margin-left:6px" title="Fechar todas as abas">× Fechar tudo</button></div>
  <div id="ro_bar" hidden>🔒 <span>Arquivo crítico do projeto Lean (somente leitura para evitar danos ao ambiente).</span></div>
  <div id="edwrap"><div id="gut"></div><div id="ed"><div id="cl"></div><div id="lh"></div><pre id="hl" aria-hidden="true"></pre><textarea id="code" wrap="off" spellcheck="false"></textarea>
    <div id="sh" hidden></div><div id="ac" hidden></div>
    <div id="wel"><div class="logo" aria-label="QED Studio">__OWL_WEL__</div><h1>QED Studio</h1><p>Seu cantinho para aprender e provar com Lean 4 + Mathlib.<br><span class="hint" style="font-family:var(--font-mono)">versão __APP_VERSION__</span></p><div class="wg"><button id="w_new"><b>＋</b>Novo arquivo<small>Comece do zero</small></button><button id="w_ex"><b>📘</b>Exemplos<small>Aprenda passo a passo</small></button><button id="w_ai"><b>✦</b>IA &amp; Manuais<small>Ollama grátis ou cURL/chave</small></button><button id="w_pal"><b>⌘</b>Comandos<small>Ctrl + K</small></button><button id="w_game" class="wgame"><b>🎮</b>Aventura Lean<small>Trilha guiada: símbolos, proposições, táticas, Análise, Geometria e mais</small></button></div><div id="wst"></div></div>
  </div></div>
  <div id="panel"><div id="rz" title="Arraste para redimensionar"></div><div id="ptabs"><button data-p="prob" class="on">Problemas <b id="np"></b></button><button data-p="goal">🎯 Objetivo</button><button data-p="out">Saída</button><button data-p="dbg">Debug</button><span style="flex:1"></span><button id="goalb" title="Ctrl + .">🎯 Objetivo aqui</button><button class="pri" id="run">▶ Verificar</button></div>
    <div class="pv on" id="p_prob"><span class="hint">Escreva código: o Lean + Mathlib verifica e mostra aqui o que está errado.</span></div>
    <div class="pv" id="p_goal"><label class="hint"><input type="checkbox" id="live" checked style="width:auto"> atualizar ao vivo enquanto escrevo</label><div id="gbody"><span class="hint">Coloque o cursor dentro de uma prova (depois de <code>by</code>) e clique em “Objetivo aqui” (Ctrl + .) para ver as hipóteses, o Antes → Depois e o que falta provar.</span></div></div>
    <div class="pv" id="p_out"><pre id="o_txt"></pre></div>
    <div class="pv" id="p_dbg"><div class="row"><button class="pri" id="d_test">▶ Testar Lean</button><button id="d_ref">↻ Atualizar</button><button id="d_cp">⧉ Copiar relatório</button><button id="d_dl">⬇ Baixar</button><span class="hint" id="d_m"></span></div><pre id="d_out"></pre></div>
  </div>
</div>
<aside id="chat">
  <div class="rt"><button data-r="chat" class="on">✦ IA</button><button data-r="mis">🎮 Missão</button><button id="chat_x" title="Fechar painel">✕</button></div>
  <div id="chatbox"><div class="chips"><button data-q="Explique o que este código faz, passo a passo, para iniciante.">Explicar código</button><button data-q="Como posso continuar esta prova? Sugira o próximo passo.">Próximo passo</button><button data-q="Corrija os problemas deste arquivo e explique o que mudou.">Corrigir erros</button></div>
    <div id="msgs"></div><label class="hint"><input type="checkbox" id="ctx" checked style="width:auto"> enviar o arquivo atual e os problemas</label><textarea id="ci" placeholder="Pergunte algo… (Enter envia)"></textarea>
  </div>
  <div id="mission" hidden></div>
</aside>
<footer id="status"><span id="s_lean">Lean…</span><span id="s_ml" title="Clique para pausar ou ativar o Mathlib automático">Mathlib…</span><span id="s_ai"></span><span id="s_ws"></span><span class="sp"></span><span id="s_rank" title="Ver progresso e emitir certificado">🌱 Aprendiz · 0 XP</span><span id="s_chk"></span><span id="s_pos"></span><span><b id="fm">A−</b><b id="fp">A+</b></span></footer>
</div>

<!-- Janela de Check-up Inicial (diagnóstico sem downloads automáticos) -->
<dialog id="preflight">
  <div class="pf-head">
    <div class="logo">__OWL_PF__</div>
    <div><h3 style="margin:0">Check-up do QED Studio</h3><div class="hint">Diagnóstico local rápido · nada é baixado ou instalado sem o seu clique</div></div>
  </div>
  <div id="pf_list"></div>
  <div class="row" style="margin-top:10px"><button id="pf_log_btn" hidden>Log da tarefa</button><span class="hint" id="pf_st"></span></div>
  <pre id="pf_log" hidden style="max-height:130px;overflow:auto;background:var(--bg);padding:8px;border-radius:10px;margin:6px 0"></pre>
  <label style="display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx);margin:12px 0 6px"><input type="checkbox" id="pf_skip" style="width:auto;margin:0"> Não mostrar esta janela novamente quando tudo essencial estiver pronto</label>
  <div class="row" style="justify-content:space-between;margin-top:12px"><button id="pf_cfg">⚙ Abrir Configurações</button><button class="pri" id="pf_go">Continuar para o QED Studio →</button></div>
</dialog>

<!-- Central de Configurações Expandida (4 abas) -->
<dialog id="dlg" class="wide">
  <h3 style="margin:0 0 2px">⚙ Configurações do QED Studio <span class="hint" style="font:600 12px var(--font-mono)">v__APP_VERSION__</span></h3>
  <div class="hint">Central de controle para rodar o Lean, Mathlib, IA gratuita, manuais e oficina</div>
  <div class="ctabs">
    <button class="on" data-ct="ct_ml">📦 Lean &amp; Mathlib</button>
    <button data-ct="ct_ai">✦ IA &amp; Manuais</button>
    <button data-ct="ct_ui">🎨 Aparência &amp; Oficina</button>
    <button data-ct="ct_ws">📁 Workspace</button>
  </div>
  <div class="cbody">
    <div class="cpanel on" id="ct_ml">
      <div id="ml_status_box" class="card" style="margin-top:0"></div>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx);margin:10px 0"><input type="checkbox" id="c_ml" checked style="width:auto;margin:0"> Mathlib automático em todos os arquivos (exceto com <code>-- sem-mathlib</code>)</label>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx);margin:10px 0"><input type="checkbox" id="c_fast" checked style="width:auto;margin:0"> ⚡ Verificação rápida: servidor Lean persistente (carrega a Mathlib uma vez e recheca só o que mudou, como no VS Code)</label>
      <div class="row">
        <button class="pri" id="b_inst_lean">⬇ Instalar Lean 4 (elan)</button>
        <button class="pri" id="b_prep_ml">⬇ Preparar pasta mathlib_pronto</button>
        <button id="b_build_olean">⚡ Compilar AutoMathlib.olean</button>
        <button id="b_cache_ml">🔄 Atualizar cache Mathlib</button>
        <button id="b_cancel_job" hidden>⏹ Pausar tarefa</button>
      </div>
      <div class="h" style="margin-top:14px">Console de tarefas</div><pre id="jlog" style="min-height:110px;max-height:210px;overflow:auto;background:var(--bg);border:1px solid var(--bd);padding:8px 10px;border-radius:10px;margin-top:4px;color:var(--mu)">Nenhuma tarefa em andamento. O progresso aparece aqui quando você clica em um dos botões acima — nada é baixado sem o seu clique.</pre>
    </div>
    <div class="cpanel" id="ct_ai">
      <div class="card" style="margin-top:0">
        <h3>IA Gratuita Local (Ollama — sem chave de API)</h3>
        <div class="hint" id="ollama_info">Detectando memória RAM e Ollama…</div>
        <div class="row" style="margin-bottom:2px">
          <button class="pri" id="b_inst_ollama">⬇ Instalar / Configurar IA Gratuita</button>
          <button id="b_pull_model">⬇ Baixar modelo recomendado</button>
        </div>
      </div>
      <div class="card">
        <h3>Manuais Oficiais do Lean 4 &amp; GitHub (Base para Qualquer IA)</h3>
        <div class="hint" id="docs_info">Verificando cache local de manuais…</div>
        <div class="row" style="margin-bottom:2px"><button id="b_fetch_docs">🔄 Baixar / Atualizar manuais e GitHub</button></div>
      </div>
      <label>Colar o cURL do início rápido (Gemini, OpenAI, Claude…)<textarea class="fld" id="c_curl" rows="2" placeholder="curl https://generativelanguage.googleapis.com/... -H x-goog-api-key: SUA_CHAVE ..."></textarea></label>
      <div class="row"><button id="c_parse">Usar este cURL</button><span class="hint" id="c_pm"></span></div>
      <label>Provedor<select id="c_ai"><option value="">Automático (Ollama local ou variáveis de ambiente)</option><option value="ollama">Ollama (gratuito e local)</option><option value="gemini">Gemini</option><option value="anthropic">Claude</option><option value="openai">OpenAI</option><option value="openrouter">OpenRouter</option></select></label>
      <label>Modelo<select id="c_model"><option value="">Automático (sempre o mais recente / recomendado)</option></select></label>
      <div class="row"><button id="c_list">Buscar modelos</button><button id="c_test">Testar IA</button><span class="hint" id="c_tm"></span></div>
      <label>Chave de API <span id="c_hk"></span><input id="c_key" type="password" placeholder="vazio = manter a chave salva"></label>
    </div>
    <div class="cpanel" id="ct_ui">
      <label>Tamanho da fonte do editor: <b id="c_fs_v">14</b> px<input type="range" id="c_fs" min="11" max="26" step="1" style="padding:0"></label>
      <label>Tema<select id="c_th"><option value="aurora">Aurora (escuro violeta)</option><option value="meianoite">Meia-noite (azul)</option><option value="floresta">Floresta (verde)</option><option value="solar">Pôr do sol (laranja)</option><option value="neon">Neon</option><option value="claro">Claro</option></select></label>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx)"><input type="checkbox" id="c_pf" style="width:auto;margin:0"> Mostrar janela de check-up ao abrir o QED Studio</label>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx)"><input type="checkbox" id="c_off" style="width:auto;margin:0"> Modo Oficina 100% Offline (não faz consultas externas de rede ao Loogle/GitHub)</label>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx)"><input type="checkbox" id="c_proj" style="width:auto;margin:0"> Modo Apresentação / Projetor (fonte ampliada para telão)</label>
    </div>
    <div class="cpanel" id="ct_ws">
      <label>Pasta de trabalho<input id="c_ws"></label>
      <label hidden><input type="checkbox" id="c_lan"></label><div class="hint" id="c_lan_ip" hidden></div>
      <div class="row"><button id="b_seed_ex">📘 Garantir arquivos de exemplo</button><button id="b_open_pf">🩺 Abrir Check-up do Ambiente</button><button id="b_open_stu">🎓 Sala de Aula</button><button id="b_lnk" hidden>📌 Criar atalhos (Menu Iniciar e Área de Trabalho)</button></div>
    </div>
  </div>
  <div class="row" style="justify-content:flex-end;margin-top:12px"><button id="c_x">Fechar</button><button class="pri" id="c_ok">Salvar configurações</button></div>
</dialog>

<!-- Modal de Progresso e Certificado PNG -->
<dialog id="cert_dlg">
  <h3 style="margin:0 0 4px">🏆 Desempenho e Certificado — QED Studio</h3>
  <div class="hint" id="cert_summary"></div>
  <label>Nome para o certificado<input id="cert_name" placeholder="Seu nome completo"></label>
  <canvas id="cert_cv" width="1800" height="1080" style="width:100%;border-radius:14px;border:1px solid var(--bd);margin:8px 0;background:#14131f"></canvas>
  <div class="row" style="justify-content:space-between"><button id="cert_dl" class="pri">⬇ Baixar Certificado (PNG)</button><button id="cert_x">Fechar</button></div>
</dialog>

<dialog id="about">
  <div class="ab-head"><div class="logo">__OWL_ABOUT__</div><div><h3 style="margin:0">QED Studio</h3><div class="ab-ver">versão __APP_VERSION__</div><div class="hint">Lean 4 + Mathlib para ensino interativo e demonstração formal</div></div></div>
  <table id="ab_tbl"></table>
  <div class="row" style="justify-content:space-between"><button id="ab_cp">⧉ Copiar informações</button><div class="row" style="margin:0"><button id="ab_pf">🩺 Check-up</button><button class="pri" id="ab_x">Fechar</button></div></div>
</dialog>
<dialog id="pal"><input id="pq" placeholder="Digite um comando… (símbolos, táticas, temas, lemas Mathlib)"><div id="pl"></div></dialog>
<div id="win" hidden><canvas id="cf"></canvas><div class="wc"><div class="wbig">🎉</div><h2 style="margin:4px 0">Missão cumprida!</h2><div class="wst" id="w_st"></div><div class="wxp" id="w_xp"></div><div class="hint" id="w_why"></div><div class="hint" id="w_rk" style="margin-top:4px;font-weight:600"></div><div class="row" style="justify-content:center;margin-top:14px"><button id="w_map">🗺 Mapa</button><button class="pri" id="w_next">Próxima missão ▶</button></div></div></div>
<dialog id="keys"><h3 style="margin:0 0 10px">⌨ Atalhos</h3><table class="kt"><tr><td><kbd>Ctrl</kbd>+<kbd>K</kbd></td><td>Paleta de comandos</td></tr><tr><td><kbd>Ctrl</kbd>+<kbd>B</kbd></td><td>Mostrar/ocultar barra lateral</td></tr><tr><td><kbd>Ctrl</kbd>+<kbd>Enter</kbd></td><td>Verificar agora</td></tr><tr><td><kbd>Ctrl</kbd>+<kbd>.</kbd></td><td>Mostrar o objetivo no cursor</td></tr><tr><td><kbd>Tab</kbd></td><td>Aceitar sugestão / próximo campo / indentar</td></tr><tr><td><kbd>Shift</kbd>+<kbd>Tab</kbd></td><td>Desindentar</td></tr><tr><td><kbd>\</kbd> + nome + espaço</td><td>Símbolo (\forall → ∀)</td></tr><tr><td><kbd>Ctrl</kbd>+<kbd>+</kbd> / <kbd>−</kbd></td><td>Tamanho da fonte (no projetor, ajusta a fonte do projetor)</td></tr><tr><td><kbd>Alt</kbd>+<kbd>P</kbd></td><td>Entrar/sair do Modo Projetor</td></tr></table><div class="row" style="justify-content:flex-end"><button id="k_x">Fechar</button></div></dialog>
<div id="toast"></div>

<script>
const OWL_TPL=`__OWL_TPL__`;let OWL_N=0;const owlSvg=()=>OWL_TPL.replace(/__ID__/g,"j"+(++OWL_N));
const S=[["forall","∀","para todo"],["exists","∃","existe"],["to","→","implica"],["->","→","seta"],["iff","↔","se e somente se"],["and","∧","e"],["or","∨","ou"],["not","¬","não"],["lam","λ","lambda"],["le","≤","menor ou igual"],["ge","≥","maior ou igual"],["<=","≤","menor ou igual"],[">=","≥","maior ou igual"],["ne","≠","diferente"],["in","∈","pertence"],["notin","∉","não pertence"],["subset","⊆","subconjunto"],["cup","∪","união"],["cap","∩","interseção"],["empty","∅","vazio"],["N","ℕ","naturais"],["Z","ℤ","inteiros"],["Q","ℚ","racionais"],["R","ℝ","reais"],["C","ℂ","complexos"],["alpha","α","alfa"],["beta","β","beta"],["gamma","γ","gama"],["delta","δ","delta"],["epsilon","ε","épsilon"],["theta","θ","teta"],["lambda","λ","lambda"],["mu","μ","mi"],["pi","π","pi"],["sigma","σ","sigma"],["phi","φ","fi"],["omega","ω","ômega"],["sum","∑","somatório"],["prod","∏","produto"],["times","×","produto"],["circ","∘","composição"],["<","⟨","abre tupla"],[">","⟩","fecha tupla"],["top","⊤","verdadeiro"],["bot","⊥","falso"],["vdash","⊢","prova"],["inf","∞","infinito"],["dvd","∣","divide"],["cdot","·","ponto"],["u","↑","coerção"],["l","←","seta esquerda"],["mapsto","↦","mapeia"],["^-1","⁻¹","inverso"],["2","²","quadrado"],["_0","₀","subscrito 0"],["_1","₁","subscrito 1"],["_n","ₙ","subscrito n"]];
const M={};S.forEach(a=>M[a[0]]=a[1]);
const T=[["intro","intro x y","Introduz variáveis ou hipóteses de ∀ e →.","intro n"],["exact","exact h","Fecha a meta com um termo exato.","exact h.1"],["apply","apply lema","Usa um lema; a meta vira as premissas dele.","apply Nat.le_of_lt"],["rw","rw [h, ← h2] at h3","Reescreve com igualdades; ← inverte.","rw [Nat.add_comm]"],["simp","simp [lema] at h","Simplifica. Use simp? para ver os lemas usados.","simp"],["omega","omega","Aritmética linear em ℕ e ℤ.","omega"],["linarith","linarith [h1]","Desigualdades lineares (Mathlib).","linarith"],["nlinarith","nlinarith [sq_nonneg (a-b)]","Desigualdades com produtos.","nlinarith [sq_nonneg (a - b)]"],["ring","ring","Igualdades em anéis comutativos.","ring"],["norm_num","norm_num","Calcula numerais.","norm_num"],["constructor","constructor","Divide ∧, ↔ ou ∃ em submetas.","constructor\n· sorry\n· sorry"],["cases","cases h with ...","Análise por casos.","cases h with\n| inl a => sorry\n| inr b => sorry"],["rcases","rcases h with ⟨x, hx⟩ | h2","Desestrutura padrões aninhados.","rcases h with ⟨x, hx⟩"],["obtain","obtain ⟨x, hx⟩ := h","Desestrutura uma hipótese.","obtain ⟨x, hx⟩ := h"],["induction","induction n with ...","Indução com caso base e passo.","induction n with\n| zero => simp\n| succ k ih => omega"],["use","use x","Dá a testemunha de um ∃ (Mathlib).","use 0"],["left/right","left","Escolhe lado de uma disjunção.","left"],["have","have h : P := by ...","Fato intermediário.","have h : 0 < n := by omega"],["show","show P","Reformula a meta.","show 2 + 2 = 4"],["calc","calc a = b := p1\n  _ = c := p2","Cadeia de igualdades.","calc a = b := by sorry\n  _ = c := by sorry"],["by_contra","by_contra h","Prova por absurdo.","by_contra h"],["push_neg","push_neg at h","Empurra a negação para dentro.","push_neg at h"],["contrapose!","contrapose! h","Passa para a contrapositiva.","contrapose! h"],["specialize","specialize h x","Aplica ∀ a um valor.","specialize h 3"],["unfold","unfold f","Expande uma definição.","unfold f"],["ext","ext x","Igualdade por elementos.","ext x"],["contradiction","contradiction","Hipóteses contraditórias.","contradiction"],["exfalso","exfalso","Troca a meta por False.","exfalso"],["decide","decide","Decide por cálculo.","decide"],["rfl","rfl","Igualdade por definição.","rfl"],["exact?","exact?","Procura lema que fecha a meta.","exact?"],["apply?","apply?","Sugere lemas aplicáveis.","apply?"],["simp?","simp?","Mostra o que o simp usou.","simp?"],["positivity","positivity","Prova 0 < e / 0 ≤ e.","positivity"],["refine","refine ⟨?_, ?_⟩","exact com buracos ?_.","refine ⟨?_, ?_⟩"]];
const E=[[/unknown (identifier|constant)/i,"Nome desconhecido: erro de digitação, falta de módulo ou lema inexistente. Tente exact? ou confira se o Mathlib está ativo embaixo."],[/type mismatch/i,"O termo tem um tipo e a meta pede outro. Pode faltar coerção (↑) entre ℕ, ℤ e ℝ."],[/unsolved goals/i,"A prova acabou com metas abertas. Veja o estado mostrado e continue, tratando cada submeta com ·."],[/did not find instance of the pattern|motive is not type correct/i,"O rw não achou o padrão. Veja a meta exata, tente ← ou use simp."],[/failed to synthesize/i,"Faltou uma instância de classe (Group, Ring, LinearOrder...). Confira tipos e se o Mathlib está ativo embaixo."],[/linarith failed|omega could not|nlinarith failed/i,"A tática aritmética falhou. Inclua a hipótese necessária: linarith [h1, h2] ou nlinarith [sq_nonneg ...]."],[/expected token|unexpected token|parse error/i,"Erro de sintaxe: veja parênteses, :=, by e indentação."],[/unknown tactic/i,"Tática desconhecida: confira se o Mathlib está ativo na barra inferior ou erro de digitação."],[/declaration uses .sorry./i,"Ainda há sorry na prova. Troque por provas reais."],[/unknown package|unknown module prefix|object file/i,"Módulo/pacote não encontrado: abra ⚙ → Lean & Mathlib para preparar mathlib_pronto ou compilar AutoMathlib.olean."]];

const $=i=>document.getElementById(i),code=$("code");
const api=async(u,b)=>{try{const r=await fetch(u,b===undefined?undefined:{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(b)});return await r.json()}catch(e){return{error:String(e)}}};
const SYS="Você é um tutor de Lean 4 e Mathlib no QED Studio. O Mathlib já entra automaticamente no editor (salvo se houver -- sem-mathlib). Responda em português do Brasil, de forma clara, com código Lean curto em blocos ```lean.\n\n";
let FAST=false,TREE_DIRS=[],F=[],cur=-1,timer=null,LASTMSG=[],errL=new Set(),warnL=new Set(),FS=14,LH=23,CURL=1,CWV=0,JOBPOLL=null,TREE=[],WS="",REP="",HASMATHLIB=false,AUTOML=true,MLPREP=false,HASLEAN=true,HIDDEN=[],OPEN_DIRS=new Set();
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!==undefined)e.textContent=x;return e};

function closeSideOverlays(){document.querySelectorAll("#game, #studio_view").forEach(x=>{if(x)x.hidden=true});if(typeof STUDIO_TIMER!=="undefined"&&STUDIO_TIMER){clearInterval(STUDIO_TIMER);STUDIO_TIMER=null}if(typeof SCAN_T!=="undefined"&&SCAN_T){clearInterval(SCAN_T);SCAN_T=null}const dr=document.getElementById("lv_drawer");if(dr)dr.hidden=true}
document.querySelectorAll("#act [data-v]").forEach(b=>b.onclick=()=>{
  closeSideOverlays();
  if(innerWidth<=740){const show=!($("app").classList.contains("forceside")&&b.classList.contains("on"));$("app").classList.toggle("forceside",show);$("app").classList.remove("noside");document.querySelectorAll("#act [data-v]").forEach(x=>x.classList.toggle("on",x===b));document.querySelectorAll(".v").forEach(v=>v.classList.toggle("on",v.id==="v_"+b.dataset.v));return}
  const isAct=b.classList.contains("on")&&!$("app").classList.contains("noside");
  if(isAct){$("app").classList.add("noside");return}
  $("app").classList.remove("noside");
  document.querySelectorAll("#act [data-v]").forEach(x=>x.classList.toggle("on",x===b));
  document.querySelectorAll(".v").forEach(v=>v.classList.toggle("on",v.id==="v_"+b.dataset.v));
});
document.querySelectorAll("#ptabs [data-p]").forEach(b=>b.onclick=()=>{document.querySelectorAll("#ptabs [data-p]").forEach(x=>x.classList.toggle("on",x===b));document.querySelectorAll(".pv").forEach(v=>v.classList.toggle("on",v.id==="p_"+b.dataset.p));if(b.dataset.p==="dbg")loadDbg()});
const NARROW_CHAT=1180,NARROW_SIDE=740;
function showChat(){if(innerWidth<=NARROW_CHAT)$("app").classList.add("forcechat");else $("app").classList.remove("nochat")}
function closeSideOverlay(){if(innerWidth<=NARROW_SIDE)$("app").classList.remove("forceside")}
$("tg").onclick=()=>{if(innerWidth<=NARROW_CHAT)$("app").classList.toggle("forcechat");else $("app").classList.toggle("nochat")};
$("chat_x").onclick=()=>$("app").classList.remove("forcechat");
$("mid").addEventListener("pointerdown",()=>closeSideOverlay());

// editor
const KWS="theorem|lemma|def|example|instance|structure|inductive|class|namespace|section|end|open|import|variable|universe|axiom|abbrev|where|fun|match|with|have|show|from|let|in|if|then|else|do|at|by|calc|using|deriving|private|protected|noncomputable|set_option|macro|syntax|notation|local|attribute|sorry|termination_by|decreasing_by";
const TCS="intros|intro|exact|apply|rewrite|rw|simp_all|simp|omega|linarith|nlinarith|ring|norm_num|constructor|cases|rcases|obtain|induction|use|left|right|contradiction|exfalso|by_contra|push_neg|contrapose|specialize|unfold|ext|funext|decide|rfl|assumption|trivial|refine|rintro|positivity|gcongr|split_ifs|subst|generalize|conv|trace_state|exists|rename_i|next|all_goals|any_goals|repeat|first|try";
const RX=new RegExp(/(\/-[\s\S]*?-\/|--[^\n]*)|("(?:[^"\\\n]|\\.)*")|(\b\d+(?:\.\d+)?\b)|(#[a-z_]+)/.source+"|(\\b(?:"+KWS+")\\b)|(\\b(?:"+TCS+")\\b)|"+/(\b[A-Z][A-Za-z0-9_']*\b|[ℕℤℚℝℂ])|([→←↔∀∃∧∨¬≤≥≠∈∉⊆∪∩×∘λ⟨⟩⊢∑∏↦]|:=)/.source,"g");
const esc=x=>String(x==null?"":x).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
const safeColor=c=>/^#[0-9a-fA-F]{3,8}$/.test(String(c||""))?c:"var(--ac)";
function hl(n){const t=code.value;let o="",last=0,m;RX.lastIndex=0;
while((m=RX.exec(t))){if(!m[0])break;o+=esc(t.slice(last,m.index));o+='<i class="'+(m[1]?"c":m[2]?"s":m[3]?"n":m[4]?"m":m[5]?"k":m[6]?"t":m[7]?"y":"o")+'">'+esc(m[0])+"</i>";last=RX.lastIndex}
$("hl").innerHTML=o+esc(t.slice(last))+"\n";let b="";errL.forEach(l=>b+='<div class="b" style="top:'+(12+(l-1)*LH)+'px"></div>');warnL.forEach(l=>{if(!errL.has(l))b+='<div class="b w" style="top:'+(12+(l-1)*LH)+'px"></div>'});
const by={};LASTMSG.forEach(m=>{const r=({error:3,warning:2}[m.sev])||1;if(!by[m.line]||r>by[m.line].r)by[m.line]={r,m}});
const c=cw(),ls=t.split("\n");let il="",mx=0;ls.forEach(x=>{if(x.length>mx)mx=x.length});
Object.keys(by).forEach(l=>{const m=by[l].m,k=m.sev==="error"?"e":m.sev==="warning"?"w":"i";il+='<div class="il '+k+'" style="top:'+(12+(l-1)*LH)+'px;left:'+(14+((ls[l-1]||"").length+3)*c)+'px">'+(k==="i"?"→ ":"● ")+esc(m.text.split("\n")[0].slice(0,90))+"</div>"});
let sq="";LASTMSG.forEach(m=>{if(m.sev!=="error"&&m.sev!=="warning")return;const ll=(ls[m.line-1]||"").length;let ec=m.eline===m.line?m.ecol:ll;if(!(ec>m.col))ec=m.col+1;ec=Math.min(ec,m.col+300);sq+='<div class="sq '+(m.sev==="error"?"e":"w")+'" style="top:'+(12+(m.line-1)*LH)+'px;left:'+(14+m.col*c)+'px">'+"\u00a0".repeat(ec-m.col)+"</div>"});
$("lh").innerHTML='<div style="position:relative;width:'+Math.ceil(30+mx*c+900)+'px;height:'+(52+n*LH)+'px">'+b+il+sq+"</div>"}
// Largura real de um caractere do editor: mede DENTRO do #hl (herda a mesma fonte/tamanho do código).
// Obs.: getComputedStyle(code).font vem vazio quando a fonte usa var(--fs), por isso não usamos o atalho "font".
function cw(){if(CWV)return CWV;const sp=document.createElement("span");sp.style.cssText="position:absolute;visibility:hidden;white-space:pre;left:0;top:0";sp.textContent="0".repeat(40);$("hl").append(sp);const w=sp.getBoundingClientRect().width/40;sp.remove();if(w>0)CWV=w;return w||8.4}
function moveCl(){$("cl").style.top=(12+(CURL-1)*LH-code.scrollTop)+"px"}
function sync(){$("gut").scrollTop=$("hl").scrollTop=$("lh").scrollTop=code.scrollTop;$("hl").scrollLeft=$("lh").scrollLeft=code.scrollLeft;moveCl()}
let PROGS=new Set();
function gut(){const n=code.value.split("\n").length;let h="";for(let i=1;i<=n;i++){const c=(errL.has(i)?"e":warnL.has(i)?"w":"")+(PROGS.has(i)?" p":"");h+="<div"+(c?' class="'+c.trim()+'"':"")+">"+i+"</div>"};$("gut").innerHTML=h;hl(n);sync()}
code.onscroll=sync;
function pos(){const a=code.value.slice(0,code.selectionStart).split("\n");CURL=a.length;moveCl();$("s_pos").textContent="Lin "+a.length+", Col "+(a[a.length-1].length+1)}
code.addEventListener("keyup",()=>{pos();hint();gl()});code.addEventListener("click",()=>{pos();acClose();gl()});
let PUT=false;
function put(a,b,s){if(code.readOnly){toast("🔒 Arquivo protegido (somente leitura)");return}code.focus();code.setSelectionRange(a,b);PUT=true;let ok=false;try{ok=document.execCommand("insertText",false,s)}catch(e){}PUT=false;if(!ok){code.value=code.value.slice(0,a)+s+code.value.slice(b);code.setSelectionRange(a+s.length,a+s.length)}}
function rep(a,b,s){const o=code.selectionStart;put(a,b,s);const n=o-(b-a)+s.length;code.setSelectionRange(n,n)}
function ins(s){if(cur<0)return;put(code.selectionStart,code.selectionEnd,s);edited()}
function edited(){if(cur<0||F[cur].ro)return;F[cur].t=code.value;{const n=code.value.split("\n").length;LASTMSG=LASTMSG.filter(m=>m.line<=n);errL=new Set([...errL].filter(l=>l<=n));warnL=new Set([...warnL].filter(l=>l<=n))}gut();outline();clearTimeout(timer);$("s_chk").textContent="● editando…";timer=setTimeout(saveCheck,FAST?250:(AUTOML&&HASMATHLIB?1200:900))}
code.addEventListener("input",e=>{if(PUT)return;if(code.readOnly){code.value=F[cur]?F[cur].t:"";return}const t=code.value,p=code.selectionStart,ch=e.data;
if((ch==="<"||ch===">")&&t[p-2]==="\\"){rep(p-2,p,M[ch])}
else if(ch===" "||e.inputType==="insertLineBreak"){const m=t.slice(0,p-1).match(/\\(<->|->|<=|>=|\^-1|[A-Za-z0-9_]+)$/);if(m&&M[m[1]])rep(p-1-m[0].length,p-1,M[m[1]])}
snipShift();edited();acUpdate()});
const PAIRS={"(":")","[":"]","{":"}","⟨":"⟩",'"':'"'},CLOSE=new Set([")","]","}","⟩",'"']);
function indentSel(sh){if(code.readOnly)return;const t=code.value,a=code.selectionStart,b=code.selectionEnd;if(a===b&&!sh){put(a,b,"  ");edited();return}
const ls=t.lastIndexOf("\n",a-1)+1,e=t.indexOf("\n",b)<0?t.length:t.indexOf("\n",b),blk=t.slice(ls,e),out=blk.split("\n").map(l=>sh?l.replace(/^ {1,2}/,""):"  "+l).join("\n");put(ls,e,out);
if(a===b){const n=Math.max(ls,a-(blk.length-out.length));code.setSelectionRange(n,n)}else code.setSelectionRange(ls,ls+out.length);edited()}
code.addEventListener("keydown",e=>{if(acKey(e))return;const t=code.value,a=code.selectionStart,b=code.selectionEnd,mod=e.ctrlKey||e.metaKey;
if(mod&&(e.key==="s"||e.key==="Enter")){e.preventDefault();saveCheck();return}
if(code.readOnly)return;
if(e.key==="Tab"){e.preventDefault();indentSel(e.shiftKey);return}
if(e.key==="Enter"&&!mod&&!e.shiftKey){e.preventDefault();const ls=t.lastIndexOf("\n",a-1)+1,line=t.slice(ls,a),ind=(line.match(/^[ \t]*/)||[""])[0],more=/(\bby|:=|\bwith|=>|\bwhere|\bdo|\bthen|\belse|\bfrom)\s*$/.test(line)?"  ":"";if(line.length&&!line.trim()){put(ls,b,"\n");edited();return}put(a,b,"\n"+ind+more);edited();return}
if(mod||e.altKey||e.key.length!==1)return;
if(CLOSE.has(e.key)&&a===b&&t[a]===e.key){e.preventDefault();code.setSelectionRange(a+1,a+1);return}
if(PAIRS[e.key]&&!(e.key==='"'&&/[\w"]/.test(t[a-1]||""))){e.preventDefault();const sel=t.slice(a,b);put(a,b,e.key+sel+PAIRS[e.key]);code.setSelectionRange(a+1,a+1+sel.length);edited()}});
function jump(l,c){const ls=code.value.split("\n");let o=0;for(let i=0;i<l-1&&i<ls.length;i++)o+=ls[i].length+1;code.focus();code.setSelectionRange(o+c,o+c);pos()}

// Árvore de arquivos (com proteção de arquivos críticos, criação de pastas, importação, renomear, ocultar e lixeira)
async function loadTree(){const d=await api("/api/tree");TREE=d.files||[];TREE_DIRS=d.dirs||[];rtree()}
const isHid=p=>HIDDEN.includes(p)||HIDDEN.some(h=>p.startsWith(h+"/"));
function closeTabsUnder(p){if(cur>=0&&!F[cur].ro)F[cur].t=code.value;const keep=F.filter(x=>!(x.p===p||x.p.startsWith(p+"/")));if(keep.length===F.length)return;const curP=cur>=0?F[cur].p:null;F=keep;cur=curP?F.findIndex(x=>x.p===curP):-1;if(cur<0&&F.length)cur=0;show()}
function rowBtns(p,isDir,prot){
  const w=el("span","fbtns");
  if(prot){const lk=el("span","hint","🔒");lk.title="Item crítico do Lean/Mathlib: somente leitura, não pode ser renomeado nem removido";w.append(lk);return w}
  const mk=(t,ti,fn)=>{const b=el("button","",t);b.title=ti;b.onclick=e=>{e.stopPropagation();fn()};w.append(b)};
  mk("✎","Renomear / mover",async()=>{const nn=prompt("Novo caminho/nome:",p);if(!nn||nn.trim()===p)return;const r=await api("/api/file/rename",{from:p,to:nn.trim()});if(r.error){toast(r.error);return}F.forEach(x=>{if(x.p===p)x.p=r.to;else if(isDir&&x.p.startsWith(p+"/"))x.p=r.to+x.p.slice(p.length)});if(isDir&&OPEN_DIRS.has(p))OPEN_DIRS.add(r.to);await loadTree();rtabs()});
  const hid=HIDDEN.includes(p);
  mk(hid?"🙈":"👁",hid?"Reexibir na árvore":"Ocultar da árvore",async()=>{HIDDEN=hid?HIDDEN.filter(x=>x!==p):[...HIDDEN,p];await api("/api/prefs",{hidden_files:HIDDEN});rtree();toast(hid?"Reexibido na árvore":"Oculto da árvore (marque “mostrar ocultos” para ver)")});
  mk("🗑","Mover para a lixeira (.trash/)",async()=>{const r=await api("/api/file/delete",{path:p});if(r.error){toast(r.error);return}closeTabsUnder(p);await loadTree();
    toast("🗑 Movido para a lixeira: "+p.split("/").pop(),async()=>{const u=await api("/api/file/restore",{trash_id:r.trash_id,orig_path:r.orig_path});if(u.error){toast(u.error);return}await loadTree();toast("↩ Restaurado: "+u.path)})});
  return w}
function rtree(){
  const t=$("tree");t.textContent="";
  const showHid=$("show_hid")&&$("show_hid").checked,root={dirs:{},files:[]};
  const ensure=parts=>{let n=root;parts.forEach(pt=>{n=n.dirs[pt]||(n.dirs[pt]={dirs:{},files:[]})});return n};
  TREE_DIRS.forEach(d=>{if(!showHid&&isHid(d.path))return;const n=ensure(d.path.split("/"));n.prot=!!d.protected});
  TREE.forEach(item=>{const f=typeof item==="string"?{path:item}:item;if(!showHid&&isHid(f.path))return;ensure(f.path.split("/").slice(0,-1)).files.push(f)});
  const walk=(n,depth,prefix)=>{
    Object.keys(n.dirs).sort((a,b)=>a.localeCompare(b,"pt-BR",{numeric:true})).forEach(k=>{const c=n.dirs[k],dp=prefix?prefix+"/"+k:k,open=OPEN_DIRS.has(dp);
      const d=el("div","d"+(isHid(dp)?" hid":""));d.style.paddingLeft=(8+depth*12)+"px";d.title=dp;
      d.append(el("span","fname",(open?"▾ ":"▸ ")+(c.prot?"🔒 ":"")+k),rowBtns(dp,true,!!c.prot));
      d.onclick=()=>{if(OPEN_DIRS.has(dp))OPEN_DIRS.delete(dp);else OPEN_DIRS.add(dp);rtree()};
      t.append(d);if(open)walk(c,depth+1,dp)});
    n.files.sort((a,b)=>a.path.localeCompare(b.path,"pt-BR",{numeric:true})).forEach(f=>{const prot=!!f.protected;
      const row=el("div","f"+(cur>=0&&F[cur]&&F[cur].p===f.path?" on":"")+(isHid(f.path)?" hid":""));row.style.paddingLeft=(8+depth*12)+"px";row.title=f.path;
      row.append(el("span","fname",(prot?"🔒 ":"")+f.path.split("/").pop()),rowBtns(f.path,false,prot));
      row.onclick=()=>openFile(f.path,prot);t.append(row)})};
  walk(root,0,"");
  if(!t.children.length)t.append(el("div","hint","Nenhum arquivo ainda. Digite um nome acima e clique em ＋."));
}
$("show_hid").onchange=rtree;

function rtabs(){const t=$("tablist");t.textContent="";F.forEach((f,i)=>{const d=el("div","tb"+(i===cur?" on":""),(f.ro?"🔒 ":"")+f.p.split("/").pop());const x=el("i","","×");x.onclick=e=>{e.stopPropagation();if(cur>=0&&!F[cur].ro)F[cur].t=code.value;const was=cur;F.splice(i,1);cur=F.length?Math.max(0,Math.min(i<was?was-1:was,F.length-1)):-1;show()};d.append(x);d.onclick=()=>{if(cur>=0&&!F[cur].ro)F[cur].t=code.value;cur=i;show();syncMissionFromFile(F[cur].p)};t.append(d)})}
$("close_all_tabs").onclick=()=>{F=[];cur=-1;show()};
function show(){PROGS=new Set();rtabs();const on=cur>=0;const ro=on&&!!F[cur].ro;code.disabled=!on;code.readOnly=ro;$("ro_bar").hidden=!ro;code.value=on?F[cur].t:"";$("wel").hidden=on;errL=new Set();warnL=new Set();LASTMSG=[];$("p_prob").textContent="";$("np").textContent="";gut();rtree();outline();const rc=on&&F[cur].res;if(rc&&rc.t===F[cur].t)render(rc.d);if(on)check();else $("s_chk").textContent=""}
function syncMissionFromFile(p){const mm=p.match(/^aventura\/(m\d+)\.lean$/);if(!mm)return;const m=ALL.find(x=>x.id===mm[1]);if(m&&unlocked(ALL.indexOf(m))){if(!CUR||CUR.id!==m.id){CUR=m;MS={hints:0,sol:false,fails:0}}rtab("mis");renderCard(m)}}
async function openFile(p,knownRo){closeSideOverlays();closeSideOverlay();if(cur>=0&&!F[cur].ro)F[cur].t=code.value;const i=F.findIndex(f=>f.p===p);if(i>=0)cur=i;else{const d=await api("/api/file?path="+encodeURIComponent(p));if(d.error){$("s_chk").textContent=d.error;return}F.push({p,t:d.content,ro:!!(d.protected||knownRo)});cur=F.length-1}show();syncMissionFromFile(p)}

$("nfb").onclick=async()=>{let n=$("nf").value.trim();if(!n)return;if(!/\.\w+$/.test(n))n+=".lean";const r=await api("/api/file",{path:n,content:"-- "+n+" (Mathlib entra automaticamente)\n"});if(r.error){toast(r.error);return}$("nf").value="";await loadTree();openFile(n)};
$("ndb").onclick=async()=>{let d=$("nf").value.trim().replace(/^\/+|\/+$/g,"");if(!d)d=prompt("Nome da nova pasta:")||"";d=d.trim();if(!d)return;const r=await api("/api/folder",{path:d});if(r.error){toast(r.error);return}$("nf").value="";OPEN_DIRS.add(d);await loadTree();toast("Pasta criada: "+d)};
$("impb").onclick=()=>$("impf").click();
$("impf").onchange=async e=>{const files=[...(e.target.files||[])];for(const fl of files){const txt=await fl.text();const r=await api("/api/file",{path:fl.name,content:txt});if(r.error)toast(fl.name+": "+r.error)}e.target.value="";await loadTree();toast("Importação concluída")};

// verificação
async function saveCheck(){if(cur<0)return;const f=F[cur];if(!f.ro){f.t=code.value;api("/api/file",{path:f.p,content:f.t})}check()}
let CHK=false,CHK_AGAIN=false;
let PART="";
async function check(){if(cur<0)return;if(CHK){CHK_AGAIN=true;return}CHK=true;const f=F[cur],sent=code.value,t0=Date.now();PART="";
const upd=()=>{const s=Math.round((Date.now()-t0)/1000);$("s_chk").textContent="⏳ verificando… "+s+"s"+PART},iv=setInterval(upd,1000);
const pv=FAST?setInterval(async()=>{ // resultados parciais, como no editor online: mostra o que o Lean já achou enquanto o resto ainda roda
 if(!CHK||F[cur]!==f||code.value!==sent)return;const r=await api("/api/check/partial",{path:f.p});if(!CHK||F[cur]!==f||code.value!==sent||r.error)return;
 PROGS=new Set();(r.busy||[]).forEach(b=>{for(let l=b[0];l<=b[1];l++)if(l>=1)PROGS.add(l)});
 if(r.messages){LASTMSG=r.messages;errL=new Set();warnL=new Set();let ne=0,nw=0;LASTMSG.forEach(m=>{if(m.sev==="error"){ne++;errL.add(m.line)}else if(m.sev==="warning"){nw++;warnL.add(m.line)}});$("np").textContent=(ne+nw)||"";PART=(ne||nw)?" · até agora: "+ne+" erro(s), "+nw+" aviso(s)":""}
 gut();upd()},350):0;
$("s_chk").textContent="⏳ verificando…";const d=await api("/api/check",{path:f.p,code:sent});clearInterval(iv);if(pv)clearInterval(pv);CHK=false;PROGS=new Set();PART="";if(!d.error)f.res={t:sent,d};if(F[cur]===f&&code.value===sent)render(d);else CHK_AGAIN=true;if(CHK_AGAIN){CHK_AGAIN=false;check()}}
$("run").onclick=saveCheck;
function render(d){const P=$("p_prob");P.textContent="";LASTMSG=d.messages||[];errL=new Set();warnL=new Set();
if(d.error){P.append(el("div","pb error",d.error));$("s_chk").textContent="✖ Lean não executou";$("np").textContent="";gut();return}
let ne=0,nw=0;LASTMSG.forEach(m=>{if(m.sev==="error"){ne++;errL.add(m.line)}else if(m.sev==="warning"){nw++;warnL.add(m.line)}});
$("np").textContent=(ne+nw)||"";
const src0=code.value.replace(/\/-[\s\S]*?-\//g,"").replace(/--[^\n]*/g,""),nSorry=LASTMSG.filter(m=>m.sev==="warning"&&/declaration uses .sorry./.test(m.text)).length,nAx=(src0.match(/^\s*axiom\s/mg)||[]).length,hasDecl=/^\s*(theorem|lemma|example|instance|def)\b/m.test(src0);
const V=ne?["bad","✖ O Lean recusou o arquivo: "+ne+" erro(s).","Clique em um erro para ir até a linha; “✦ Explicar com IA” ajuda a entender."]
 :nSorry?["part","◐ Compila, mas a prova NÃO está completa: "+nSorry+" declaração(ões) com sorry.","Sem erro de sintaxe/tipo não é o mesmo que prova pronta: troque cada sorry por táticas."]
 :nAx?["part","◐ Compila, mas usa axiom ("+nAx+"): os teoremas podem depender de suposições não provadas.","Em exercícios, prefira provar o fato com theorem/lemma em vez de postulá-lo."]
 :hasDecl?["ok","✔ Prova completa: o Lean verificou tudo, sem sorry e sem axiom.",""]:["ok","✔ Sem erros.",""];
const vb=el("div","verdict "+V[0],V[1]);if(V[2])vb.append(el("small","",V[2]));P.append(vb);
$("s_chk").textContent=ne?"✖ "+ne+" erro(s)":nSorry?"◐ Compila com sorry":nAx?"◐ Compila com axiom":(hasDecl?"✔ Prova completa":"✔ Sem erros")+(nw?" · "+nw+" aviso(s)":"")+(d.secs!=null?" ("+d.secs+"s"+(d.engine==="servidor"?" ⚡":"")+")":"");
$("s_chk").title=d.engine==="servidor"?"Verificado pelo servidor Lean persistente (rápido, incremental)":"Verificado por um processo lean novo (modo clássico)";
$("o_txt").textContent=LASTMSG.map(m=>m.line+":"+m.col+" "+m.sev+": "+m.text).join("\n\n")||"(sem mensagens)";
if(!LASTMSG.length)P.append(el("div","hint","Nenhuma mensagem do Lean."));
LASTMSG.forEach(m=>{const c=el("div","pb "+m.sev);c.append(el("b",m.sev,({error:"Erro",warning:"Aviso"}[m.sev]||"Info")+" "),el("span","hint","linha "+m.line+", coluna "+m.col),el("pre","",m.text));
const hs=E.filter(x=>x[0].test(m.text))[0];if(hs)c.append(el("div","tip","💡 "+hs[1]));
if(m.sev==="error"||m.sev==="warning"){const b=el("button","","✦ Explicar com IA");b.style.marginTop="6px";b.onclick=e=>{e.stopPropagation();chatAsk("Explique este erro do Lean de forma simples (o que significa, causa provável, como corrigir):\n"+m.text,true)};c.append(b)}
c.onclick=()=>jump(m.line,m.col);P.append(c)});gut();if($("live").checked&&(FAST||(d.secs||9)<4)&&goalOn())goal(true)}

// chat com fontes oficiais
function hlHtml(t){let o="",last=0,m;RX.lastIndex=0;while((m=RX.exec(t))){if(!m[0])break;o+=esc(t.slice(last,m.index))+'<i class="'+(m[1]?"c":m[2]?"s":m[3]?"n":m[4]?"m":m[5]?"k":m[6]?"t":m[7]?"y":"o")+'">'+esc(m[0])+"</i>";last=RX.lastIndex}return o+esc(t.slice(last))}
function insertBlock(c){if(cur<0||code.readOnly){toast(code.readOnly?"Arquivo em modo somente leitura":"Abra um arquivo primeiro");return}
if(/^\s*(theorem|lemma|def|example|import|open|namespace|structure|inductive|instance|variable|#)/.test(c)){const n=code.value.length;put(n,n,(code.value.endsWith("\n\n")?"":code.value.endsWith("\n")?"\n":"\n\n")+c+"\n");code.setSelectionRange(code.value.length,code.value.length);edited()}else snipAtCaret(c)}
function renderMsg(w,t,sources){w.textContent="";w.classList.add("r");t.split(/```[a-zA-Z0-9]*\n?/).forEach((p,i)=>{if(i%2===0){if(p.trim()){const d=el("div","tx");d.innerHTML=esc(p.trim()).replace(/\*\*([^*]+)\*\*/g,"<b>$1</b>").replace(/`([^`]+)`/g,"<code>$1</code>");w.append(d)}}
else{const c=p.replace(/\n$/,""),box=el("div","cb"),pre=el("pre","");pre.innerHTML=hlHtml(c);const bar=el("div","cbar"),b1=el("button","","⤵ Inserir no editor"),b2=el("button","","⧉ Copiar");b1.onclick=()=>{insertBlock(c);toast("Inserido no editor")};b2.onclick=async()=>{try{await navigator.clipboard.writeText(c);toast("Copiado")}catch(e){toast("Selecione e copie")}};bar.append(b1,b2);box.append(pre,bar);w.append(box)}});
if(sources&&sources.length){const sdiv=el("div","src-tag","📚 Fontes consultadas: "+sources.join(" · "));w.append(sdiv)}}
function addMsg(c,t){const m=el("div","m "+c,t);$("msgs").append(m);$("msgs").scrollTop=1e9;return m}
async function chatAsk(q,withCtx){showChat();rtab("chat");addMsg("u",q.split("\n")[0].slice(0,160));const w=addMsg("a","Pensando…");
const ctx=withCtx&&cur>=0?"\n\nARQUIVO ATUAL ("+F[cur].p+"):\n"+code.value+"\n\nPROBLEMAS:\n"+(LASTMSG.map(m=>"linha "+m.line+": "+m.text).join("\n")||"nenhum"):"";
const a=await api("/api/ai",{prompt:SYS+q+ctx});if(a.text)renderMsg(w,a.text,a.sources);else w.textContent=a.error;$("msgs").scrollTop=1e9}
document.querySelectorAll(".chips [data-q]").forEach(b=>b.onclick=()=>chatAsk(b.dataset.q,true));
$("ci").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();const q=$("ci").value.trim();if(q){$("ci").value="";chatAsk(q,$("ctx").checked)}}});

// símbolos e táticas
function rs(q){q=q.toLowerCase();const g=$("sg");g.textContent="";S.filter(a=>!q||a[0].toLowerCase().includes(q)||a[2].toLowerCase().includes(q)).forEach(a=>{const b=el("button","sym");b.title=a[2];b.append(el("b","",a[1]),el("span","","\\"+a[0]));b.onclick=()=>ins(a[1]);g.append(b)})}
$("sq").oninput=e=>rs(e.target.value);rs("");
function rt(q){q=q.toLowerCase();const l=$("tl");l.textContent="";T.filter(t=>!q||(t[0]+t[1]+t[2]).toLowerCase().includes(q)).forEach(t=>{const c=el("div","card");const b=el("button","","Inserir");b.onclick=()=>ins(t[3]+"\n");c.append(el("h3","",t[0]),el("div","hint",t[2]),el("pre","",t[1]),b);l.append(c)})}
$("tq").oninput=e=>rt(e.target.value);rt("");

// Mathlib automático, Check-up Inicial e Configurações
function updMlPill(){const elMl=$("s_ml");if(!AUTOML){elMl.textContent="⏸ Mathlib pausado";elMl.className="off";elMl.title="Mathlib pausado. Clique para ativar automaticamente em todos os arquivos."}else if(HASMATHLIB){elMl.textContent="● Mathlib ativo";elMl.className="";elMl.title="Mathlib ativo automaticamente. Clique para pausar."}else if(MLPREP){elMl.textContent="⏳ Mathlib preparando…";elMl.className="";elMl.title="Preparando pasta mathlib_pronto."}else{elMl.textContent="○ Mathlib (clique p/ ativar)";elMl.className="off";elMl.title="Clique para ativar o Mathlib automático."}}
async function toggleMathlib(forceVal){const next=forceVal!==undefined?forceVal:!AUTOML;const s=await api("/api/mathlib",{auto:next});AUTOML=!!s.auto_mathlib;HASMATHLIB=!!s.mathlib_ready;MLPREP=!!s.mathlib_preparing;updMlPill();toast(AUTOML?"● Mathlib automático ativado":"⏸ Mathlib pausado");if(cur>=0)check()}
$("s_ml").onclick=()=>toggleMathlib();

async function refresh(){
  const s=await api("/api/status");
  if($("b_lnk"))$("b_lnk").hidden=!(s.windows&&s.portable_exe);
  if(s.job_running&&!JOBPOLL){if($("jlog"))$("jlog").style.color="var(--tx)";if($("b_cancel_job"))$("b_cancel_job").hidden=false;JOBPOLL=setInterval(pollJob,1200)}
  WS=s.workspace||"";HASLEAN=!!s.lean;FAST=!!(s.fast_check&&s.lean);if(FAST&&!window.PW){window.PW=1;api("/api/prewarm",{})}if($("c_fast"))$("c_fast").checked=!!s.fast_check;AUTOML=!!s.auto_mathlib;HASMATHLIB=!!s.mathlib_ready;MLPREP=!!s.mathlib_preparing;
  const lv=s.lean?((s.lean.match(/version\s+([^\s,]+)/)||[])[1]||s.lean):"";
  $("s_lean").textContent=s.lean?"● Lean "+lv:"○ Lean não encontrado";$("s_lean").title=s.lean||"Abra o 🩺 Check-up para instalar o Lean 4";$("s_lean").style.cursor="pointer";$("s_lean").onclick=()=>openPreflight();
  $("s_ws").title=WS;
  $("s_ai").textContent="✦ "+(s.ai?s.ai+(s.ai_ready?"":" (modelo pendente)"):"IA desligada (⚙)");
  $("s_ws").textContent="📁 "+WS.split("/").pop();
  updMlPill();
  const w=$("wst");w.textContent="";
  const c1=el("span","chip "+(s.lean?"ok":"no"),s.lean?"✔ Lean "+lv:"○ Lean não instalado");c1.onclick=openPreflight;
  const mlTxt=!AUTOML?"⏸ Mathlib pausado":HASMATHLIB?"✔ Mathlib pronto":"○ Mathlib pendente";
  const c2=el("span","chip "+(AUTOML&&HASMATHLIB?"ok":"no"),mlTxt);c2.onclick=()=>toggleMathlib();
  const c3=el("span","chip "+(s.ai_ready?"ok":"no"),s.ai_ready?"✔ IA: "+s.ai:s.ai?"○ IA: modelo pendente":"○ IA não configurada");c3.onclick=()=>openCfg("ct_ai");
  w.append(c1,c2,c3);
  if(s.job_running&&!JOBPOLL)JOBPOLL=setInterval(pollJob,1200);
  renderStatusCards(s);
  return s;
}

function renderStatusCards(s){
  if($("ml_status_box")){
    const row=(k,ok,txt,full)=>'<div class="st-row"><span>'+k+'</span><b title="'+esc(full||txt)+'">'+esc(txt)+'</b><span class="'+(ok?"badge-ok":"badge-wa")+'">'+(ok?"✔ Pronto":"⚠ Pendente")+'</span></div>';
    const lv=s.lean?((s.lean.match(/version\s+([^\s,]+)/)||[])[1]||s.lean):"";
    $("ml_status_box").innerHTML='<h3>Estado do Lean e da Mathlib</h3>'
      +row("Motor Lean 4",!!s.lean,s.lean?"Lean "+lv:"Não instalado",s.lean)
      +row("Pasta Mathlib",!!s.mathlib_ready,s.mathlib_ready?s.mathlib_project:"Ainda não preparada")
      +row("AutoMathlib.olean",!!s.auto_mathlib_olean,s.auto_mathlib_olean?"Pré-compilado (verificação rápida)":"Não compilado")
      +'<div class="st-row"><span>Mathlib automático</span><b>'+(s.auto_mathlib?"● Ativo em todos os arquivos":"⏸ Pausado")+'</b></div>';
    const busy=!!s.job_running,set=(id,lbl,pri,dis)=>{const b=$(id);b.textContent=lbl;b.className=pri?"pri":"";b.disabled=busy||!!dis};
    set("b_inst_lean",s.lean?"↻ Reinstalar / atualizar Lean (elan)":"⬇ Instalar Lean 4 (elan)",!s.lean);
    set("b_prep_ml",s.mathlib_ready?"↻ Refazer pasta mathlib_pronto":"⬇ Preparar pasta mathlib_pronto",!s.mathlib_ready&&!!s.lean,!s.lean);
    set("b_build_olean",s.auto_mathlib_olean?"⚡ Recompilar AutoMathlib.olean":"⚡ Compilar AutoMathlib.olean",s.mathlib_ready&&!s.auto_mathlib_olean,!s.mathlib_ready);
    set("b_cache_ml","🔄 Atualizar cache Mathlib",false,!s.mathlib_ready);
    $("b_cancel_job").hidden=!busy;
    if($("c_ml"))$("c_ml").checked=!!s.auto_mathlib;
  }
  if($("ollama_info")){
    $("ollama_info").textContent="RAM detectada: "+(s.ram_gb||4)+" GB · Modelo recomendado: "+(s.ollama_rec||"qwen2.5-coder:1.5b")
      +" · Serviço Ollama: "+(s.ollama_up?"Rodando ✔":(s.ollama_installed?"Instalado (parado)":"Não instalado"));
  }
  if($("docs_info")){
    $("docs_info").textContent=s.docs_ready?"Manuais oficiais do Lean 4 e GitHub salvos localmente para consulta rápida e offline ✔":"Cache de manuais ainda não baixado (opcional).";
  }
}

async function runJobAction(body){
  const r=await api("/api/job",body);
  if(r.started){
    if($("jlog")){$("jlog").hidden=false;$("jlog").style.color="var(--tx)"}
    if($("pf_log"))$("pf_log").hidden=false;
    if($("b_cancel_job"))$("b_cancel_job").hidden=false;
    if($("pf_log_btn"))$("pf_log_btn").hidden=false;
    if(!JOBPOLL)JOBPOLL=setInterval(pollJob,1200);
    toast("Tarefa iniciada…");
    if(body.kind!=="cancel")refresh().then(renderPreflightList);
  }else toast("⏳ Já existe uma tarefa em andamento — aguarde ou pause.");
}

async function pollJob(){
  const j=await api("/api/job");if(j.error)return;
  const txt=(j.lines||[]).join("\n");
  if($("jlog")){$("jlog").textContent=txt;$("jlog").scrollTop=$("jlog").scrollHeight}
  if($("pf_log")){$("pf_log").textContent=txt;$("pf_log").scrollTop=$("pf_log").scrollHeight}
  if($("pf_st"))$("pf_st").textContent=j.running?"⏳ "+j.name+"…":(j.ok?"✔ "+j.name+": concluída":"⚠ "+j.name+": terminou com aviso/erro (veja o log)");
  if(!j.running){
    clearInterval(JOBPOLL);JOBPOLL=null;
    if($("b_cancel_job"))$("b_cancel_job").hidden=true;
    const s=await refresh();
    await loadTree();
    renderPreflightList(s);
    if(j.ok&&cur>=0)check();
    toast(j.ok?"✔ Tarefa concluída!":"⚠ Tarefa finalizada com aviso/erro");
  }
}

function pfItems(s){
  const J=b=>()=>runJobAction(b),ml=s.mathlib_ready?(s.auto_mathlib_olean?"ok":"wa"):"wa";
  return[
    {st:s.lean?"ok":"wa",t:"Motor Lean 4 (lean / elan)",d:s.lean?s.lean:"Não encontrado — necessário para verificar provas e missões.",b:s.lean?[]:[["⬇ Instalar Lean 4",J({kind:"install"}),1]]},
    ...(s.mathlib_broken?[{st:"wa",t:"Mathlib com problema (desligada nesta sessão)",d:"As provas sem import seguem funcionando, sem a Mathlib. Erro do Lean: "+s.mathlib_broken+" · Use “Refazer” abaixo; se continuar, rode Mathlib.bat (ferramentas) e envie o relatório.",b:[]}]:[]),
    {st:ml,t:"Biblioteca Mathlib (mathlib_pronto + AutoMathlib.olean)",d:(!s.mathlib_ready?"Pasta mathlib_pronto ainda não preparada (baixa o cache pré-compilado, alguns GB).":"Pronta em "+s.mathlib_project+(s.auto_mathlib_olean?" · AutoMathlib.olean pré-compilado":" · AutoMathlib.olean ainda não compilado (verificações mais lentas)"))+(s.auto_mathlib?"":" · ⏸ Mathlib automático pausado"),
     b:!s.mathlib_ready?[["⬇ Preparar Mathlib",J({kind:"mathlib",name:"mathlib_pronto"}),1]]:[[s.auto_mathlib_olean?"⚡ Recompilar AutoMathlib":"⚡ Compilar AutoMathlib",J({kind:"mathlib",olean_only:true}),!s.auto_mathlib_olean]]},
    {st:s.ai_ready?"ok":"op",t:"IA Gratuita Local (Ollama + modelo recomendado)",d:s.ai_ready?"Configurada: "+s.ai:(s.ai&&s.ollama_installed?"Ollama instalado · modelo "+s.ollama_rec+" ainda não baixado (~1–2 GB, gratuito) · RAM: "+s.ram_gb+" GB":"")||"RAM detectada: "+s.ram_gb+" GB · recomendado: "+s.ollama_rec+" · "+(s.ollama_up?"serviço Ollama ativo":s.ollama_installed?"Ollama instalado (parado)":"Ollama não instalado")+" · sem chave de API e sem senha de administrador",b:s.ai_ready?[]:[[s.ollama_installed?"⬇ Baixar modelo e ativar":"⬇ Instalar IA Gratuita",J({kind:"ollama"}),0]]},
    ...(s.windows?[{st:s.defender_done?"ok":"op",t:"Acelerar no Windows (antivírus)",d:s.defender_done?"Pedido feito: o Defender não examina mais as pastas do Lean/Mathlib.":"Opcional, recomendado antes de instalar a Mathlib: o Defender examina cada um dos milhares de arquivos da Mathlib e deixa a instalação e a 1ª verificação bem mais lentas. Exclui só as pastas do Lean, da Mathlib e do QED Studio (o Windows pede confirmação de administrador).",b:s.defender_done?[]:[["🛡 Acelerar",async()=>{const r=await api("/api/win_speedup",{});toast(r.ok?"🛡 Pedido enviado ao Windows — confirme na janela de administrador":"✖ "+r.error);refresh().then(renderPreflightList)},0]]}]:[]),
    ...(!s.windows&&String(s.window_mode||"").startsWith("navegador")?[{st:"op",t:"Janela própria (sem navegador)",d:"Abrindo no navegador porque o motor de janela do sistema não está instalado. Para a janela própria, rode no terminal: sudo apt install python3-gi gir1.2-webkit2-4.1 e abra o QED Studio de novo.",b:[]}]:[]),
    {st:s.docs_ready?"ok":"op",t:"Manuais Oficiais Lean 4 & GitHub (cache local)",d:s.offline_mode?"Modo Oficina 100% Offline ativo — download desativado.":(s.docs_ready?"Cache local pronto: qualquer IA consulta os manuais antes de responder.":"Opcional: reforça as respostas de qualquer IA e funciona offline."),b:s.offline_mode?[]:[[s.docs_ready?"↻ Atualizar manuais":"⬇ Baixar Manuais",J({kind:"docs"}),0]]}
  ]}
function renderPreflightList(s){
  const box=$("pf_list");if(!box||!s||!s.version)return;box.textContent="";
  const lbl={ok:["badge-ok","✔ Pronto"],wa:["badge-wa","⚠ Pendente"],op:["badge-op","○ Opcional"]};
  pfItems(s).forEach(it=>{const row=el("div","chk-item"),l=el("div","ci-l"),r=el("div","ci-r");l.append(el("b","",it.t),el("div","hint",it.d));r.append(el("span",lbl[it.st][0],lbl[it.st][1]));
    it.b.forEach(([t,fn,pri])=>{const b=el("button",pri?"pri":"",t);b.disabled=!!s.job_running;b.onclick=fn;r.append(b)});row.append(l,r);box.append(row)});
  $("pf_st").textContent=s.job_running?"⏳ Tarefa em andamento: "+s.job_name+"…":(s.essential_ready?"✔ O essencial (Lean + Mathlib) está pronto.":"⚠ Falta algo essencial — instale agora ou continue e instale depois.");
  $("pf_log_btn").hidden=!$("pf_log").textContent;
  if(s.job_running){$("pf_log").hidden=false;$("pf_log_btn").hidden=false;if($("jlog"))$("jlog").style.color="var(--tx)";if($("b_cancel_job"))$("b_cancel_job").hidden=false;if(!JOBPOLL)JOBPOLL=setInterval(pollJob,1200);pollJob()}
}
async function openPreflight(sIn){closeDialogs($("preflight"));if(!$("preflight").open)$("preflight").showModal();const s=(sIn&&sIn.version)?sIn:await refresh();renderPreflightList(s);$("pf_skip").checked=s.show_preflight===false}
$("preb").onclick=()=>openPreflight();$("b_open_pf").onclick=()=>{$("dlg").close();openPreflight()};
$("pf_cfg").onclick=()=>{$("preflight").close();openCfg()};
$("pf_log_btn").onclick=()=>{$("pf_log").hidden=!$("pf_log").hidden};
$("pf_go").onclick=async()=>{await api("/api/prefs",{show_preflight:!$("pf_skip").checked});$("preflight").close()};

// configurações expandidas (4 abas)
document.querySelectorAll(".ctabs button").forEach(b=>b.onclick=()=>{
  document.querySelectorAll(".ctabs button").forEach(x=>x.classList.toggle("on",x===b));
  document.querySelectorAll(".cpanel").forEach(p=>p.classList.toggle("on",p.id===b.dataset.ct));
});
function setModels(ids,sel,auto){const s=$("c_model");s.textContent="";s.append(new Option("Automático (sempre o mais recente)"+(auto?" — agora: "+auto:""),""));ids.forEach(i=>s.append(new Option(i,i)));if(sel&&!ids.includes(sel))s.append(new Option(sel,sel));s.value=sel||""}
let ABOUT_TXT="";
async function openAbout(){
  closeDialogs($("about"));if(!$("about").open)$("about").showModal();
  const T=$("ab_tbl");T.textContent="";const d=await api("/api/debug"),e=d.env||{},s=await api("/api/status");
  const rows=[["Versão do app",e.app||"?"],["Autor","Edvaldo Reis"],["Lean",s.lean||"não instalado"],["Mathlib",s.mathlib_ready?(s.mathlib_project+(s.auto_mathlib_olean?" · AutoMathlib.olean pré-compilado":"")):"não preparada"],
    ["Verificação",s.fast_check?"⚡ servidor Lean persistente":"clássica (um processo por verificação)"],["IA",s.ai?(s.ai+(s.ai_ready?"":" (modelo pendente)")):"desligada"],
    ["Python",e.python||"?"],["Sistema",e.os||"?"],["Pasta de trabalho",e.project||"?"],["Registro (log)",e.logfile||"?"]];
  rows.forEach(([k,v])=>{const tr=el("tr");tr.append(el("td","",k),el("td","",String(v)));T.append(tr)});
  ABOUT_TXT="QED Studio "+(e.app||"")+"\n"+rows.map(r=>r[0]+": "+r[1]).join("\n");
}
function closeDialogs(except){document.querySelectorAll("dialog[open]").forEach(d=>{if(d!==except)d.close()})}
async function openCfg(tab){
  closeDialogs($("dlg"));
  if(typeof tab==="string"){const b=document.querySelector('.ctabs [data-ct="'+tab+'"]');if(b)b.click()}
  if(!$("dlg").open)$("dlg").showModal();
  $("c_tm").textContent="⏳ Carregando estado atual…";
  const [c,s]=await Promise.all([api("/api/config"),refresh()]);
  if(c.error){$("c_tm").textContent="✖ "+c.error;return}
  renderStatusCards(s);
  $("c_ai").value=c.ai||"";$("c_ws").value=c.workspace||"";$("c_ml").checked=c.auto_mathlib!==false;
  $("c_pf").checked=c.show_preflight!==false;$("c_off").checked=!!c.offline_mode;$("c_proj").checked=!!c.projector_mode;
  $("c_fs").value=FS;$("c_fs_v").textContent=FS;$("c_lan").checked=!!c.share_lan;$("c_lan_ip").textContent="";
  $("c_key").value="";$("c_hk").textContent=c.has_key?"(chave salva ✔)":"(sem chave)";$("c_pm").textContent=$("c_tm").textContent="";
  setModels([],c.model);$("c_tm").textContent="";
}
$("cfg").onclick=openCfg;
$("app_ver").onclick=openAbout;$("ab_x").onclick=()=>$("about").close();$("ab_pf").onclick=()=>{$("about").close();openPreflight()};
$("ab_cp").onclick=async()=>{try{await navigator.clipboard.writeText(ABOUT_TXT);toast("Informações copiadas")}catch(e){toast("Selecione e copie o texto")}};$("c_x").onclick=()=>$("dlg").close();
$("b_inst_lean").onclick=()=>runJobAction({kind:"install"});
$("b_prep_ml").onclick=()=>runJobAction({kind:"mathlib",name:"mathlib_pronto"});
$("b_build_olean").onclick=()=>runJobAction({kind:"mathlib",olean_only:true});
$("b_cache_ml").onclick=()=>runJobAction({kind:"mathlib",cache_only:true});
$("b_cancel_job").onclick=()=>runJobAction({kind:"cancel"});
$("b_inst_ollama").onclick=()=>runJobAction({kind:"ollama"});
$("b_pull_model").onclick=()=>runJobAction({kind:"ollama"});
$("b_fetch_docs").onclick=()=>runJobAction({kind:"docs"});
$("b_seed_ex").onclick=async()=>{for(let i=0;i<EX.length;i++){const e=EX[i],p="exemplos/"+e[3]+".lean";await api("/api/file",{path:p,content:"-- "+e[0]+"\n-- "+e[1]+"\n"+e[2]+"\n"})}await loadTree();toast("Exemplos atualizados")};

$("c_parse").onclick=async()=>{const r=await api("/api/curl",{text:$("c_curl").value});if(r.error){$("c_pm").textContent=r.error;return}$("c_pm").textContent="Provedor: "+(r.ai||"personalizado")+(r.has_key?" · chave OK ✔":" · informe a chave abaixo");$("c_ai").value=r.ai||"";$("c_hk").textContent=r.has_key?"(chave salva ✔)":"(sem chave)";refresh()};
async function saveCfg(quiet){
  const w=$("c_ws").value.trim(),ch=w&&w!==WS;
  const projOn=$("c_proj").checked;
  const r=await api("/api/config",{ai:$("c_ai").value,model:$("c_model").value,key:$("c_key").value.trim(),workspace:w,
    auto_mathlib:$("c_ml").checked,show_preflight:$("c_pf").checked,offline_mode:$("c_off").checked,projector_mode:projOn,share_lan:$("c_lan").checked});
  if(r.error){$("c_tm").textContent=r.error;return false}
  if(projOn!==PROJ)applyProjector(projOn,false);
  $("c_key").value="";await refresh();$("c_hk").textContent="";
  if(ch){F=[];cur=-1;await loadTree();show();if(TREE.length){const first=TREE.find(x=>!(typeof x==="object"&&x.protected));if(first)openFile(typeof first==="string"?first:first.path)}}
  else if(cur>=0)check();
  if(!quiet)$("dlg").close();return true;
}
$("c_ok").onclick=()=>saveCfg(false);
$("c_fs").oninput=()=>{applyFs(+$("c_fs").value);api("/api/prefs",{fs:FS});$("c_fs_v").textContent=FS};
$("c_ml").onchange=()=>toggleMathlib($("c_ml").checked);
$("c_fast").onchange=async()=>{await api("/api/prefs",{fast_check:$("c_fast").checked});await refresh();toast($("c_fast").checked?"⚡ Verificação rápida ativada":"Verificação clássica (um processo por verificação)");if(cur>=0)check()};
$("b_open_stu").onclick=()=>{$("dlg").close();openStudio("prof","live")};
$("b_lnk").onclick=async()=>{const r=await api("/api/shortcuts",{desktop:true,startmenu:true});toast(r.ok?"📌 Atalhos criados ("+r.made.length+")":"✖ "+r.error)};
$("c_list").onclick=async()=>{if(!await saveCfg(true))return;const r=await api("/api/models",{});if(r.error){$("c_tm").textContent=r.error;return}setModels(r.models,$("c_model").value,r.auto);$("c_tm").textContent=r.models.length+" modelos"};
$("c_test").onclick=async()=>{if(!await saveCfg(true))return;$("c_tm").textContent="Testando…";const a=await api("/api/ai",{prompt:"Responda apenas: ok"});$("c_tm").textContent=a.text?"✔ IA respondeu: "+a.text.slice(0,60):"✖ "+a.error};

// Modo Projetor rápido
function toggleProjector(){applyProjector(!PROJ,true);toast(PROJ?"📽 Modo Projetor: fonte "+PROJ_FS+"px · A−/A+ no topo · Alt+P para sair":"Modo normal restaurado")}
$("prjb").onclick=toggleProjector;$("pj_x").onclick=toggleProjector;
let PJ_PREV_THEME=null;
function pjThemeLbl(){$("pj_t").textContent=document.documentElement.dataset.theme==="claro"?"🌙 Escuro":"☀ Claro"}
$("pj_t").onclick=()=>{const t=document.documentElement.dataset.theme;if(t!=="claro"){PJ_PREV_THEME=t;setTheme("claro")}else setTheme(PJ_PREV_THEME&&PJ_PREV_THEME!=="claro"?PJ_PREV_THEME:"aurora");pjThemeLbl()};
$("pj_m").onclick=()=>setFs(PROJ_FS-2);$("pj_p").onclick=()=>setFs(PROJ_FS+2);

// debug
const full=()=>REP+"\n\n== ARQUIVO ATUAL ("+(cur>=0?F[cur].p:"nenhum")+") ==\n"+code.value;
async function loadDbg(testing){const o=$("d_out");o.textContent="Carregando…";let t="";if(testing)t+="== TESTE ==\n"+JSON.stringify(await api("/api/selftest",{}),null,2)+"\n\n";const d=await api("/api/debug");if(d.error){o.textContent="Falha: "+d.error;return}t+="== AMBIENTE ==\n"+JSON.stringify(d.env,null,2)+"\n\n== ÚLTIMA EXECUÇÃO DO LEAN ==\n"+JSON.stringify(d.last,null,2)+"\n\n== LOG ==\n"+d.log.join("\n");REP=t;o.textContent=t}
$("d_test").onclick=()=>loadDbg(true);$("d_ref").onclick=()=>loadDbg();
$("d_cp").onclick=async()=>{try{await navigator.clipboard.writeText(full());$("d_m").textContent="Copiado! Cole na conversa."}catch(e){$("d_m").textContent="Selecione o texto e copie."}};
$("d_dl").onclick=()=>{const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([full()],{type:"text/plain"}));a.download="relatorio-qed-studio.txt";a.click()};
const clog=m=>api("/api/log",{msg:m});addEventListener("error",e=>clog("JS: "+e.message+" linha "+e.lineno));addEventListener("unhandledrejection",e=>clog("JS promessa: "+e.reason));
$("qt").onclick=async()=>{await api("/api/quit",{});document.body.textContent="QED Studio encerrado. Pode fechar esta janela."};

// ===== autocompletar, dicas ao vivo e Antes -> Depois no Objetivo =====
const SN={intro:"intro ${1:x}",exact:"exact ${1:h}",apply:"apply ${1:lema}",rw:"rw [${1:h}]",nlinarith:"nlinarith [${1:sq_nonneg (a - b)}]",cases:"cases ${1:h} with\n| inl ${2:h1} => ${3:sorry}\n| inr ${4:h2} => ${5:sorry}",rcases:"rcases ${1:h} with ⟨${2:x}, ${3:hx}⟩",obtain:"obtain ⟨${1:x}, ${2:hx}⟩ := ${3:h}",induction:"induction ${1:n} with\n| zero => ${2:simp}\n| succ ${3:k} ih => ${4:omega}",use:"use ${1:x}",have:"have ${1:h} : ${2:P} := by\n  ${3:sorry}",show:"show ${1:P}",calc:"calc ${1:a} = ${2:b} := by ${3:sorry}\n  _ = ${4:c} := by ${5:sorry}",by_contra:"by_contra ${1:h}",push_neg:"push_neg at ${1:h}",contrapose:"contrapose! ${1:h}",specialize:"specialize ${1:h} ${2:x}",unfold:"unfold ${1:f}",ext:"ext ${1:x}",refine:"refine ⟨${1:?_}, ${2:?_}⟩",exists:"exists ${1:x}",constructor:"constructor\n· ${1:sorry}\n· ${2:sorry}",rintro:"rintro ⟨${1:a}, ${2:b}⟩"};
const CMD=[["theorem","theorem ${1:nome} (${2:a b : Nat}) : ${3:a + b = b + a} := by\n  ${4:omega}","Declara um teorema e abre a prova com by."],["lemma","lemma ${1:nome} (${2:a b : Nat}) : ${3:a + b = b + a} := by\n  ${4:omega}","Como theorem (Mathlib ativo)."],["example","example : ${1:2 + 2 = 4} := by\n  ${2:decide}","Prova sem nome, boa para testar."],["def","def ${1:nome} (${2:n : Nat}) : ${3:Nat} :=\n  ${4:n + n}","Define uma função ou valor."],["structure","structure ${1:Nome} where\n  ${2:campo} : ${3:Nat}","Agrupa campos, como um registro."],["class","class ${1:GrupoSimples} (G : Type*) where\n  ${2:op} : G → G → G","Declara uma classe de estrutura algébrica."],["#eval","#eval ${1:2 + 2}","Calcula e mostra o resultado."],["#check","#check ${1:Nat.add_comm}","Mostra o tipo de algo."]];
const LEM=[["Nat.add_comm","a + b = b + a (naturais)"],["Nat.add_assoc","(a + b) + c = a + (b + c)"],["Nat.mul_comm","a * b = b * a"],["Nat.zero_add","0 + n = n"],["Nat.add_zero","n + 0 = n"],["Nat.le_refl","n ≤ n"],["Nat.le_trans","a ≤ b → b ≤ c → a ≤ c"],["Nat.dvd_add","d ∣ a → d ∣ b → d ∣ a + b"],["Nat.strong_induction_on","Princípio de indução forte nos naturais"],["And.intro","prova p ∧ q a partir de p e de q"],["And.left","tira p de p ∧ q (h.1)"],["And.right","tira q de p ∧ q (h.2)"],["Or.inl","prova p ∨ q a partir de p"],["Or.inr","prova p ∨ q a partir de q"],["Iff.intro","prova p ↔ q com as duas direções"],["Exists.intro","prova ∃ x, P x dando o x"],["Function.Injective","∀ {a b}, f a = f b → a = b"],["Function.Surjective","∀ y, ∃ x, f x = y"],["ContinuousAt","Limite de f em x igual a f x"],["HasDerivAt","Derivada f' de f no ponto x"],["mul_comm","a * b = b * a (Mathlib)"],["add_comm","a + b = b + a (Mathlib)"],["add_assoc","(a + b) + c = a + (b + c) (Mathlib)"],["le_refl","a ≤ a (Mathlib)"],["le_trans","a ≤ b → b ≤ c → a ≤ c (Mathlib)"],["sq_nonneg","0 ≤ a ^ 2 (Mathlib)"],["abs_nonneg","0 ≤ |a| (Mathlib)"],["abs_add_le","|a + b| ≤ |a| + |b| (Mathlib)"],["abs_sub_comm","|a - b| = |b - a| (Mathlib)"],["norm_sub_rev","‖x - y‖ = ‖y - x‖ (Mathlib)"],["mul_left_cancel","a * b = a * c → b = c em grupo/anel"],["mul_inv_cancel","a * a⁻¹ = 1 em grupo"]];
const PH=/\$\{\d+:([^}]*)\}/g;
let AC={on:false,items:[],i:0,w:"",nav:false},SNIP=null,LASTGOAL="",GL=0,GT=null;
const goalOn=()=>document.querySelector("#ptabs [data-p=goal]").classList.contains("on");
function acItems(w){const q=w.toLowerCase(),L=[];
if(w[0]==="\\"){const k=q.slice(1);return S.filter(a=>a[0].toLowerCase().startsWith(k)).slice(0,8).map(a=>({l:a[1]+"  \\"+a[0],d:a[2],t:"símbolo",sn:a[1]}))}
T.forEach(t=>t[0].split("/").forEach(n=>{if(/^[a-z_!?]+$/.test(n))L.push({l:n,d:t[1].split("\n")[0],t:"tática",x:t[2],sn:SN[n]||n})}));
CMD.forEach(c=>L.push({l:c[0],d:c[1].split("\n")[0].replace(PH,"$1"),t:"comando",x:c[2],sn:c[1]}));
LEM.forEach(c=>L.push({l:c[0],d:c[1],t:"lema",sn:c[0]}));
const sc=x=>{const l=x.l.toLowerCase();return l.startsWith(q)?0:l.includes(q)?1:9},rk={"tática":0,"comando":1,"lema":2};
return L.filter(x=>sc(x)<9&&x.l!==w).sort((a,b)=>sc(a)-sc(b)||rk[a.t]-rk[b.t]).slice(0,8)}
function acClose(){AC.on=false;$("ac").hidden=true;hint()}
function acUpdate(){if(code.readOnly){acClose();return}const p=code.selectionStart,t=code.value.slice(0,p),m=t.match(/(\\[A-Za-z0-9_<>\-]*|#?[A-Za-z_][A-Za-z0-9_.'!?]*)$/);
if(!m||code.selectionEnd!==p||cur<0||t.split("\n").pop().includes("--")||(m[0][0]!=="\\"&&m[0].length<2)){acClose();return}
const items=acItems(m[0]);if(!items.length){acClose();return}AC={on:true,items,i:0,w:m[0],nav:false};acRender(p)}
function acRender(p){const box=$("ac"),pre=code.value.slice(0,p).split("\n"),ln=pre.length-1,col=pre[ln].length,c=cw();
box.textContent="";AC.items.forEach((it,i)=>{const d=el("div","ai"+(i===AC.i?" on":""));d.append(el("b","",it.l),el("span","",it.d||""),el("small","",it.t));d.onmousedown=e=>{e.preventDefault();AC.i=i;acAccept()};box.append(d)});
const sel=AC.items[AC.i];if(sel&&sel.x)box.append(el("div","ax",sel.x));$("sh").hidden=true;box.hidden=false;
const x=14+col*c-code.scrollLeft,y=12+(ln+1)*LH-code.scrollTop,W=$("ed").clientWidth,H=$("ed").clientHeight;
box.style.left=Math.max(4,Math.min(x,W-box.offsetWidth-8))+"px";box.style.top=(y+box.offsetHeight>H?Math.max(4,y-LH-box.offsetHeight):y)+"px"}
function acAccept(){const it=AC.items[AC.i];if(!it)return;const p=code.selectionStart;AC.on=false;$("ac").hidden=true;snipInsert(it.sn||it.l,p-AC.w.length,p)}
function snipInsert(sn,a,b){const t=code.value,ls=t.lastIndexOf("\n",a-1)+1,ind=(t.slice(ls).match(/^[ \t]*/)||[""])[0];sn=sn.replace(/\n/g,"\n"+ind);
let out="",ph=[],last=0,m,seen={};const re=/\$\{(\d+):([^}]*)\}/g;
while((m=re.exec(sn))){out+=sn.slice(last,m.index);if(!seen[m[1]]){seen[m[1]]=1;ph.push([+m[1],out.length,out.length+m[2].length])}out+=m[2];last=re.lastIndex}
out+=sn.slice(last);ph.sort((x,y)=>x[0]-y[0]);put(a,b,out);
if(ph.length){SNIP={r:ph.map(x=>[x[1]+a,x[2]+a]),i:0,len:code.value.length};code.setSelectionRange(SNIP.r[0][0],SNIP.r[0][1])}else{SNIP=null;const n=a+out.length;code.setSelectionRange(n,n)}code.focus();edited()}
function snipShift(){if(!SNIP)return;const d=code.value.length-SNIP.len;if(!d)return;SNIP.len=code.value.length;const p=code.selectionStart,r=SNIP.r;r[SNIP.i][1]+=d;for(let k=SNIP.i+1;k<r.length;k++){r[k][0]+=d;r[k][1]+=d}if(p<r[SNIP.i][0]||p>r[SNIP.i][1])SNIP=null}
function snipNext(){if(SNIP.i<SNIP.r.length-1){SNIP.i++;const r=SNIP.r[SNIP.i];code.setSelectionRange(r[0],r[1])}else{const r=SNIP.r[SNIP.i];code.setSelectionRange(r[1],r[1]);SNIP=null}}
function acKey(e){
if(AC.on){if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();AC.nav=true;AC.i=(AC.i+(e.key==="ArrowDown"?1:-1)+AC.items.length)%AC.items.length;acRender(code.selectionStart);return true}
if(e.key==="Tab"||(e.key==="Enter"&&AC.nav)){e.preventDefault();acAccept();return true}
if(e.key==="Escape"){acClose();SNIP=null;return true}if(e.key==="Enter")acClose();return false}
if(SNIP&&e.key==="Tab"){e.preventDefault();snipNext();return true}
if(SNIP&&e.key==="Escape"){SNIP=null;return true}return false}
const HELP={};T.forEach(t=>t[0].split("/").forEach(n=>HELP[n]=[t[1],t[2],t[3]]));CMD.forEach(c=>HELP[c[0]]=[c[1].replace(PH,"$1"),c[2],""]);LEM.forEach(c=>HELP[c[0]]=[c[0],c[1],""]);
function hint(){const sh=$("sh");if(cur<0||AC.on){sh.hidden=true;return}const p=code.selectionStart,t=code.value,ls=t.lastIndexOf("\n",p-1)+1,e=t.indexOf("\n",p),line=t.slice(ls,e<0?t.length:e),col=p-ls;let best=null;
line.replace(/#?[A-Za-z_][A-Za-z0-9_.!?']*/g,(w,i)=>{if(i<=col&&HELP[w])best=w;return w});if(!best){sh.hidden=true;return}
const h=HELP[best];sh.textContent="";sh.append(el("b","",best),el("span","",h[1]),el("pre","",h[0]));if(h[2])sh.append(el("small","","Ex.: "+h[2].split("\n")[0]));sh.hidden=false}
function gl(){const l=code.value.slice(0,code.selectionStart).split("\n").length;if(l!==GL){GL=l;if($("live").checked&&goalOn()){clearTimeout(GT);GT=setTimeout(()=>goal(true),900)}}}
function suggest(g){const i=g.indexOf("⊢"),hy=i>=0?g.slice(0,i):"",gl=(i>=0?g.slice(i+1):g).trim().split("\n")[0],L=[],add=(n,w)=>{if(!L.some(x=>x[0]===n))L.push([n,w])};
if(/^∀|^¬|→/.test(gl))add("intro","Traz variáveis ou premissas para as hipóteses.");
if(/∧|↔/.test(gl))add("constructor","Divide a meta em duas partes.");
if(/∨/.test(gl)){add("left","Prova o lado esquerdo.");add("right","Prova o lado direito.")}
if(/^∃/.test(gl))add("use","Apresenta um exemplo concreto.");
if(/=/.test(gl)&&!/[≤<>≥]/.test(gl)){add("rfl","Igualdade por definição.");add("simp","Simplifica.");add("omega","Aritmética com inteiros/naturais.");add("ring","Identidades em anéis/reais.")}
if(/[≤<≥>≠]/.test(gl)){add("omega","Desigualdades em ℕ/ℤ.");add("linarith","Desigualdades lineares.");add("nlinarith","Desigualdades não lineares.")}
if(/∨/.test(hy))add("cases","Separa os casos de um OU.");
if(/∧/.test(hy))add("obtain","Desestrutura um E.");
add("exact?","Busca lema que fecha a meta.");return L}
function snipAtCaret(sn){if(cur<0||code.readOnly)return;const t=code.value,p=code.selectionStart,ls=t.lastIndexOf("\n",p-1)+1,e=t.indexOf("\n",p),end=e<0?t.length:e,line=t.slice(ls,end);
if(line.trim())snipInsert("\n"+(/\bby\s*$/.test(line)?"  ":"")+sn,end,end);else snipInsert(sn,p,p)}
function sugg(P){const L=suggest(LASTGOAL);if(!L.length)return;P.append(el("div","h","Sugestões para esta meta (clique para inserir)"));const w=el("div","sg");
L.forEach(([n,why])=>{const b=el("button","",n);b.title=why;b.onclick=()=>snipAtCaret(SN[n]||n);w.append(b)});P.append(w)}

// ===== temas, fonte, objetivo Antes -> Depois, exemplos, paleta =====
const THEMES=[["aurora","Aurora"],["meianoite","Meia-noite"],["floresta","Floresta"],["solar","Pôr do sol"],["neon","Neon"],["claro","Claro"]];
const EX=[["Soma comutativa","O omega resolve contas com números.","theorem soma_comm (a b : Nat) : a + b = b + a := by\n  omega","ex1_soma"],
["E (∧)","Provar um 'e' com constructor.","theorem e_troca (p q : Prop) (h : p ∧ q) : q ∧ p := by\n  constructor\n  · exact h.2\n  · exact h.1","ex2_e"],
["Para todo (∀)","Use intro para pegar um valor qualquer.","theorem n_mais_zero : ∀ n : Nat, n + 0 = n := by\n  intro n\n  rfl","ex3_paratodo"],
["Ou (∨) por casos","cases separa os dois casos do 'ou'.","theorem ou_troca (p q : Prop) (h : p ∨ q) : q ∨ p := by\n  cases h with\n  | inl hp => exact Or.inr hp\n  | inr hq => exact Or.inl hq","ex4_ou"],
["Indução","Prova para todo n: caso base e passo.","theorem zero_soma (n : Nat) : 0 + n = n := by\n  induction n with\n  | zero => rfl\n  | succ k ih => omega","ex5_inducao"],
["Reais e ring (Mathlib)","Funciona direto sem import quando o Mathlib está ativo.","theorem quad_soma (x y : ℝ) : (x + y) ^ 2 = x ^ 2 + 2 * x * y + y ^ 2 := by\n  ring","ex6_reais_ring"]];
function toast(t,undoFn){const e=$("toast");e.textContent=t;e.style.pointerEvents=undoFn?"auto":"none";if(undoFn){const a=document.createElement("a");a.textContent="Desfazer";a.onclick=()=>{e.classList.remove("on");undoFn()};e.append(a)}e.classList.add("on");clearTimeout(toast.t);toast.t=setTimeout(()=>e.classList.remove("on"),undoFn?7000:3200)}
function side(v){if($("app").classList.contains("noside"))$("app").classList.remove("noside");document.querySelector('#act [data-v="'+v+'"]').click()}
function applyTheme(t){document.documentElement.dataset.theme=t;$("c_th").value=t}
function setTheme(t){applyTheme(t);api("/api/prefs",{theme:t});toast("Tema: "+(THEMES.find(x=>x[0]===t)||[0,t])[1])}
let PROJ=false,PROJ_FS=22,PROJ_SAVED=null;
if(document.fonts&&document.fonts.ready)document.fonts.ready.then(()=>{CWV=0;gut()});
// Um único lugar define o tamanho da fonte do editor: o JS precisa saber a altura da linha (LH)
// para posicionar erros, resultados (#eval), sublinhados e o destaque da linha atual.
function renderFs(){const f=PROJ?PROJ_FS:FS;LH=Math.round(f*(PROJ?1.6:1.65));CWV=0;const r=document.documentElement.style;r.setProperty("--fs",f+"px");r.setProperty("--lh",LH+"px");if($("pj_v"))$("pj_v").textContent=f+"px";gut();if(typeof pos==="function"&&cur>=0)pos()}
function applyFs(n){FS=Math.max(11,Math.min(26,n));renderFs()}
function curFs(){return PROJ?PROJ_FS:FS}
function setFs(n){if(PROJ){PROJ_FS=Math.max(16,Math.min(40,n));renderFs();api("/api/prefs",{proj_fs:PROJ_FS})}else{applyFs(n);api("/api/prefs",{fs:FS})}}
function applyProjector(on,persist){
  const was=PROJ;PROJ=!!on;document.body.classList.toggle("proj",PROJ);const app=$("app");
  if(PROJ&&!was){PROJ_SAVED={noside:app.classList.contains("noside"),nochat:app.classList.contains("nochat")};app.classList.add("noside","nochat")}
  else if(!PROJ&&was&&PROJ_SAVED){app.classList.toggle("noside",PROJ_SAVED.noside);app.classList.toggle("nochat",PROJ_SAVED.nochat);PROJ_SAVED=null}
  $("proj_bar").hidden=!PROJ;if(typeof pjThemeLbl==="function")pjThemeLbl();$("prjb").classList.toggle("on",PROJ);if($("c_proj"))$("c_proj").checked=PROJ;
  renderFs();requestAnimationFrame(()=>{CWV=0;gut()});
  if(persist)api("/api/prefs",{projector_mode:PROJ});
}
async function loadPrefs(){
  const c=await api("/api/config");
  applyTheme(c.theme||"aurora");PROJ_FS=Math.max(16,Math.min(40,c.proj_fs||22));applyFs(c.fs||14);
  PROG=c.progress||{};AUTOML=c.auto_mathlib!==false;HIDDEN=c.hidden_files||[];
  applyProjector(!!c.projector_mode,false);
  rankUpd();
  return c;
}
$("thb").onclick=()=>{const i=THEMES.findIndex(x=>x[0]===document.documentElement.dataset.theme);setTheme(THEMES[(i+1)%THEMES.length][0])};
$("c_th").onchange=()=>setTheme($("c_th").value);$("fm").onclick=()=>setFs(curFs()-(PROJ?2:1));$("fp").onclick=()=>setFs(curFs()+(PROJ?2:1));
function outline(){const o=$("outline");o.textContent="";if(cur<0)return;code.value.split("\n").forEach((l,i)=>{const m=l.match(/^\s*(theorem|lemma|def|example|instance|structure|inductive|class|namespace|abbrev)\s*([^\s:({\[]+)?/);if(m){const d=el("div","f",({theorem:"𝑇  ",lemma:"𝑇  ",def:"ƒ  ",example:"⊢  ",structure:"▣  ",inductive:"▣  ",class:"◈  "}[m[1]]||"•  ")+(m[2]||m[1]));d.onclick=()=>jump(i+1,0);o.append(d)}});if(!o.children.length)o.append(el("div","hint","Nenhum teorema ou definição ainda."))}

function goalDiff(prev,curT){
  const norm=t=>t.split("\n").map(x=>x.replace(/\s+$/,"")).filter(x=>x.trim());
  const a=norm(prev),b=norm(curT),A=new Set(a),B=new Set(b),rem=a.filter(x=>!B.has(x)).length,add=b.filter(x=>!A.has(x)).length,w=el("div");
  w.append(el("div","dsum",rem||add?"Antes → Depois desta linha: "+rem+" linha(s) saíram (−) e "+add+" entraram (+).":"Antes → Depois: esta linha não mudou o estado da prova."));
  if(!rem&&!add)return w;
  const col=(title,lines,other,cls,mark)=>{const c=el("div","dcol");c.append(el("div","h",title));lines.forEach(l=>{const ch=!other.has(l);c.append(el("div","dl "+(ch?cls:"same"),(ch?mark:"  ")+l))});if(!lines.length)c.append(el("div","dl same","(nenhuma meta — prova concluída)"));return c};
  const box=el("div","diff");box.append(col("Antes desta linha",a,B,"del","− "),col("Depois desta linha",b,A,"add","+ "));w.append(box);return w}
function renderGoalBlocks(P,goals){goals.forEach(b=>{const i=b.indexOf("⊢"),c=el("div","gl"),hy=i>=0?b.slice(0,i):b;if(hy.trim())c.append(el("pre","gh",hy.trim()));if(i>=0){const g=el("div","gg");g.append(el("b","","⊢ "),el("span","",b.slice(i+1).trim()));c.append(g)}P.append(c)})}
async function goalFast(silent){
  const ln=code.value.slice(0,code.selectionStart).split("\n").length,f=F[cur];
  const r=await api("/api/goal",{path:f.p,code:code.value,line:ln});
  if(!r.ok||F[cur]!==f)return false;
  const P=$("gbody");P.textContent="";
  if(r.after==null){P.append(el("div","hint","Coloque o cursor numa linha de tática (depois de by) para ver as hipóteses, o Antes → Depois e o que falta provar."));LASTGOAL="";return true}
  const fmt=g=>g==null?"":(g.length?g.join("\n\n"):"(nenhuma meta — prova concluída)");
  if(r.before!=null)P.append(goalDiff(fmt(r.before),fmt(r.after)));
  P.append(el("div","h","Estado depois da linha "+ln+" ⚡"));
  if(!r.after.length){P.append(el("div","verdict ok","✔ Nenhuma meta restante: a prova termina aqui."));LASTGOAL="";return true}
  renderGoalBlocks(P,r.after.map(g=>g.replace(/^case [^\n]*\n/,m=>m)));
  LASTGOAL=r.after.join("\n\n");sugg(P);return true}
async function goal(silent){
  if(cur<0)return;
  if(!silent)document.querySelector("[data-p=goal]").click();
  if(FAST){if(!$("gbody").children.length)$("gbody").textContent="⏳ Lendo o objetivo…";try{if(await goalFast(silent))return}catch(e){}}
  const ls=code.value.split("\n"),ln=code.value.slice(0,code.selectionStart).split("\n").length,line=ls[ln-1]||"";
  const ind0=(line.match(/^\s*/)||[""])[0];let ind=ind0;if(/\bby\s*$/.test(line))ind+="  ";
  const lsAfter=ls.slice();lsAfter.splice(ln,0,ind+"trace_state");
  const lsBefore=ln>1&&line.trim()?ls.slice():null;
  if(lsBefore)lsBefore.splice(ln-1,0,ind0+"trace_state");
  if(!silent)document.querySelector("[data-p=goal]").click();
  const P=$("gbody");P.textContent="⏳ Lendo o objetivo…";
  const [dAfter,dBefore]=await Promise.all([api("/api/check",{path:F[cur].p,scratch:true,code:lsAfter.join("\n")}),lsBefore?api("/api/check",{path:F[cur].p,scratch:true,code:lsBefore.join("\n")}):Promise.resolve(null)]);
  P.textContent="";
  if(dAfter.error){P.append(el("div","pb error",dAfter.error));return}
  const ms=(dAfter.messages||[]).filter(m=>m.line===ln+1&&m.sev!=="error");
  if(!ms.length){P.append(el("div","hint","Coloque o cursor dentro de uma prova (após by) e clique em “Objetivo aqui”."));return}
  const prevMs=dBefore?(dBefore.messages||[]).filter(m=>m.line===ln&&m.sev!=="error"):[];
  const prevGoalTxt=prevMs.map(m=>m.text).join("\n").trim(),curGoalTxt=ms.map(m=>m.text).join("\n").trim();
  if(prevGoalTxt)P.append(goalDiff(prevGoalTxt,curGoalTxt));
  P.append(el("div","h","Estado depois da linha "+ln));
  ms.forEach(m=>m.text.split(/\n\n+/).forEach(b=>{const i=b.indexOf("⊢"),c=el("div","gl"),hy=i>=0?b.slice(0,i):b;if(hy.trim())c.append(el("pre","gh",hy.trim()));if(i>=0){const g=el("div","gg");g.append(el("b","","⊢ "),el("span","",b.slice(i+1).trim()));c.append(g)}P.append(c)}));
  LASTGOAL=curGoalTxt;sugg(P);
}
$("goalb").onclick=()=>goal();
function rex(){const l=$("exl");l.textContent="";EX.forEach((e,i)=>{const c=el("div","card"),b=el("button","pri","Abrir");b.style.marginTop="6px";b.onclick=()=>openEx(i);c.append(el("h3","",e[0]),el("div","hint",e[1]),el("pre","",e[2]),b);l.append(c)})}rex();
async function openEx(i){const e=EX[i],p="exemplos/"+e[3]+".lean";await api("/api/file",{path:p,content:"-- "+e[0]+"\n-- "+e[1]+"\n"+e[2]+"\n"});OPEN_DIRS.add("exemplos");await loadTree();await openFile(p);side("files");toast("Exemplo aberto: "+e[0])}

let PAL=[];
function cmds(){return[["▶ Verificar arquivo","Ctrl+Enter",saveCheck],["🩺 Check-up do ambiente","",openPreflight],["ℹ Sobre o QED Studio (versão)","v"+(document.getElementById("app_ver").textContent.slice(1)),openAbout],["📽 Alternar Modo Projetor","Alt+P",toggleProjector],["● Alternar Mathlib automático","",()=>toggleMathlib()],["🎯 Mostrar objetivo no cursor","Ctrl+.",goal],["🎓 Sala de Aula (professor e aluno)","",()=>openStudio()],["📡 Sala de Aula: painel ao vivo da turma","",()=>openStudio("prof","live")],["🎒 Entrar numa aula (aluno)","",()=>openStudio("aluno","aula")],["＋ Novo arquivo","",()=>{side("files");$("nf").focus()}],["✦ Mostrar/ocultar IA","",()=>$("tg").click()],["⚙ Configurações","",openCfg],["🐞 Abrir Debug","",()=>document.querySelector("[data-p=dbg]").click()],["⌨ Atalhos de teclado","",()=>$("keys").showModal()],["🎮 Abrir a Aventura Lean","",gameOpen],...THEMES.map(t=>["🎨 Tema: "+t[1],"",()=>setTheme(t[0])]),...EX.map((e,i)=>["📘 Exemplo: "+e[0],"",()=>openEx(i)]),...T.map(t=>["⚡ Tática: "+t[0],t[2],()=>ins(t[3]+"\n")]),...LEM.map(l=>["📐 Lema Mathlib: "+l[0],l[1],()=>ins(l[0])]),...S.map(a=>["∀ Símbolo "+a[1]+"  "+a[2],"\\"+a[0],()=>ins(a[1])])]}
function rpal(){const q=$("pq").value.toLowerCase(),l=$("pl");l.textContent="";PAL.filter(c=>!q||c[0].toLowerCase().includes(q)||(c[1]||"").toLowerCase().includes(q)).slice(0,45).forEach((c,i)=>{const d=el("div","pi"+(i?"":" on"));d.append(el("span","",c[0]),el("span","hint",c[1]));d.onclick=()=>{$("pal").close();c[2]()};l.append(d)})}
function openPal(){PAL=cmds();$("pq").value="";rpal();$("pal").showModal();$("pq").focus()}
$("pbt").onclick=openPal;$("pq").oninput=rpal;
$("pq").addEventListener("keydown",e=>{const it=[...$("pl").children],i=it.findIndex(x=>x.classList.contains("on"));if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();const j=Math.max(0,Math.min(it.length-1,i+(e.key==="ArrowDown"?1:-1)));it.forEach((x,k)=>x.classList.toggle("on",k===j));it[j].scrollIntoView({block:"nearest"})}else if(e.key==="Enter"&&it[i]){e.preventDefault();it[i].click()}});
document.addEventListener("keydown",e=>{const c=e.ctrlKey||e.metaKey;if(c&&(e.key==="k"||(e.shiftKey&&e.key.toLowerCase()==="p"))){e.preventDefault();openPal()}else if(c&&e.key.toLowerCase()==="b"){e.preventDefault();$("app").classList.toggle("noside")}else if(c&&e.key==="."){e.preventDefault();goal()}else if(c&&(e.key==="="||e.key==="+")){e.preventDefault();setFs(curFs()+(PROJ?2:1))}else if(c&&e.key==="-"){e.preventDefault();setFs(curFs()-(PROJ?2:1))}else if(e.altKey&&!c&&e.key.toLowerCase()==="p"){e.preventDefault();toggleProjector()}});
$("w_new").onclick=()=>{side("files");$("nf").focus()};$("w_ex").onclick=()=>side("ex");$("w_ai").onclick=()=>openCfg("ct_ai");$("w_pal").onclick=openPal;
$("rz").onmousedown=e=>{e.preventDefault();const mv=ev=>{document.documentElement.style.setProperty("--ph",Math.max(120,Math.min(innerHeight*0.7,innerHeight-28-ev.clientY))+"px");sync()},up=()=>{removeEventListener("mousemove",mv);removeEventListener("mouseup",up)};addEventListener("mousemove",mv);addEventListener("mouseup",up)};
$("k_x").onclick=()=>$("keys").close();

// ===== Aventura Lean (6 mundos base + 5 novos módulos + trilhas personalizadas + revisão rápida + sessões) =====
const RANKS=[[0,"Aprendiz","🌱"],[80,"Explorador","🧭"],[200,"Demonstrador","📐"],[350,"Algebrista","∑"],[520,"Analista","∫"],[720,"Geômetra","🌐"],[950,"Mestre QED","🦉"]];
const BASE_WORLDS=[
{n:"Primeiros Passos",e:"🌱",c:"#4ade80",d:"Como o Lean pensa: valores, tipos e comandos básicos",m:[
{id:"m1",t:"📖 Guia: O que é o Lean?",xp:10,k:"lesson",s:"O Lean é um **assistente de verificação matemática**. Cada expressão tem um **tipo** (como `Nat` para naturais ou `Bool` para verdadeiro/falso).",
cards:[{h:"1. Comandos de exploração (#)",b:"• `#eval expr` → calcula e mostra o valor.\n• `#check expr` → mostra o **tipo**.",ex:"#eval 2 + 2\n#check (5 : Nat)"}],why:"Você já distingue valor (`#eval`) de tipo (`#check`)!"},
{id:"m2",t:"Olá, Lean! (#eval)",xp:15,k:"code",s:"Use `#eval` para calcular expressões.",ex:"#eval 2 + 2",goal:"Escreva `#eval 3 * 7`.",start:"#eval 2 + 2\n\n",req:["#eval"],must:"3\\s*\\*\\s*7",mustMsg:"Escreva `#eval 3 * 7`.",chk:["out","21"],hints:["Digite `#eval 3 * 7`."],sol:"#eval 2 + 2\n\n#eval 3 * 7\n"},
{id:"m3",t:"Valor vs. Tipo",xp:15,k:"quiz",s:"`#eval` calcula; `#check` mostra o tipo.",q:"Qual comando mostra o tipo de `5`?",o:["`#eval 5`","`#check 5`","`#type 5`"],a:1,why:"`#check 5` exibe o tipo de `5`."},
{id:"m4",t:"Criando funções (def)",xp:20,k:"code",s:"Defina `dobro` para `Nat`.",ex:"def dobro (n : Nat) : Nat := n + n",goal:"Defina `dobro` de modo que `dobro 8 = 16` e `dobro 21 = 42`.",start:"def dobro (n : Nat) : Nat := sorry\n\n#eval dobro 8\n#eval dobro 21\n",req:["def dobro","(n : Nat)",": Nat :=","#eval dobro 8","#eval dobro 21"],chk:["out","16","42"],hints:["Troque `sorry` por `n * 2`."],sol:"def dobro (n : Nat) : Nat := n * 2\n\n#eval dobro 8\n#eval dobro 21\n"}]},

{n:"Símbolos e Estrutura das Proposições",e:"🔤",c:"#f472b6",d:"Leitura de símbolos lógicos, hipóteses e meta ⊢",m:[
{id:"m5",t:"📖 Guia: Alfabeto Lógico",xp:15,k:"lesson",s:"Digite `\\` + nome + espaço para inserir símbolos no editor.",
tbl:[["→","\\to","Implica","p → q"],["∧","\\and","E","p ∧ q"],["∨","\\or","Ou","p ∨ q"],["¬","\\not","Não","¬ p"],["∀","\\forall","Para todo","∀ n, ..."],["∃","\\exists","Existe","∃ n, ..."],["⊢","\\vdash","Meta atual","⊢ Q"]],why:"Use a aba ∀ na barra lateral quando precisar consultar."},
{id:"m6",t:"Ligando Símbolos e Significados",xp:20,k:"match",s:"Conecte cada expressão lógica ao seu significado.",
pairs:[["p → q","Se p, então q"],["p ∧ q","p e q ambos valem"],["p ∨ q","Vale p ou vale q"],["∀ n, P n","Para todo n vale P n"],["∃ n, P n","Existe n tal que P n"],["⊢ Q","O que falta provar"]],why:"Ótimo! Ler `→`, `∧`, `∨`, `∀`, `∃` e `⊢` ficou claro."},
{id:"m7",t:"📖 Guia: Anatomia de um Teorema",xp:15,k:"lesson",s:"Em Lean, uma proposição é um tipo e uma prova é um termo desse tipo.",
cards:[{h:"Estrutura de theorem",b:"`theorem nome (hp : p) : q := by` traz a hipótese `hp : p` e abre o modo de táticas para provar `q`.",ex:"theorem id_p (p : Prop) : p → p := by\n  intro h\n  exact h"}],why:"Acima de `⊢` ficam as hipóteses; abaixo de `⊢`, a meta."},
{id:"m8",t:"Montando a Estrutura (Lacunas)",xp:20,k:"fill",s:"Monte a assinatura de um teorema com hipótese `hp : p`.",
tpl:["", " meu_teo (p : ", ") (hp ", " p) : p ", "\n  exact hp"],blanks:["theorem","Prop",":",":= by"],bank:["theorem","Prop",":",":= by","#eval"],why:"`theorem`, `Prop`, `:` e `:= by` formam a estrutura padrão."},
{id:"m9",t:"Lendo o Quadro 🎯 Objetivo",xp:20,k:"quiz",s:"Dado `h : a = b` acima de `⊢ a + 1 = b + 1`:",q:"O que falta provar?",o:["`a = b`","`a + 1 = b + 1`","Nada"],a:1,why:"A meta após `⊢` é `a + 1 = b + 1`."}]},

{n:"Primeiras Provas e Táticas",e:"🧠",c:"#60a5fa",d:"rfl, intro, exact, constructor, left e right",m:[
{id:"m10",t:"📖 Guia: Táticas Essenciais",xp:15,k:"lesson",s:"As táticas transformam a meta até não restar nada (`Goals accomplished`).",
tbl:[["rfl","Igualdade por cálculo","2 + 2 = 4"],["intro h","Assume antecedente de →","⊢ p → p"],["exact h","Fecha a meta com h","⊢ p"],["constructor","Divide ∧ em duas submetas","⊢ p ∧ q"],["left / right","Escolhe lado de ∨","⊢ p ∨ q"]],why:"Cada tática atua sobre o estado de meta."},
{id:"m11",t:"Seu 1º Teorema (rfl)",xp:20,k:"code",s:"Use `rfl` para fechar a igualdade.",goal:"Prove `2 + 2 = 4` com `rfl`.",start:"theorem dois_mais_dois : 2 + 2 = 4 := by\n  sorry\n",req:["theorem dois_mais_dois","2 + 2 = 4",":="],chk:["ok"],hints:["Escreva `rfl`."],sol:"theorem dois_mais_dois : 2 + 2 = 4 := by\n  rfl\n"},
{id:"m12",t:"Assumindo Hipóteses (intro)",xp:20,k:"puzzle",s:"Ordene os passos para provar `p → p`.",head:"theorem id_prop (p : Prop) : p → p := by",bank:["  exact h","  intro h","  rfl"],sol:["  intro h","  exact h"],why:"`intro h` traz `h : p`; `exact h` conclui."},
{id:"m13",t:"Completando Prova Direta",xp:20,k:"fill",s:"Preencha as lacunas para provar `p → q → p`.",tpl:["theorem const_p (p q : Prop) : p → q → p := by\n  ", " hp hq\n  ", " hp"],blanks:["intro","exact"],bank:["intro","exact","left"],why:"Introduz `hp hq` e devolve `hp`."},
{id:"m14",t:"Usando Hipóteses (exact)",xp:20,k:"code",s:"Use `exact` com a hipótese adequada.",goal:"Prove `p` tendo `hp : p` e `hq : q`.",start:"theorem de_hip (p q : Prop) (hp : p) (hq : q) : p := by\n  sorry\n",req:["theorem de_hip","(hp : p)",": p :="],chk:["ok"],must:"\\bexact\\b",mustMsg:"Use `exact hp`.",hints:["Escreva `exact hp`."],sol:"theorem de_hip (p q : Prop) (hp : p) (hq : q) : p := by\n  exact hp\n"},
{id:"m15",t:"O Conector E (∧)",xp:25,k:"puzzle",s:"Monte a prova de `p ∧ q` usando `constructor`.",head:"theorem e_intro (p q : Prop) (hp : p) (hq : q) : p ∧ q := by",bank:["  · exact hq","  constructor","  · exact hp"],sol:["  constructor","  · exact hp","  · exact hq"],why:"`constructor` abre dois ramos com `·`."},
{id:"m16",t:"O Conector OU (∨)",xp:25,k:"code",s:"Escolha `left` para provar `p ∨ q` a partir de `hp : p`.",goal:"Prove `p ∨ q` usando `left` e `exact hp`.",start:"theorem ou_intro (p q : Prop) (hp : p) : p ∨ q := by\n  sorry\n",req:["theorem ou_intro","(hp : p)",": p ∨ q :="],chk:["ok"],must:"\\bleft\\b",mustMsg:"Use `left`.",hints:["Escreva `left` e depois `exact hp`."],sol:"theorem ou_intro (p q : Prop) (hp : p) : p ∨ q := by\n  left\n  exact hp\n"}]},

{n:"Lógica Clássica e Provas por Absurdo",e:"⚖️",c:"#ec4899",d:"Negação ¬P, contradição, absurdo (by_contra) e push_neg",m:[
{id:"m34",t:"📖 Guia: Negação e Absurdo",xp:15,k:"lesson",s:"Em Lean, `¬ P` significa `P → False`. Quando assumimos o oposto da meta com `by_contra h`, obtemos `h : ¬ meta` para derivar `False`.",
cards:[{h:"Ferramentas clássicas",b:"• `contradiction` → fecha a meta se há `h : P` e `hn : ¬ P`.\n• `by_contra h` → assume a negação da meta atual.\n• `push_neg` → empurra `¬` para dentro de `∀`, `∃`, `∧` e `∨`.",ex:"example (p : Prop) (hp : p) (hnp : ¬ p) : False := by\n  contradiction"}],why:"`by_contra` e `push_neg` são essenciais em Análise e Teoria dos Conjuntos."},
{id:"m35",t:"Fechando por Contradição",xp:25,k:"code",s:"Use `contradiction` quando tiver `hp : p` e `hnp : ¬ p`.",goal:"Prove `False` a partir de `hp : p` e `hnp : ¬ p`.",start:"theorem contra_ex (p : Prop) (hp : p) (hnp : ¬ p) : False := by\n  sorry\n",req:["theorem contra_ex","(hp : p)","(hnp : ¬ p)",": False :="],chk:["ok"],must:"\\b(contradiction|exact hnp hp)\\b",mustMsg:"Use `contradiction`.",hints:["Escreva `contradiction`."],sol:"theorem contra_ex (p : Prop) (hp : p) (hnp : ¬ p) : False := by\n  contradiction\n"},
{id:"m36",t:"Prova por Absurdo (by_contra)",xp:30,k:"code",ml:true,s:"Use `by_contra h` para assumir a negação e fechar com `contradiction`.",goal:"Prove `p` usando `by_contra`.",start:"theorem absurd_intro (p : Prop) (hnn : ¬ ¬ p) : p := by\n  sorry\n",req:["theorem absurd_intro","(hnn : ¬ ¬ p)",": p :="],chk:["ok"],must:"\\bby_contra\\b",mustMsg:"Use `by_contra`.",hints:["Escreva `by_contra h` e depois `contradiction`."],sol:"theorem absurd_intro (p : Prop) (hnn : ¬ ¬ p) : p := by\n  by_contra h\n  contradiction\n"},
{id:"m42",t:"Negando quantificadores",xp:20,k:"quiz",s:"`push_neg` empurra a negação para dentro: `¬ ∀` vira `∃ ¬` e `¬ ∃` vira `∀ ¬`.",q:"Depois de `push_neg`, como fica `¬ ∀ x, P x`?",o:["`∀ x, ¬ P x`","`∃ x, ¬ P x`","`¬ ∃ x, P x`"],a:1,why:"Negar “para todo” é afirmar que existe um contraexemplo: `∃ x, ¬ P x`."}]},

{n:"Números e Indução",e:"🔢",c:"#c084fc",d:"omega, simp, indução matemática e existenciais",m:[
{id:"m17",t:"O poderoso omega",xp:20,k:"code",s:"`omega` resolve aritmética linear em `Nat` e `Int`.",goal:"Prove `a + b = b + a` com `omega`.",start:"theorem soma_comm (a b : Nat) : a + b = b + a := by\n  sorry\n",req:["theorem soma_comm","a + b = b + a",":="],chk:["ok"],hints:["Escreva `omega`."],sol:"theorem soma_comm (a b : Nat) : a + b = b + a := by\n  omega\n"},
{id:"m18",t:"Simplificando com simp",xp:20,k:"code",s:"Use `simp` para simplificar `n + 0 = n`.",goal:"Prove `n + 0 = n`.",start:"theorem soma_zero (n : Nat) : n + 0 = n := by\n  sorry\n",req:["theorem soma_zero","n + 0 = n",":="],chk:["ok"],hints:["Escreva `simp`."],sol:"theorem soma_zero (n : Nat) : n + 0 = n := by\n  simp\n"},
{id:"m19",t:"Indução Matemática",xp:30,k:"puzzle",s:"Monte a indução sobre `n : Nat`.",head:"theorem zero_soma (n : Nat) : 0 + n = n := by",bank:["  | succ k ih => omega","  induction n with","  | zero => rfl"],sol:["  induction n with","  | zero => rfl","  | succ k ih => omega"],why:"Caso base `zero` e passo indutivo `succ k ih`."},
{id:"m20",t:"Existe um número (∃)",xp:30,k:"code",s:"Forneça um exemplo com `⟨6, by decide⟩`.",goal:"Prove `∃ n : Nat, n > 5`.",start:"theorem existe_maior : ∃ n : Nat, n > 5 := by\n  sorry\n",req:["theorem existe_maior","∃ n : Nat, n > 5",":="],chk:["ok"],must:"⟨|\\bexists\\b|\\brefine\\b",mustMsg:"Use `exact ⟨6, by decide⟩`.",hints:["Escreva `exact ⟨6, by decide⟩`."],sol:"theorem existe_maior : ∃ n : Nat, n > 5 := by\n  exact ⟨6, by decide⟩\n"},
{id:"m21",t:"👑 Chefão: OU comutativo",xp:40,k:"code",s:"Use `cases h with` para tratar `inl` e `inr`.",goal:"Prove `q ∨ p` tendo `h : p ∨ q`.",start:"theorem ou_comm' (p q : Prop) (h : p ∨ q) : q ∨ p := by\n  sorry\n",req:["theorem ou_comm'","(h : p ∨ q)",": q ∨ p :="],chk:["ok"],must:"\\bcases\\b",mustMsg:"Use `cases h with`.",hints:["Use `cases h with` com `| inl hp => exact Or.inr hp` e `| inr hq => exact Or.inl hq`."],sol:"theorem ou_comm' (p q : Prop) (h : p ∨ q) : q ∨ p := by\n  cases h with\n  | inl hp => exact Or.inr hp\n  | inr hq => exact Or.inl hq\n"}]},

{n:"Álgebra e Reescrita",e:"∑",c:"#38bdf8",d:"rw, reescrita reversa ←, have e cadeias calc",m:[
{id:"m22",t:"Substituindo com rw",xp:25,k:"code",s:"Use `rw [h1, h2]` para reescrever igualdades.",goal:"Prove `a = c` a partir de `h1 : a = b` e `h2 : b = c`.",start:"theorem rw_ex (a b c : Nat) (h1 : a = b) (h2 : b = c) : a = c := by\n  sorry\n",req:["theorem rw_ex","a = c",":="],chk:["ok"],must:"\\brw\\b",mustMsg:"Use `rw`.",hints:["Escreva `rw [h1, h2]`."],sol:"theorem rw_ex (a b c : Nat) (h1 : a = b) (h2 : b = c) : a = c := by\n  rw [h1, h2]\n"},
{id:"m23",t:"Reescrita reversa (←)",xp:25,k:"puzzle",s:"Use `rw [← h1]` quando a igualdade aponta para a esquerda.",head:"theorem rw_rev (a b c : Nat) (h1 : b = a) (h2 : b = c) : a = c := by",bank:["  rw [h2]","  rw [← h1]"],sol:["  rw [← h1]","  rw [h2]"],why:"`rw [← h1]` troca `a` por `b` e `rw [h2]` conclui."},
{id:"m24",t:"Passos com have",xp:30,k:"code",s:"Crie um fato intermediário com `have`.",goal:"Prove `a + a = b + b` tendo `h : a = b`.",start:"theorem passo_have (a b : Nat) (h : a = b) : a + a = b + b := by\n  sorry\n",req:["theorem passo_have","a + a = b + b",":="],chk:["ok"],must:"\\bhave\\b",mustMsg:"Use `have`.",hints:["Escreva `have h2 : a + a = b + a := by rw [h]` e depois `rw [h2, h]`."],sol:"theorem passo_have (a b : Nat) (h : a = b) : a + a = b + b := by\n  have h2 : a + a = b + a := by rw [h]\n  rw [h2, h]\n"},
{id:"m25",t:"Cadeia calc",xp:35,k:"code",s:"Complete os passos do bloco `calc`.",goal:"Feche os dois `sorry` dentro de `calc`.",start:"theorem cadeia_calc (a b c : Nat) (h1 : a = b + 1) (h2 : b = c) : a = c + 1 := by\n  calc a = b + 1 := by sorry\n    _ = c + 1 := by sorry\n",req:["theorem cadeia_calc","calc","a = b + 1","_ = c + 1"],chk:["ok"],must:"\\bcalc\\b",mustMsg:"Mantenha o bloco `calc`.",hints:["Use `rw [h1]` e `rw [h2]`."],sol:"theorem cadeia_calc (a b c : Nat) (h1 : a = b + 1) (h2 : b = c) : a = c + 1 := by\n  calc a = b + 1 := by rw [h1]\n    _ = c + 1 := by rw [h2]\n"}]},

{n:"Conjuntos, Relações e Funções",e:"🗂️",c:"#2dd4bf",d:"Subconjuntos ⊆, extensionalidade ext e injetividade",m:[
{id:"m37",t:"📖 Guia: Subconjuntos e Funções",xp:15,k:"lesson",s:"Em Lean, `A ⊆ B` significa `∀ {x}, x ∈ A → x ∈ B`. Para provar `A ⊆ B`, `intro x hx` pega `x ∈ A` e pede `x ∈ B`.",
cards:[{h:"Injetividade (Function.Injective)",b:"Uma função `f : α → β` é injetora quando `Function.Injective f`, ou seja, `∀ {a b}, f a = f b → a = b`.",ex:"-- Composição de injetoras é injetora\nintro a b h\nexact hf (hg h)"}],why:"Funções e conjuntos são o alicerce para Análise e Topologia."},
{id:"m38",t:"Composição de Funções Injetoras",xp:30,k:"code",ml:true,s:"Use `intro a b h` e aplique `hg` e `hf`.",goal:"Prove que se `hf : Function.Injective f` e `hg : Function.Injective g`, então `g ∘ f` é injetora.",start:"theorem comp_injective {α β γ : Type*} {f : α → β} {g : β → γ}\n    (hf : Function.Injective f) (hg : Function.Injective g) :\n    Function.Injective (g ∘ f) := by\n  sorry\n",req:["theorem comp_injective","Function.Injective (g ∘ f)",":="],chk:["ok"],must:"\\bintro\\b",mustMsg:"Introduza `a b h` com `intro`.",hints:["Escreva `intro a b h` e depois `exact hf (hg h)`."],sol:"theorem comp_injective {α β γ : Type*} {f : α → β} {g : β → γ}\n    (hf : Function.Injective f) (hg : Function.Injective g) :\n    Function.Injective (g ∘ f) := by\n  intro a b h\n  exact hf (hg h)\n"},
{id:"m43",t:"Transitividade de ⊆",xp:30,k:"code",ml:true,s:"Para provar `A ⊆ C`, pegue `x` com `hx : x ∈ A` usando `intro x hx` e encadeie as inclusões.",goal:"Prove `A ⊆ C` a partir de `hAB : A ⊆ B` e `hBC : B ⊆ C`.",start:"theorem sub_trans {α : Type*} {A B C : Set α} (hAB : A ⊆ B) (hBC : B ⊆ C) : A ⊆ C := by\n  sorry\n",req:["theorem sub_trans","(hAB : A ⊆ B)","(hBC : B ⊆ C)",": A ⊆ C :="],chk:["ok"],must:"\\bintro\\b",mustMsg:"Use `intro x hx`.",hints:["Escreva `intro x hx` e depois `exact hBC (hAB hx)`."],sol:"theorem sub_trans {α : Type*} {A B C : Set α} (hAB : A ⊆ B) (hBC : B ⊆ C) : A ⊆ C := by\n  intro x hx\n  exact hBC (hAB hx)\n"}]},

{n:"Indução Forte e Divisibilidade",e:"🔁",c:"#a78bfa",d:"Divisibilidade ∣, testemunhas e recursão",m:[
{id:"m44",t:"Vocabulário da Divisibilidade",xp:20,k:"match",s:"Relacione cada peça de uma prova de divisibilidade ao seu papel.",pairs:[["d ∣ a","∃ k, a = d * k"],["rcases h with ⟨k, hk⟩","Extrai a testemunha k"],["use k","Fornece a testemunha do ∃"],["ring","Fecha a igualdade algébrica"],["omega","Aritmética linear em ℕ/ℤ"]],why:"Com essas peças você monta as provas básicas de divisibilidade."},
{id:"m39",t:"Soma de Múltiplos (d ∣ a + b)",xp:30,k:"code",ml:true,s:"Em Lean, `d ∣ a` significa `∃ k, a = d * k`. Desestruture `ha` e `hb` com `rcases` e use `use`.",goal:"Prove que se `d ∣ a` e `d ∣ b`, então `d ∣ a + b`.",start:"theorem dvd_soma {d a b : Nat} (ha : d ∣ a) (hb : d ∣ b) : d ∣ a + b := by\n  sorry\n",req:["theorem dvd_soma","(ha : d ∣ a)","(hb : d ∣ b)","d ∣ a + b",":="],chk:["ok"],must:"\\b(rcases|obtain|use)\\b",mustMsg:"Desestruture as testemunhas com `rcases`/`obtain` e use `use`.",hints:["Use `rcases ha with ⟨k1, rfl⟩` e `rcases hb with ⟨k2, rfl⟩`, depois `use k1 + k2; ring`."],sol:"theorem dvd_soma {d a b : Nat} (ha : d ∣ a) (hb : d ∣ b) : d ∣ a + b := by\n  rcases ha with ⟨k1, rfl⟩\n  rcases hb with ⟨k2, rfl⟩\n  use k1 + k2\n  ring\n"}]},

{n:"Rumo à Análise Real",e:"∫",c:"#f59e0b",d:"Números reais ℝ, desigualdades e limites ε-N",m:[
{id:"m26",t:"Coerções entre ℕ, ℤ e ℝ",xp:20,k:"quiz",s:"`↑n` converte um valor para o tipo alvo (como `ℝ`).",q:"O que significa `↑n` em Lean?",o:["Erro de sintaxe","Coerção automática para o tipo esperado","Limite infinito"],a:1,why:"`↑` é a coerção canônica (`Nat.cast` / `Int.cast`)."},
{id:"m27",t:"Identidades em ℝ com ring",xp:30,k:"code",ml:true,s:"`ring` prova identidades polinomiais em `ℝ`.",goal:"Prove `(x + y) ^ 2 = x ^ 2 + 2 * x * y + y ^ 2` em `ℝ`.",start:"theorem quad_soma (x y : ℝ) : (x + y) ^ 2 = x ^ 2 + 2 * x * y + y ^ 2 := by\n  sorry\n",req:["theorem quad_soma","(x + y) ^ 2 = x ^ 2 + 2 * x * y + y ^ 2",":="],chk:["ok"],must:"\\bring\\b",mustMsg:"Use `ring`.",hints:["Escreva `ring`."],sol:"theorem quad_soma (x y : ℝ) : (x + y) ^ 2 = x ^ 2 + 2 * x * y + y ^ 2 := by\n  ring\n"},
{id:"m28",t:"Desigualdades não lineares",xp:35,k:"code",ml:true,s:"Use `nlinarith [sq_nonneg (a - b)]` para provar desigualdades com produtos.",goal:"Prove `2 * a * b ≤ a ^ 2 + b ^ 2` em `ℝ`.",start:"theorem media_geom (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by\n  sorry\n",req:["theorem media_geom","2 * a * b ≤ a ^ 2 + b ^ 2",":="],chk:["ok"],must:"\\bnlinarith\\b",mustMsg:"Use `nlinarith [sq_nonneg (a - b)]`.",hints:["Escreva `nlinarith [sq_nonneg (a - b)]`."],sol:"theorem media_geom (a b : ℝ) : 2 * a * b ≤ a ^ 2 + b ^ 2 := by\n  nlinarith [sq_nonneg (a - b)]\n"},
{id:"m29",t:"Limite ε-N na prática",xp:40,k:"puzzle",s:"Monte a prova de convergência da sequência constante `c` para `c`.",head:"theorem lim_const (c : ℝ) : ∀ ε > 0, ∃ N : ℕ, ∀ n ≥ N, |c - c| < ε := by",bank:["  simpa using hε","  use 0","  intro n _","  intro ε hε"],sol:["  intro ε hε","  use 0","  intro n _","  simpa using hε"],why:"Fixa `ε > 0`, escolhe `N = 0`, pega `n ≥ 0` e conclui `|c - c| < ε`."}]},

{n:"Cálculo Diferencial e Continuidade em ℝ",e:"📈",c:"#fb7185",d:"Desigualdade triangular |a + b| ≤ |a| + |b| e continuidade",m:[
{id:"m45",t:"📖 Guia: Valor Absoluto em ℝ",xp:15,k:"lesson",s:"Em `ℝ`, `|a|` é o valor absoluto. A **desigualdade triangular** diz que `|a + b| ≤ |a| + |b|` (`abs_add_le`).",cards:[{h:"Lemas úteis da Mathlib",b:"• `abs_nonneg a : 0 ≤ |a|`\n• `abs_add_le a b : |a + b| ≤ |a| + |b|`\n• `abs_sub_le a b c : |a - c| ≤ |a - b| + |b - c|`\n• `abs_sub_comm a b : |a - b| = |b - a|`",ex:"example (a b : ℝ) : |a + b| ≤ |a| + |b| := abs_add_le a b"}],why:"Essas desigualdades são a base das provas ε-δ de limite e continuidade."},
{id:"m40",t:"Desigualdade Triangular em ℝ",xp:35,k:"code",ml:true,s:"A Mathlib já tem `abs_sub_le x y z : |x - z| ≤ |x - y| + |y - z|`.",goal:"Prove `|x - z| ≤ |x - y| + |y - z|` em `ℝ`.",start:"theorem tri_sub (x y z : ℝ) : |x - z| ≤ |x - y| + |y - z| := by\n  sorry\n",req:["theorem tri_sub","|x - z| ≤ |x - y| + |y - z|",":="],chk:["ok"],must:"\\b(abs_sub_le|abs_add_le|linarith)\\b",mustMsg:"Use `abs_sub_le` (ou `abs_add_le`).",hints:["Escreva `exact abs_sub_le x y z`."],sol:"theorem tri_sub (x y z : ℝ) : |x - z| ≤ |x - y| + |y - z| := by\n  exact abs_sub_le x y z\n"},
{id:"m46",t:"Cota com a desigualdade triangular",xp:35,k:"code",ml:true,s:"Combine `abs_add_le` com hipóteses de cota usando `have` e `linarith` — o passo típico das provas de continuidade.",goal:"Prove `|a + b| ≤ 3` sabendo `|a| ≤ 1` e `|b| ≤ 2`.",start:"theorem cota_soma (a b : ℝ) (ha : |a| ≤ 1) (hb : |b| ≤ 2) : |a + b| ≤ 3 := by\n  sorry\n",req:["theorem cota_soma","(ha : |a| ≤ 1)","(hb : |b| ≤ 2)","|a + b| ≤ 3"],chk:["ok"],must:"\\blinarith\\b",mustMsg:"Feche com `linarith`.",hints:["Escreva `have h := abs_add_le a b` e depois `linarith`."],sol:"theorem cota_soma (a b : ℝ) (ha : |a| ≤ 1) (hb : |b| ≤ 2) : |a + b| ≤ 3 := by\n  have h := abs_add_le a b\n  linarith\n"}]},

{n:"Álgebra Abstrata: Grupos e Anéis",e:"🏛️",c:"#fbbf24",d:"Classes de tipos [Group G], [Ring R] e leis de cancelamento",m:[
{id:"m41",t:"Inverso de Produto em Grupo",xp:35,k:"code",ml:true,s:"Em qualquer grupo `G`, vale `(a * b)⁻¹ = b⁻¹ * a⁻¹` (`mul_inv_rev`).",goal:"Prove `(a * b)⁻¹ = b⁻¹ * a⁻¹` para `[Group G]`.",start:"theorem inv_prod {G : Type*} [Group G] (a b : G) : (a * b)⁻¹ = b⁻¹ * a⁻¹ := by\n  sorry\n",req:["theorem inv_prod","[Group G]","(a * b)⁻¹ = b⁻¹ * a⁻¹",":="],chk:["ok"],must:"\\b(mul_inv_rev|exact)\\b",mustMsg:"Use `exact mul_inv_rev a b`.",hints:["Escreva `exact mul_inv_rev a b`."],sol:"theorem inv_prod {G : Type*} [Group G] (a b : G) : (a * b)⁻¹ = b⁻¹ * a⁻¹ := by\n  exact mul_inv_rev a b\n"},
{id:"m47",t:"Cancelamento em Grupo",xp:35,k:"code",ml:true,s:"Em um grupo, de `a * b = a * c` concluímos `b = c` (`mul_left_cancel`).",goal:"Prove `b = c` a partir de `h : a * b = a * c` em `[Group G]`.",start:"theorem cancel_esq {G : Type*} [Group G] (a b c : G) (h : a * b = a * c) : b = c := by\n  sorry\n",req:["theorem cancel_esq","[Group G]","(h : a * b = a * c)",": b = c :="],chk:["ok"],must:"\\b(mul_left_cancel|simpa|group)\\b",mustMsg:"Use `mul_left_cancel h`.",hints:["Escreva `exact mul_left_cancel h`."],sol:"theorem cancel_esq {G : Type*} [Group G] (a b c : G) (h : a * b = a * c) : b = c := by\n  exact mul_left_cancel h\n"},
{id:"m48",t:"Diferença de Quadrados em Anel",xp:30,k:"code",ml:true,s:"Em qualquer anel comutativo `[CommRing R]`, `ring` prova identidades polinomiais.",goal:"Prove `(a + b) * (a - b) = a ^ 2 - b ^ 2`.",start:"theorem dif_quad {R : Type*} [CommRing R] (a b : R) : (a + b) * (a - b) = a ^ 2 - b ^ 2 := by\n  sorry\n",req:["theorem dif_quad","[CommRing R]","(a + b) * (a - b) = a ^ 2 - b ^ 2"],chk:["ok"],must:"\\bring\\b",mustMsg:"Use `ring`.",hints:["Escreva `ring`."],sol:"theorem dif_quad {R : Type*} [CommRing R] (a b : R) : (a + b) * (a - b) = a ^ 2 - b ^ 2 := by\n  ring\n"}]},

{n:"Estruturas, Geometria e Projeto Final",e:"🌐",c:"#34d399",d:"structure, normas em espaços seminormados e prova completa do zero",m:[
{id:"m30",t:"Modelando com structure",xp:30,k:"code",s:"Use `structure` para agrupar coordenadas e `simp [distManhattan]` para provar.",goal:"Prove `distManhattan p p = 0`.",start:"structure Ponto2D where\n  x : Nat\n  y : Nat\n\ndef distManhattan (p q : Ponto2D) : Nat :=\n  (p.x - q.x) + (q.x - p.x) + (p.y - q.y) + (q.y - p.y)\n\ntheorem distManhattan_self (p : Ponto2D) : distManhattan p p = 0 := by\n  sorry\n",req:["structure Ponto2D","def distManhattan","theorem distManhattan_self","distManhattan p p = 0",":="],chk:["ok"],hints:["Escreva `simp [distManhattan]`."],sol:"structure Ponto2D where\n  x : Nat\n  y : Nat\n\ndef distManhattan (p q : Ponto2D) : Nat :=\n  (p.x - q.x) + (q.x - p.x) + (p.y - q.y) + (q.y - p.y)\n\ntheorem distManhattan_self (p : Ponto2D) : distManhattan p p = 0 := by\n  simp [distManhattan]\n"},
{id:"m31",t:"Cartas e Variedades na Mathlib",xp:25,k:"quiz",s:"Na Mathlib, variedades diferenciáveis usam cartas locais e espaços modelo.",q:"Como a Mathlib modela uma variedade diferenciável abstrata?",o:["Apenas coordenadas globais em ℝ³","Por cartas locais (ChartedSpace) e transições suaves (IsManifold)","Apenas por matrizes finitas"],a:1,why:"A Mathlib usa `ChartedSpace` e `IsManifold` para modelar variedades abstratas."},
{id:"m32",t:"Simetria da Norma",xp:40,k:"code",ml:true,s:"Use `norm_sub_rev x y` da Mathlib.",goal:"Prove `‖x - y‖ = ‖y - x‖`.",start:"theorem norm_sub_symm' {E : Type*} [SeminormedAddCommGroup E] (x y : E) :\n    ‖x - y‖ = ‖y - x‖ := by\n  sorry\n",req:["theorem norm_sub_symm'","‖x - y‖ = ‖y - x‖",":="],chk:["ok"],hints:["Escreva `exact norm_sub_rev x y`."],sol:"theorem norm_sub_symm' {E : Type*} [SeminormedAddCommGroup E] (x y : E) :\n    ‖x - y‖ = ‖y - x‖ := by\n  exact norm_sub_rev x y\n"},
{id:"m33",t:"🏆 Projeto Final: Sua Prova do Zero",xp:75,k:"code",ml:true,s:"Escreva do zero `lemma soma_quad_nonneg` e `theorem cota_produto` usando `have` e `linarith`.",
steps:["1. Declare `lemma soma_quad_nonneg (x y : ℝ) : 0 ≤ x ^ 2 + y ^ 2 := by positivity`.","2. Declare `theorem cota_produto (x y : ℝ) : 2 * x * y ≤ x ^ 2 + y ^ 2 := by`.","3. Use `have h1 : 0 ≤ (x - y) ^ 2 := sq_nonneg (x - y)` e finalize com `linarith`."],
goal:"Escreva `lemma soma_quad_nonneg` e `theorem cota_produto` sem `sorry`.",
start:"-- 🏆 Projeto Final: escreva do zero!\n\n",
req:["lemma soma_quad_nonneg","0 ≤ x ^ 2 + y ^ 2","theorem cota_produto","2 * x * y ≤ x ^ 2 + y ^ 2"],
must:"\\bhave\\b",mustMsg:"Use `have` dentro de `cota_produto`.",
hints:["Use `positivity` no lema e `have h1 : 0 ≤ (x - y) ^ 2 := sq_nonneg (x - y)` + `linarith` no teorema."],
sol:"lemma soma_quad_nonneg (x y : ℝ) : 0 ≤ x ^ 2 + y ^ 2 := by\n  positivity\n\ntheorem cota_produto (x y : ℝ) : 2 * x * y ≤ x ^ 2 + y ^ 2 := by\n  have h1 : 0 ≤ (x - y) ^ 2 := sq_nonneg (x - y)\n  linarith\n"}]}];

let CUSTOM_TRACKS=[],WORLDS=[],ALL=[];
function rebuildWorlds(){
  WORLDS=[...BASE_WORLDS,...CUSTOM_TRACKS];
  ALL.length=0;
  WORLDS.forEach((w,wi)=>(w.m||[]).forEach(m=>{m.w=wi;if(w.custom)m.custom=true;ALL.push(m)}));
}
rebuildWorlds();

let PROG={},CUR=null,MS={hints:0,sol:false,fails:0},LAST_ERR_TXT="";
const xpOf=()=>ALL.reduce((a,m)=>a+Math.ceil((m.xp||20)*(PROG[m.id]||0)/3),0);
const rankOf=x=>{let r=RANKS[0];RANKS.forEach(k=>{if(x>=k[0])r=k});return r};
function rankUpd(){const x=xpOf(),r=rankOf(x);$("s_rank").textContent=r[2]+" "+r[1]+" · "+x+" XP"}
const md=t=>esc(String(t||"")).replace(/\*\*([^*]+)\*\*/g,"<b>$1</b>").replace(/`([^`]+)`/g,"<code>$1</code>").replace(/\n/g,"<br>");
const unlocked=i=>i===0||!!PROG[ALL[i-1].id]||!!ALL[i].custom;
const curIdx=()=>{const i=ALL.findIndex(m=>!PROG[m.id]);return i<0?ALL.length-1:i};

function gameOpen(){closeSideOverlays();closeSideOverlay();$("game").hidden=false;renderMap()}
function gameClose(){$("game").hidden=true}

// Revisão Rápida (3 min)
function openQuickReview(){
  const doneM=ALL.filter(m=>PROG[m.id]&&(m.k==="quiz"||m.k==="match"||m.k==="fill"||m.k==="puzzle"));
  const pool=doneM.length?doneM:ALL.filter(m=>m.k==="quiz"||m.k==="match"||m.k==="fill"||m.k==="puzzle");
  if(!pool.length){toast("Conclua algumas missões primeiro");return}
  const pick=pool[Math.floor(Math.random()*pool.length)];
  toast("⚡ Revisão Rápida: "+pick.t);
  openMission(pick,true);
}

function renderMap(){
  const x=xpOf(),r=rankOf(x),ni=RANKS.find(k=>k[0]>x),pct=ni?Math.round((x-r[0])/(ni[0]-r[0])*100):100,done=ALL.filter(m=>PROG[m.id]).length,cI=curIdx();
  $("gm_h").innerHTML='<div class="gt"><div class="gl2">🎮 Aventura Lean</div><div class="hint">'+done+' de '+ALL.length+' missões concluídas</div></div>'
    +'<div class="rk"><span class="rb">'+r[2]+'</span><div><b>'+r[1]+'</b> <span class="hint">'+x+' XP</span><div class="xb"><i style="width:'+pct+'%"></i></div><div class="hint">'+(ni?'próximo: '+ni[2]+' '+ni[1]+' ('+ni[0]+' XP)':'nível máximo!')+'</div></div></div>'
    +'<button id="gm_rev">⚡ Revisão (3 min)</button>'
    +'<button id="gm_imp">📥 Importar / Código</button>'
    +'<button class="pri" id="gm_go">▶ '+(done?"Continuar":"Começar")+'</button>'
    +'<button id="gm_x" title="Fechar">✕</button>';
  $("gm_rev").onclick=openQuickReview;
  $("gm_imp").onclick=importTrackDialog;
  $("gm_go").onclick=()=>openMission(ALL[cI]);
  $("gm_x").onclick=gameClose;

  const B=$("gm_b");B.textContent="";
  const kindLbl={lesson:"📖 guia",match:"🔗 pares",fill:"🧩 lacunas",code:"⌨️ código",quiz:"❓ quiz",puzzle:"🧱 blocos"};
  WORLDS.forEach((w,wi)=>{
    const d=el("div","wd");d.style.setProperty("--wc",safeColor(w.c));
    const mlist=w.m||[];
    d.innerHTML='<div class="wh"><span class="we">'+esc(w.e||"📘")+'</span><div><b>'+(w.custom?"[Aula] ":"Módulo "+(wi+1)+" · ")+esc(w.n)+'</b><div class="hint">'+esc(w.d||"")+'</div></div><span class="wp">'+mlist.filter(m=>PROG[m.id]).length+'/'+mlist.length+'</span></div>';
    const ns=el("div","nodes");
    mlist.forEach(m=>{
      const i=ALL.indexOf(m),st=PROG[m.id]?"done":unlocked(i)?(i===cI?"cur":"open"):"lock",b=el("button","nd "+st);
      b.innerHTML='<span class="ni">'+(st==="done"?"✓":st==="lock"?"🔒":(i+1))+'</span><span class="nt">'+esc(m.t)+(m.ml?' <span class="tag-ml">Mathlib</span>':'')+'</span><span class="ns">'+(PROG[m.id]?"★".repeat(PROG[m.id])+"☆".repeat(3-PROG[m.id]):(kindLbl[m.k]||m.k))+'</span>';
      b.onclick=()=>openMission(m);ns.append(b);
    });
    d.append(ns);B.append(d);
  });
}

function screenHead(m){$("gm_h").innerHTML='<div class="gt"><div class="gl2">'+esc(m.t)+'</div><div class="hint">'+esc(WORLDS[m.w].n)+' · missão '+(ALL.indexOf(m)+1)+'/'+ALL.length+'</div></div><button id="gm_x">← Mapa</button>';$("gm_x").onclick=renderMap}
function renderSideInfo(m){const i=ALL.indexOf(m),w=WORLDS[m.w],M=$("mission");M.innerHTML='<div class="mc"><div class="mw" style="color:'+safeColor(w.c)+'">'+esc(w.n)+' · missão '+(i+1)+'/'+ALL.length+'</div><h3>'+esc(m.t)+'</h3><div class="bubble"><span class="mas">'+owlSvg()+'</span><div>'+md(m.s)+'</div></div>'+(m.ex?'<pre class="ex">'+hlHtml(m.ex)+'</pre>':"")+'</div>'}
function openMission(m,preview){const i=ALL.indexOf(m);if(!preview&&!unlocked(i)){toast("🔒 Conclua a missão anterior primeiro");return}
CUR=m;MS={hints:0,sol:false,fails:0};if(m.k==="code")startCode(m);else{renderSideInfo(m);rtab("chat");$("game").hidden=false;screenHead(m);
if(m.k==="lesson")renderLesson(m,preview);else if(m.k==="match")renderMatch(m);else if(m.k==="fill")renderFill(m);else if(m.k==="quiz")renderQuiz(m);else renderPuzzle(m)}}
function story(m){return '<div class="bubble big"><span class="mas">'+owlSvg()+'</span><div>'+md(m.s)+'</div></div>'+(m.ex?'<pre class="ex">'+hlHtml(m.ex)+'</pre>':"")}
function renderLesson(m,preview){const B=$("gm_b");let html='<div class="ms">'+story(m);
if(m.cards)m.cards.forEach(c=>{html+='<div class="lcard"><h4>'+esc(c.h)+'</h4><div>'+md(c.b)+'</div>'+(c.ex?'<pre class="ex">'+hlHtml(c.ex)+'</pre>':"")+'</div>'});
if(m.tbl){const nc=Math.max(...m.tbl.map(r=>r.length)),hd=m.tblh||(nc>=4?["Item","Atalho / Uso","Significado","Exemplo"]:["Tática","Para que serve","Exemplo"]),isCode=j=>nc>=4?(j===1||j===3):j===nc-1;
html+='<div class="lcard"><table class="sym-tbl"><tr>'+hd.map(h=>'<th>'+esc(h)+'</th>').join("")+'</tr>'+m.tbl.map(r=>'<tr>'+hd.map((_,j)=>{const c=esc(String(r[j]==null?"":r[j]));return '<td>'+(isCode(j)&&c?'<code>'+c+'</code>':c)+'</td>'}).join("")+'</tr>').join("")+'</table></div>'}
html+='<div class="res ok" style="font-weight:400">💡 '+md(m.why||"Ótimo avanço!")+'</div><button class="pri big" id="ls_go">'+(preview&&!unlocked(ALL.indexOf(m))?"← Voltar ao Mapa":"✅ Entendi! Concluir guia e continuar ▶")+'</button></div>';
B.innerHTML=html;$("ls_go").onclick=()=>{if(preview&&!unlocked(ALL.indexOf(m)))renderMap();else win(m,3)}}
function renderMatch(m){const B=$("gm_b");B.innerHTML='<div class="ms">'+story(m)+'<div class="hint">Clique à esquerda e depois no par correspondente à direita:</div><div class="match-grid"><div class="match-col" id="mc_l"></div><div class="match-col" id="mc_r"></div></div><div id="qx"></div></div>';
const L=$("mc_l"),R=$("mc_r"),left=m.pairs.map((p,i)=>({i,t:p[0]})),right=m.pairs.map((p,i)=>({i,t:p[1]})).sort(()=>Math.random()-.5);
let selL=null,done=new Set();
const draw=()=>{L.textContent="";R.textContent="";
left.forEach(it=>{const b=el("button","mitem"+(done.has(it.i)?" done":selL===it.i?" sel":""));b.innerHTML="<code>"+esc(it.t)+"</code>";b.disabled=done.has(it.i);b.onclick=()=>{selL=it.i;draw()};L.append(b)});
right.forEach(it=>{const b=el("button","mitem"+(done.has(it.i)?" done":""));b.textContent=it.t;b.disabled=done.has(it.i);b.onclick=()=>{if(selL===null){toast("Escolha primeiro um item à esquerda");return}
if(selL===it.i){done.add(it.i);selL=null;draw();if(done.size===m.pairs.length){$("qx").innerHTML='<div class="res ok">✅ Todos os pares conectados! '+md(m.why||"")+'</div><button class="pri big" id="q_go">Continuar ▶</button>';$("q_go").onclick=()=>win(m,Math.max(1,3-Math.floor(MS.fails/2)))}}
else{MS.fails++;b.classList.add("err");setTimeout(()=>b.classList.remove("err"),400);toast("Não combina!")}};R.append(b)})};draw()}
function renderFill(m){const B=$("gm_b");B.innerHTML='<div class="ms">'+story(m)+'<div class="fill-box" id="fb_code"></div><div class="bank" id="fb_bank"></div><div class="row"><button id="fb_clr">Limpar</button><button class="pri" id="fb_chk">✔ Verificar</button></div><div id="qx"></div></div>';
const box=$("fb_code"),bk=$("fb_bank"),vals=Array(m.blanks.length).fill(null);let act=0,res=null;
const draw=()=>{box.textContent="";m.tpl.forEach((seg,idx)=>{box.append(document.createTextNode(seg));if(idx<m.blanks.length){const sp=el("span","blank"+(act===idx&&!res?" act":"")+(vals[idx]!==null?" filled":"")+(res?(res[idx]?" good":" bad"):""),vals[idx]!==null?vals[idx]:"___");
sp.onclick=()=>{if(res&&res.every(Boolean))return;res=null;if(vals[idx]!==null){vals[idx]=null;act=idx}else act=idx;draw()};box.append(sp)}});
bk.textContent="";m.bank.forEach(w=>{const used=vals.includes(w),b=el("button","blk",w);b.disabled=used;b.style.opacity=used?.4:1;b.onclick=()=>{if(res&&res.every(Boolean))return;res=null;vals[act]=w;const nxt=vals.findIndex(v=>v===null);if(nxt>=0)act=nxt;draw()};bk.append(b)})};draw();
$("fb_clr").onclick=()=>{vals.fill(null);act=0;res=null;$("qx").textContent="";draw()};
$("fb_chk").onclick=()=>{if(vals.some(v=>v===null)){toast("Preencha todas as lacunas");return}res=vals.map((v,i)=>v===m.blanks[i]);draw();if(res.every(Boolean)){$("qx").innerHTML='<div class="res ok">✅ Perfeito! '+md(m.why||"")+'</div><button class="pri big" id="q_go">Continuar ▶</button>';$("q_go").onclick=()=>win(m,Math.max(1,3-MS.fails))}else{MS.fails++;$("qx").innerHTML='<div class="res no">❌ Há lacunas incorretas. Clique nela para trocar.</div>'}};}
function renderQuiz(m){const B=$("gm_b");B.innerHTML='<div class="ms">'+story(m)+'<h3 class="q">'+md(m.q)+'</h3><div class="opts"></div><div id="qx"></div></div>';const O=B.querySelector(".opts");
m.o.forEach((t,i)=>{const b=el("button","opt");b.innerHTML=md(t);b.onclick=()=>{if(i!==m.a){b.classList.add("no");MS.fails++;toast("Tente outra opção");return}
O.querySelectorAll("button").forEach(x=>x.disabled=true);b.classList.add("ok");$("qx").innerHTML='<div class="res ok">✅ Correto! '+md(m.why||"")+'</div><button class="pri big" id="q_go">Continuar ▶</button>';$("q_go").onclick=()=>win(m,Math.max(1,3-MS.fails))};O.append(b)})}
function renderPuzzle(m){const B=$("gm_b");B.innerHTML='<div class="ms">'+story(m)+'<pre class="head">'+hlHtml(m.head)+'</pre><div class="slots"></div><div class="bank"></div><div class="row"><button id="pz_clr">Limpar</button><button class="pri" id="pz_chk">✔ Verificar</button></div><div id="qx"></div></div>';
const S1=B.querySelector(".slots"),K=B.querySelector(".bank"),bank=m.bank.map(t=>({t}));let sel=[],bad=[],good=false;
const blk=(b,fn,cls,tr)=>{const d=el("div","blk "+(cls||""));d.innerHTML="<pre>"+hlHtml(tr?b.t.trim():b.t)+"</pre>";d.onclick=fn;return d};
const draw=()=>{S1.textContent="";sel.forEach((b,k)=>S1.append(blk(b,()=>{if(good)return;sel.splice(k,1);bad=[];draw()},good?"good":bad.includes(k)?"bad":"")));if(!sel.length)S1.append(el("div","hint slotph","(vazio) escolha o primeiro passo"));K.textContent="";bank.filter(b=>!sel.includes(b)).forEach(b=>K.append(blk(b,()=>{if(good)return;sel.push(b);bad=[];draw()},"",true)))};draw();
$("pz_clr").onclick=()=>{if(good)return;sel=[];bad=[];$("qx").textContent="";draw()};
$("pz_chk").onclick=()=>{if(good)return;if(sel.map(b=>b.t).join("\n")===m.sol.join("\n")){good=true;draw();$("qx").innerHTML='<div class="res ok">✅ Prova montada! '+md(m.why||"")+'</div><button class="pri big" id="q_go">Continuar ▶</button>';$("q_go").onclick=()=>win(m,Math.max(1,3-MS.fails))}else{MS.fails++;bad=sel.map((b,k)=>b.t!==m.sol[k]?k:-1).filter(k=>k>=0);draw();$("qx").innerHTML='<div class="res no">❌ Algum passo está fora de ordem.</div>'}}}

// missões de código
function rtab(n){document.querySelectorAll(".rt button").forEach(b=>b.classList.toggle("on",b.dataset.r===n));$("chatbox").hidden=n!=="chat";$("mission").hidden=n!=="mis"}
document.querySelectorAll(".rt button").forEach(b=>b.onclick=()=>rtab(b.dataset.r));
async function startCode(m){const p="aventura/"+m.id+".lean";await api("/api/file",{path:p,content:m.start||"-- missão\n"});OPEN_DIRS.add("aventura");await loadTree();showChat();await openFile(p);rtab("mis");renderCard(m)}
function renderCard(m){const i=ALL.indexOf(m),w=WORLDS[m.w],M=$("mission");
const stepsHtml=m.steps?'<div class="lcard" style="padding:10px 12px;margin:8px 0"><b>Roteiro guiado:</b><ol class="steps-list">'+m.steps.map(st=>'<li>'+md(st)+'</li>').join("")+'</ol></div>':"";
M.innerHTML='<div class="mc"><div class="mw" style="color:'+safeColor(w.c)+'">'+esc(w.n)+' · missão '+(i+1)+'/'+ALL.length+'</div><h3>'+esc(m.t)+(m.ml?'<span class="tag-ml">Mathlib</span>':'')+'</h3><div class="bubble"><span class="mas">'+owlSvg()+'</span><div>'+md(m.s)+'</div></div>'+(m.ex?'<pre class="ex">'+hlHtml(m.ex)+'</pre>':"")+stepsHtml+'<div class="goalbox">🎯 <b>Objetivo:</b> '+md(m.goal)+'</div><div class="sg"><button id="mc_hint"></button><button id="mc_sol">👀 Ver solução</button><button id="mc_rst">↺ Recomeçar</button></div><div id="mc_out"></div><div id="mc_res"></div><button class="pri big" id="mc_chk">▶ Verificar missão</button></div>';
const hints=m.hints||["Revise a meta com o botão 🎯 Objetivo aqui."];
const hb=()=>{$("mc_hint").textContent="💡 Dica ("+MS.hints+"/"+hints.length+")";$("mc_hint").disabled=MS.hints>=hints.length};hb();
$("mc_hint").onclick=()=>{MS.hints++;hb();const d=el("div","hl");d.innerHTML="💡 "+md(hints[MS.hints-1]);$("mc_out").append(d)};
$("mc_sol").onclick=()=>{MS.sol=true;const d=el("div","hl");d.innerHTML="<b>Solução:</b><pre>"+hlHtml(m.sol||"")+"</pre>";$("mc_out").append(d)};
$("mc_rst").onclick=()=>mcReset(m);$("mc_chk").onclick=mcCheck}
async function mcReset(m){const p="aventura/"+m.id+".lean";await api("/api/file",{path:p,content:m.start||""});const f=F.find(x=>x.p===p);if(f)f.t=m.start||"";if(cur>=0&&F[cur].p===p){code.value=m.start||"";edited()}else await openFile(p);$("mc_res").textContent="";toast("Missão reiniciada")}
function evalMission(m,d,src){const ms=d.messages||[],er=ms.filter(x=>x.sev==="error"),bare=src.replace(/\/-[\s\S]*?-\//g,"").replace(/--[^\n]*/g,""),norm=bare.replace(/\s+/g," ").trim();
if(d.error)return{ok:false,msg:"O Lean não conseguiu rodar: "+String(d.error).slice(0,140)};
if(er.length){LAST_ERR_TXT=er[0].text.split("\n")[0];return{ok:false,msg:"erro na linha "+er[0].line+": "+LAST_ERR_TXT}}
if(!norm)return{ok:false,msg:"o arquivo está vazio."};
if(/\b(sorry|admit|axiom)\b/.test(bare))return{ok:false,msg:"ainda há `sorry` (ou `admit`/`axiom`)."};
if(m.req){for(const r of m.req){if(!norm.includes(r.replace(/\s+/g," ").trim()))return{ok:false,msg:"está faltando: `"+r+"`."}}}
if(m.must&&!new RegExp(m.must).test(bare))return{ok:false,msg:m.mustMsg||"use a técnica pedida."};
if(m.chk&&m.chk[0]==="out"){for(const v of m.chk.slice(1))if(!ms.some(x=>x.sev!=="error"&&x.text.trim()===v))return{ok:false,msg:"resultado esperado: "+m.chk.slice(1).join(" e ")+"."}}
LAST_ERR_TXT="";return{ok:true}}
async function mcCheck(){const m=CUR,p="aventura/"+m.id+".lean";if(cur<0||F[cur].p!==p)await openFile(p);const src=code.value,b=$("mc_chk");b.disabled=true;b.textContent="⏳ Verificando…";
await api("/api/file",{path:p,content:src});let r=HASLEAN?evalMission(m,await api("/api/check",{path:p,code:src}),src):{ok:false,msg:"o Lean 4 não está instalado, então a missão não pode ser verificada. Abra 🩺 Check-up e clique em ⬇ Instalar Lean 4."};
b.disabled=false;b.textContent="▶ Verificar missão";const R=$("mc_res");R.className="res "+(r.ok?"ok":"no");R.innerHTML=r.ok?"✅ Perfeito!":"❌ Quase lá: "+md(r.msg);
if(r.ok){win(m,Math.max(1,3-MS.hints-(MS.sol?2:0)))}else{MS.fails++;sendSessionProgress(m.id)}}

function win(m,stars){const old=xpOf(),oR=rankOf(old);PROG[m.id]=Math.max(PROG[m.id]||0,stars);api("/api/prefs",{progress:PROG});const nx=xpOf(),nR=rankOf(nx);rankUpd();
sendSessionProgress(m.id);
$("w_st").innerHTML=[1,2,3].map(i=>'<span class="'+(i<=stars?"on":"")+'">★</span>').join("");
$("w_xp").textContent=(nx>old?"+"+(nx-old)+" XP":"Sem XP novo")+" · total "+nx+" XP";
$("w_why").textContent=stars===3?"Desempenho impecável!":"Conclua sem dicas e sem ver solução para 3 ★.";
$("w_rk").textContent=nR[0]>oR[0]?"🎖 Novo nível: "+nR[2]+" "+nR[1]+"!":"";
const nm=ALL[ALL.indexOf(m)+1];$("w_next").hidden=!nm;$("w_next").onclick=()=>{$("win").hidden=true;openMission(nm)};$("w_map").onclick=()=>{$("win").hidden=true;gameOpen()};$("win").hidden=false}

// Certificado PNG via Canvas (com o logo oficial da coruja ∀)
const OWL_IMG=new Image();let OWL_OK=false;
OWL_IMG.onload=()=>{OWL_OK=true;if($("cert_dlg").open)drawCertificate($("cert_name").value.trim())};
OWL_IMG.src="data:image/svg+xml;charset=utf-8,"+encodeURIComponent(owlSvg());
function wrapLines(ctx,t,maxW){const out=[];let line="";t.split(" ").forEach(x=>{const tt=line?line+" "+x:x;if(ctx.measureText(tt).width>maxW&&line){out.push(line);line=x}else line=tt});if(line)out.push(line);return out}
function drawCertificate(studentName){
  const cv=$("cert_cv"),ctx=cv.getContext("2d"),W=900,H=540,K=cv.width/W;
  ctx.setTransform(K,0,0,K,0,0);ctx.textAlign="left";ctx.textBaseline="alphabetic";
  const x=xpOf(),r=rankOf(x),done=ALL.filter(m=>PROG[m.id]).length,stars=Object.values(PROG).reduce((a,b)=>a+(+b||0),0);
  const bg=ctx.createLinearGradient(0,0,W,H);bg.addColorStop(0,"#1c1038");bg.addColorStop(.55,"#151a3f");bg.addColorStop(1,"#0c1a3a");ctx.fillStyle=bg;ctx.fillRect(0,0,W,H);
  const glow=(gx,gy,rad,col)=>{const g=ctx.createRadialGradient(gx,gy,0,gx,gy,rad);g.addColorStop(0,col);g.addColorStop(1,"rgba(0,0,0,0)");ctx.fillStyle=g;ctx.fillRect(0,0,W,H)};
  glow(130,70,430,"rgba(139,92,246,.34)");glow(820,500,390,"rgba(59,130,246,.26)");
  const rr=(x0,y0,w,h,q)=>{ctx.beginPath();ctx.moveTo(x0+q,y0);ctx.arcTo(x0+w,y0,x0+w,y0+h,q);ctx.arcTo(x0+w,y0+h,x0,y0+h,q);ctx.arcTo(x0,y0+h,x0,y0,q);ctx.arcTo(x0,y0,x0+w,y0,q);ctx.closePath()};
  const bd=ctx.createLinearGradient(0,0,W,0);bd.addColorStop(0,"#a78bfa");bd.addColorStop(1,"#60a5fa");ctx.lineWidth=3;ctx.strokeStyle=bd;rr(22,22,W-44,H-44,22);ctx.stroke();
  ctx.lineWidth=1;ctx.strokeStyle="rgba(253,224,71,.42)";rr(32,32,W-64,H-64,16);ctx.stroke();
  if(OWL_OK)ctx.drawImage(OWL_IMG,62,56,78,78);
  ctx.fillStyle="#ffffff";ctx.font="600 27px Georgia,'Times New Roman',serif";ctx.fillText("QED Studio",156,92);
  ctx.fillStyle="#c4b5fd";ctx.font="600 12px system-ui,'Segoe UI',sans-serif";ctx.fillText("VERIFICAÇÃO FORMAL · LEAN 4 + MATHLIB",157,116);
  ctx.fillStyle="#f5f3ff";ctx.font="700 40px Georgia,'Times New Roman',serif";ctx.fillText("Certificado de Demonstração",62,204);
  ctx.fillStyle="#a5a3c9";ctx.font="17px system-ui,'Segoe UI',sans-serif";ctx.fillText("Certificamos que",62,244);
  let nm=studentName||"Estudante do QED Studio";ctx.fillStyle="#fde047";ctx.font="italic 700 36px Georgia,'Times New Roman',serif";while(ctx.measureText(nm).width>W-250&&nm.length>4)nm=nm.slice(0,-2);if(nm!==(studentName||"Estudante do QED Studio"))nm+="…";ctx.fillText(nm,62,292);
  ctx.fillStyle="#e6e4ff";ctx.font="18px system-ui,'Segoe UI',sans-serif";
  wrapLines(ctx,"concluiu "+done+" de "+ALL.length+" missões da Aventura Lean, com provas verificadas pelo Lean 4, alcançando a patente "+r[1]+" com "+x+" XP e "+stars+" estrelas.",W-270).slice(0,3).forEach((ln,i)=>ctx.fillText(ln,62,336+i*27));
  const cx=W-128,cy=H-130;const sg=ctx.createRadialGradient(cx-16,cy-16,4,cx,cy,54);sg.addColorStop(0,"#fde68a");sg.addColorStop(1,"#d97706");ctx.fillStyle=sg;ctx.beginPath();ctx.arc(cx,cy,54,0,Math.PI*2);ctx.fill();
  ctx.lineWidth=1.5;ctx.strokeStyle="rgba(255,255,255,.65)";ctx.beginPath();ctx.arc(cx,cy,45,0,Math.PI*2);ctx.stroke();
  ctx.fillStyle="#3b1d06";ctx.textAlign="center";ctx.font="700 40px Georgia,serif";ctx.fillText("∀",cx,cy+8);ctx.font="700 11px system-ui,sans-serif";ctx.fillText("Q.E.D.",cx,cy+29);ctx.textAlign="left";
  ctx.strokeStyle="rgba(230,228,255,.35)";ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(62,H-96);ctx.lineTo(320,H-96);ctx.stroke();
  ctx.fillStyle="#a5a3c9";ctx.font="13px system-ui,'Segoe UI',sans-serif";ctx.fillText("Professor(a) / Responsável",62,H-76);
  ctx.fillText("Emitido em "+new Date().toLocaleDateString("pt-BR")+" · "+r[2]+" "+r[1],372,H-76);
}
$("s_rank").onclick=()=>{
  const x=xpOf(),r=rankOf(x),done=ALL.filter(m=>PROG[m.id]).length;
  $("cert_summary").textContent="Patente atual: "+r[2]+" "+r[1]+" · "+x+" XP · "+done+"/"+ALL.length+" missões concluídas";
  drawCertificate($("cert_name").value.trim());
  $("cert_dlg").showModal();
};
$("cert_name").oninput=()=>drawCertificate($("cert_name").value.trim());
$("cert_dl").onclick=()=>{drawCertificate($("cert_name").value.trim());try{const a=document.createElement("a");a.href=$("cert_cv").toDataURL("image/png");a.download="certificado-qed-studio.png";a.click()}catch(e){toast("Não foi possível exportar a imagem neste navegador.")}};
$("cert_x").onclick=()=>$("cert_dlg").close();

// ===== Sala de Aula 5.0: professor (painel ao vivo, telão, trilhas, histórico) e aluno (entrar, presença, ajuda) =====
let SESS_STATE={code:"",name:"",host:"",student_id:"",joined:"",title:"",rev:"",last_msg:"",teacher:""},STUDIO_TIMER=null,DRAFT=null,EDIT_MI=-1,STUDIO_SESS="",STUDIO_MODE="prof",SDATA={active:[],saved:[],lan_ip:""};
let SL_PAGE={prof:"live",aluno:"aula"},LIVE=null,LIVE_SEL="",LIVE_VIEW="cards",LIVE_SORT="atencao",NEWSESS={track:"",title:"",teacher:"",scope:"AULA"},SCAN_T=null,KNOWN_STU=new Set();
const CL={ok:0,err:0,errStreak:0,errSince:0,lastInput:Date.now(),blurAt:0,help:false,helpAt:0,helpText:"",connected:null,lastOk:0,lastErr:"",msgs:[],timer:null,busy:false};
const newDraft=()=>({id:"custom_"+Date.now().toString(36),n:"",e:"🎓",c:"#8b7bff",d:"",custom:true,m:[]});
const clone=o=>JSON.parse(JSON.stringify(o));
const declHeader=src=>{const m=String(src||"").match(/\b(?:theorem|lemma|example)\b[\s\S]*?(?=:=)/);return m?m[0].replace(/\s+/g," ").trim():""};
async function copyText(t){try{await navigator.clipboard.writeText(t);toast("Copiado ✔")}catch(e){toast("Selecione o texto e copie (Ctrl+C)")}}
function showOut(id,txt){const o=$(id);o.value=txt;o.hidden=false;o.select();copyText(txt)}
function saveStudentState(){api("/api/prefs",{student_session:SESS_STATE})}
const fmtDur=s=>{s=Math.max(0,Math.round(+s||0));return s<60?s+" s":s<3600?Math.floor(s/60)+" min":Math.floor(s/3600)+" h "+String(Math.floor(s%3600/60)).padStart(2,"0")};
const initials=n=>String(n||"?").trim().split(/\s+/).slice(0,2).map(w=>w[0]||"").join("").toUpperCase()||"?";
const hueOf=n=>{let h=0;for(const c of String(n||""))h=(h*31+c.charCodeAt(0))%360;return h};
const avatar=(n,big)=>'<div class="av'+(big?" big":"")+'" style="--h:'+hueOf(n)+'">'+esc(initials(n))+'</div>';
const ST_INFO={ajuda:["✋","Pediu ajuda"],dificuldade:["🔥","Com dificuldade"],parado:["⏸","Parado"],fora:["🪟","Fora do app"],ativo:["🟢","Ativo"],concluiu:["🏁","Concluiu a trilha"],offline:["⚪","Desconectado"],pacote:["📦","Por pacote"]};
const ST_ORDER={ajuda:0,dificuldade:1,parado:2,fora:3,offline:4,ativo:5,concluiu:6,pacote:7};

// ---------- aluno: o que é enviado ao professor (o aluno vê este aviso na tela de entrada) ----------
function whereNow(){
  const st=$("studio_view");if(st&&!st.hidden)return["sala","🎓 Sala de Aula"];
  if(!$("game").hidden)return["aventura","🎮 Aventura"+(CUR?" · "+CUR.t:" · mapa")];
  if(cur>=0&&CUR&&/^aventura\//.test(F[cur].p))return["missao","🎯 Missão · "+CUR.t];
  if(cur>=0)return["editor","✏️ Editor · "+F[cur].p.split("/").pop()];
  return["inicio","🏠 Tela inicial"];
}
function sessTrack(){const t=SESS_STATE.track_file&&CUSTOM_TRACKS.find(x=>x._file===SESS_STATE.track_file);return t||CUSTOM_TRACKS.find(x=>x.n===SESS_STATE.track_name)||null}
function studentPayload(mid){
  const[view,where]=whereNow(),tr=sessTrack(),now=Date.now();
  const hidden=document.hidden||(!document.hasFocus()&&CL.blurAt&&now-CL.blurAt>60000);
  return{student_id:SESS_STATE.student_id,name:SESS_STATE.name||"Aluno",view,where,file:cur>=0?F[cur].p:"",mission:mid||(CUR?CUR.id:""),mission_title:CUR?CUR.t:"",
    errs:errL.size,warns:warnL.size,fail_streak:Math.max(CL.errStreak,CUR?(MS.fails||0):0),stuck_s:CL.errSince&&errL.size?Math.round((now-CL.errSince)/1000):0,
    idle_s:Math.round((now-CL.lastInput)/1000),hidden:!!hidden,help:CL.help,help_at:CL.helpAt,help_text:CL.helpText,
    xp:xpOf(),stars_total:Object.values(PROG).reduce((a,b)=>a+(+b||0),0),done_count:Object.keys(PROG).filter(k=>PROG[k]>0).length,
    done_ids:tr?(tr.m||[]).filter(m=>PROG[m.id]>0).map(m=>m.id):[],fails:MS.fails||0,hints_used:MS.hints||0,sol_used:!!MS.sol,last_error:(errL.size&&CL.errTxt)||(CUR&&LAST_ERR_TXT)||"",
    checks_ok:CL.ok,checks_err:CL.err,last_msg:+SESS_STATE.last_msg||0}
}
["pointerdown","keydown","wheel"].forEach(ev=>addEventListener(ev,()=>{CL.lastInput=Date.now()},{capture:true,passive:true}));
addEventListener("pointermove",()=>{const n=Date.now();if(n-CL.lastInput>5000)CL.lastInput=n},{passive:true});
addEventListener("blur",()=>{CL.blurAt=Date.now()});addEventListener("focus",()=>{CL.blurAt=0;CL.lastInput=Date.now()});
document.addEventListener("visibilitychange",()=>{if(SESS_STATE.joined&&!document.hidden)classBeat()});
function classOnCheck(d){if(!d||!Array.isArray(d.messages))return;const er=d.messages.filter(m=>m.sev==="error");if(er.length){CL.err++;CL.errStreak++;if(!CL.errSince)CL.errSince=Date.now();CL.errTxt="linha "+er[0].line+": "+String(er[0].text||"").split("\n")[0]}else{CL.ok++;CL.errStreak=0;CL.errSince=0;CL.errTxt=""}}
{const _r0=render;render=function(d){_r0(d);try{classOnCheck(d)}catch(e){}}}
async function classBeat(){
  if(!SESS_STATE.joined||!SESS_STATE.code||CL.busy)return null;CL.busy=true;
  let r;try{r=await api("/api/class/beat",{host:SESS_STATE.host||"",code:SESS_STATE.code,payload:studentPayload()})}finally{CL.busy=false}
  if(r&&r.ended&&CL.lastOk){  // já estava na aula e o professor encerrou
    SESS_STATE.joined="";CL.help=false;saveStudentState();startClassTimer();drawPill();
    showClassMsg({text:"A aula “"+(SESS_STATE.title||"")+"” foi encerrada pelo professor. Seu trabalho continua salvo aqui.",kind:"msg",at:new Date().toLocaleTimeString().slice(0,5)});
    if($("sl_conn"))drawPage();return r}
  if(!r||r.error){CL.connected=false;CL.lastErr=(r&&r.error)||"sem resposta";drawPill();if($("sl_conn"))drawStudentLive();return r}
  CL.connected=true;CL.lastOk=Date.now();CL.lastErr="";
  if(r.title&&r.title!==SESS_STATE.title){SESS_STATE.title=r.title;saveStudentState()}
  if(CL.silent){CL.silent=false;for(const m of(r.msgs||[]))if(m.id>(+SESS_STATE.last_msg||0))SESS_STATE.last_msg=String(m.id);r.msgs=[]}  // recados de antes da entrada não aparecem
  if(r.help_ack){CL.help=false;CL.helpAt=0;CL.helpText=""}
  for(const m of(r.msgs||[])){if(m.id>(+SESS_STATE.last_msg||0)){SESS_STATE.last_msg=String(m.id);CL.msgs.push(m);showClassMsg(m)}}
  if(r.rev&&String(r.rev)!==String(SESS_STATE.rev)){await fetchClassTrack(true);SESS_STATE.rev=String(r.rev)}
  saveStudentState();drawPill();if($("sl_conn"))drawStudentLive();return r;
}
async function sendSessionProgress(mid){if(!SESS_STATE.code)return{skipped:true};if(SESS_STATE.joined)return await classBeat()||{};
  const enc=await api("/api/session/packet/encode",{code:SESS_STATE.code,payload:studentPayload(mid)});if(!enc.packet)return enc;
  return await api("/api/session/relay",{host:SESS_STATE.host||"",code:SESS_STATE.code,packet:enc.packet})}
function startClassTimer(){if(CL.timer)clearInterval(CL.timer);CL.timer=SESS_STATE.joined?setInterval(classBeat,8000):null}
async function fetchClassTrack(announce){
  const r=await api("/api/session/fetch",{host:SESS_STATE.host||"",code:SESS_STATE.code});
  if(r.error)return r;
  if(r.track){const old=SESS_STATE.track_file;const s=await saveTrackAndReload(r.track);
    if(s&&old&&old!==s.file){await api("/api/tracks/delete",{slug:old.replace(/\.json$/,"")});await reloadCustomTracks()}  // a trilha anterior desta aula é substituída
    if(s){SESS_STATE.track_file=s.file;SESS_STATE.track_name=s.track.n;if(announce)toast("📚 Trilha da aula recebida: "+s.track.n)}}
  return r;
}
function showClassMsg(m){
  let b=$("class_msg");if(!b){b=el("div","");b.id="class_msg";document.body.append(b)}
  const icon=m.kind==="ack"?"👀":m.kind==="track"?"📚":"📣";
  b.innerHTML='<div class="cm-i">'+icon+'</div><div class="cm-t"><small>Professor · '+esc(m.at||"")+'</small><div>'+esc(m.text)+'</div></div><button aria-label="Fechar">✕</button>';
  b.className="show";b.querySelector("button").onclick=()=>{b.className=""};
  clearTimeout(b._t);b._t=setTimeout(()=>{b.className=""},m.kind==="ack"?9000:15000);
}
function drawPill(){
  let p=$("class_pill");if(!p)return;p.hidden=!SESS_STATE.joined;if(!SESS_STATE.joined)return;
  const ok=CL.connected!==false;
  p.innerHTML='<span class="dot '+(ok?"on":"off")+'"></span><span class="cp-t">'+esc(SESS_STATE.title||"Aula")+'</span><button id="cp_help" class="'+(CL.help?"on":"")+'" title="'+(CL.help?"Cancelar pedido de ajuda":"Pedir ajuda ao professor")+'">✋<span> '+(CL.help?"Aguardando":"Ajuda")+'</span></button>';
  p.title=ok?"Você está na aula “"+(SESS_STATE.title||"")+"”. Clique para ver.":"Sem conexão com o professor: "+CL.lastErr;
  p.onclick=e=>{if(e.target.closest("#cp_help"))return;openStudio("aluno")};
  $("cp_help").onclick=e=>{e.stopPropagation();toggleHelp()};
}
function toggleHelp(text){CL.help=!CL.help;CL.helpAt=CL.help?Date.now():0;CL.helpText=CL.help?(text||""):"";toast(CL.help?"✋ Pedido de ajuda enviado ao professor":"Pedido de ajuda cancelado");drawPill();classBeat();if($("sl_conn"))drawStudentLive()}

// ---------- trilhas ----------
async function saveTrackAndReload(tr){const s=await api("/api/tracks/save",{track:tr});if(s.error){toast(s.error);return null}await reloadCustomTracks();return s}
async function importTrackText(raw,key){
  const v=String(raw||"").trim();if(!v){toast("Cole um código QEDSESS:… ou QEDTRACK:…");return}
  let tr=null;
  if(v.startsWith("QEDTRACK:")){const r=await api("/api/track/decode",{token:v});if(r.error){toast(r.error);return}tr=r.track}
  else{if(!key){toast("Informe o código da aula para decifrar.");return}const r=await api("/api/session/packet/decode",{code:key,packet:v});if(r.error){toast(r.error);return}tr=r.data&&r.data.track;if(!tr){toast("Este pacote não contém trilha.");return}}
  const s=await saveTrackAndReload(tr);if(s)toast("Trilha importada na Aventura: "+s.track.n);return s;
}
async function reloadCustomTracks(){const d=await api("/api/tracks");CUSTOM_TRACKS=d.tracks||[];rebuildWorlds()}
function importTrackDialog(){$("game").hidden=true;openStudio("aluno","semrede")}
function buildStudioOverlay(){
  let st=$("studio_view");
  if(!st){st=el("div","sala");st.id="studio_view";st.hidden=true;document.body.append(st);new MutationObserver(syncMode).observe(st,{attributes:true,attributeFilter:["hidden"]})}
  return st;
}
const SALA_HTML=`<aside class="sl-nav">
  <div class="sl-brand"><div class="sl-logo">🎓</div><div><b>Sala de Aula</b><small>professor e alunos, ao vivo</small></div></div>
  <div class="sl-role" role="tablist"><button data-role="prof">🧑‍🏫 Professor</button><button data-role="aluno">🎒 Aluno</button></div>
  <nav id="sl_menu"></nav>
  <div class="sl-foot"><button id="st_close">← Voltar ao editor</button></div>
</aside>
<main class="sl-main" id="sl_main"></main>`;
const MENU={prof:[["live","📡","Ao vivo"],["trilhas","🧭","Trilhas"],["historico","🗂","Histórico"]],aluno:[["aula","🎒","Minha aula"],["semrede","📦","Sem rede"]]};
function drawMenu(){
  document.querySelectorAll(".sl-role [data-role]").forEach(b=>{b.classList.toggle("on",b.dataset.role===STUDIO_MODE);b.setAttribute("aria-selected",b.dataset.role===STUDIO_MODE)});
  const m=$("sl_menu");m.textContent="";
  MENU[STUDIO_MODE].forEach(([k,i,t])=>{const b=el("button",SL_PAGE[STUDIO_MODE]===k?"on":"");b.innerHTML='<span class="mi">'+i+'</span>'+t;
    if(k==="live"&&(SDATA.active||[]).length){const n=(SDATA.active||[]).length;b.innerHTML+='<span class="live-dot" title="'+n+' sala(s) aberta(s)"></span>'}
    if(k==="aula"&&SESS_STATE.joined)b.innerHTML+='<span class="live-dot"></span>';
    b.onclick=()=>{SL_PAGE[STUDIO_MODE]=k;drawPage()};m.append(b)});
}
async function openStudio(mode,page){
  if(typeof mode!=="string")mode=null;
  closeSideOverlays();closeSideOverlay();
  STUDIO_MODE=mode||(SESS_STATE.joined?"aluno":(()=>{try{return localStorage.getItem("qed_sala_role")||"prof"}catch(e){return"prof"}})());
  if(page)SL_PAGE[STUDIO_MODE]=page;
  const st=buildStudioOverlay();st.innerHTML=SALA_HTML;st.hidden=false;
  await reloadCustomTracks();if(!DRAFT)DRAFT=newDraft();
  await refreshSess();
  $("st_close").onclick=closeSideOverlays;
  document.querySelectorAll(".sl-role [data-role]").forEach(b=>b.onclick=()=>{STUDIO_MODE=b.dataset.role;try{localStorage.setItem("qed_sala_role",STUDIO_MODE)}catch(e){}drawPage()});
  drawPage();
  STUDIO_TIMER=setInterval(studioTick,2000);
}
function studioTick(){const st=$("studio_view");if(!st||st.hidden)return;if(STUDIO_MODE==="prof"&&SL_PAGE.prof==="live")liveRefresh();}
function drawPage(){
  if(SCAN_T){clearInterval(SCAN_T);SCAN_T=null}
  drawMenu();const M=$("sl_main");M.scrollTop=0;M.textContent="";
  const p=SL_PAGE[STUDIO_MODE];
  if(STUDIO_MODE==="prof"){if(p==="live")drawLive();else if(p==="trilhas")drawTrilhas();else drawHistorico()}
  else{if(p==="aula")drawStudent();else drawSemRede()}
}
async function refreshSess(){
  const sd=await api("/api/sessions");if(sd.error)return;SDATA=sd;const act=sd.active||[];
  if(!act.find(a=>a.code===STUDIO_SESS))STUDIO_SESS=act.length?act[act.length-1].code:"";
}

// ---------- PROFESSOR · Ao vivo ----------
function drawLive(){
  const M=$("sl_main");
  if(!STUDIO_SESS){drawOpenClass();return}
  M.innerHTML=`<div class="lv-head"><div class="lv-title"><div class="eyebrow" id="lv_eb"></div><h1 id="lv_t"></h1><div class="chips" id="lv_chips"></div></div>
   <div class="lv-act"><button class="pri bb" id="lv_join">📽 Telão de entrada</button><button id="lv_msg">📣 Mensagem</button><button id="lv_tr">🧭 Trilha</button>
   <div class="menu-wrap"><button id="lv_more" aria-haspopup="true">⋯</button><div class="menu" id="lv_menu" hidden>
    <button data-a="net">🔌 Testar a rede</button><button data-a="save">💾 Salvar retrato no histórico</button><button data-a="csv">📊 Exportar turma (CSV)</button><button data-a="pkt">🔐 Trilha cifrada (sem rede)</button><button data-a="new">＋ Abrir outra sala</button><hr><button data-a="close" class="danger">⏹ Encerrar a aula</button></div></div></div></div>
  <div class="join-strip" id="lv_strip"></div>
  <div class="kpis" id="lv_kpis"></div>
  <div class="lv-tools"><div class="seg" id="lv_view"><button data-v="cards">▦ Cartões</button><button data-v="mapa">▤ Mapa da trilha</button><button data-v="tempo">⏱ Linha do tempo</button></div>
   <select id="lv_sort"><option value="atencao">Precisam de atenção primeiro</option><option value="nome">Nome</option><option value="progresso">Progresso</option></select></div>
  <div id="lv_body"></div><aside class="drawer" id="lv_drawer" hidden></aside><textarea class="fld mono" id="sess_out" rows="2" hidden readonly></textarea>`;
  const act=SDATA.active||[];
  if(act.length>1){const sw=el("div","sess-switch");act.forEach(a=>{const b=el("button",a.code===STUDIO_SESS?"on":"",a.title);b.onclick=()=>{STUDIO_SESS=a.code;LIVE=null;drawLive()};sw.append(b)});M.prepend(sw)}
  $("lv_join").onclick=openProjectorJoin;$("lv_msg").onclick=()=>msgDialog("*");$("lv_tr").onclick=trackDialog;
  $("lv_more").onclick=e=>{e.stopPropagation();$("lv_menu").hidden=!$("lv_menu").hidden};
  M.onclick=e=>{if(!e.target.closest(".menu-wrap")&&$("lv_menu"))$("lv_menu").hidden=true};
  $("lv_menu").querySelectorAll("[data-a]").forEach(b=>b.onclick=()=>{$("lv_menu").hidden=true;liveAction(b.dataset.a)});
  $("lv_view").querySelectorAll("[data-v]").forEach(b=>b.onclick=()=>{LIVE_VIEW=b.dataset.v;drawLiveBody()});
  $("lv_sort").value=LIVE_SORT;$("lv_sort").onchange=e=>{LIVE_SORT=e.target.value;drawLiveBody()};
  liveRefresh(true);
}
async function liveRefresh(first){
  if(!STUDIO_SESS||!$("lv_body"))return;
  const s=await api("/api/class/state?code="+encodeURIComponent(STUDIO_SESS));
  if(s.error){STUDIO_SESS="";await refreshSess();drawPage();return}
  const known=new Set((LIVE?LIVE.students:[]).map(u=>u.student_id));
  LIVE=s;
  s.students.forEach(u=>{if(u.status==="ativo"&&s.track_total&&u.track_done>=s.track_total)u.status="concluiu";if(!first&&!known.has(u.student_id))toast("👋 "+u.name+" entrou na aula")});
  const helpN=s.students.filter(u=>u.status==="ajuda").length;if(helpN>(LIVE_HELP||0)&&!first)toast("✋ Alguém pediu ajuda");LIVE_HELP=helpN;
  drawLiveHead();drawLiveBody();if(LIVE_SEL)drawDrawer();if($("pj_live"))drawProjector();
}
let LIVE_HELP=0;
function drawLiveHead(){
  const s=LIVE;if(!s||!$("lv_t"))return;
  $("lv_eb").textContent={AULA:"Aula",MODULO:"Módulo",CURSO:"Curso"}[s.scope]||"Aula";$("lv_t").textContent=s.title;
  $("lv_chips").innerHTML='<span class="chip"><span class="rec"></span>ao vivo há '+fmtDur(s.elapsed_s)+'</span><span class="chip">📚 '+esc(s.track&&s.track.n?s.track.n+" · "+s.track_total+" missões":"sem trilha")+'</span>'+(s.teacher?'<span class="chip">🧑‍🏫 '+esc(s.teacher)+'</span>':"");
  $("lv_strip").innerHTML='<div class="js-step"><b>Como os alunos entram</b>No QED Studio: 🎓 <b>Sala</b> → <b>Aluno</b> → digitar o código. Basta estar na mesma rede (Wi-Fi) que você.'+(s.code_ok?"":' <b style="color:var(--wa)">Código antigo: só funciona neste computador; abra outra sala.</b>')+'</div>'
   +'<div class="js-code" title="Código da aula"><small>código</small><span>'+esc(s.code)+'</span><button id="cp_code" title="Copiar código">⧉</button></div>';
  $("cp_code").onclick=()=>copyText(s.code);
  const c=s.counts||{},st=s.students,n=st.length,on=st.filter(u=>!["offline","pacote"].includes(u.status)).length;
  const avg=n&&s.track_total?Math.round(100*st.reduce((a,u)=>a+u.track_done,0)/(n*s.track_total)):0;
  const k=(ic,v,t,cls,tip)=>'<div class="kpi '+cls+'" title="'+esc(tip||"")+'"><div class="kv">'+ic+' '+v+'</div><div class="kt">'+t+'</div></div>';
  $("lv_kpis").innerHTML=k("👥",on+'<small>/'+n+'</small>',"conectados","",n+" aluno(s) já entraram")
    +k("✋",c.ajuda||0,"pedindo ajuda",(c.ajuda?"hot pulse":""))+k("🔥",c.dificuldade||0,"com dificuldade",c.dificuldade?"warn":"","3+ verificações seguidas com erro, ou 5 min travado no mesmo erro")
    +k("⏸",(c.parado||0)+(c.fora||0),"parados ou fora",((c.parado||0)+(c.fora||0))?"amber":"","sem mexer há 3 min, ou com o app minimizado/em segundo plano")
    +'<div class="kpi wide"><div class="kv">📈 '+(s.track_total?avg+"%":"—")+'</div><div class="kt">progresso médio na trilha</div><div class="bar"><i style="width:'+avg+'%"></i></div></div>';
  $("lv_view").querySelectorAll("[data-v]").forEach(b=>b.classList.toggle("on",b.dataset.v===LIVE_VIEW));
}
function sortedStudents(){
  const st=[...(LIVE?LIVE.students:[])];
  if(LIVE_SORT==="nome")st.sort((a,b)=>a.name.localeCompare(b.name));
  else if(LIVE_SORT==="progresso")st.sort((a,b)=>b.track_done-a.track_done||b.xp-a.xp);
  else st.sort((a,b)=>ST_ORDER[a.status]-ST_ORDER[b.status]||(b.idle_now||0)-(a.idle_now||0)||a.name.localeCompare(b.name));
  return st;
}
function stuMeta(u){
  const m=[];
  if(u.status==="offline")m.push("🔌 sem sinal há "+fmtDur(u.seen_ago));
  else if(u.status==="pacote")m.push("📦 enviado às "+esc(u.updated_at));
  else{if(u.fail_streak)m.push("✖ "+u.fail_streak+" erro"+(u.fail_streak>1?"s":"")+" seguido"+(u.fail_streak>1?"s":""));
    if(u.stuck_s>=60)m.push("⏳ "+fmtDur(u.stuck_s)+" no mesmo erro");
    if((u.idle_now||0)>=60)m.push("⏸ parado "+fmtDur(u.idle_now));
    if(u.hints_used)m.push("💡 "+u.hints_used+" dica"+(u.hints_used>1?"s":""));if(u.sol_used)m.push("👁 viu a solução")}
  return m;
}
function drawLiveBody(){
  const B=$("lv_body");if(!B||!LIVE)return;const st=sortedStudents();
  $("lv_view").querySelectorAll("[data-v]").forEach(b=>b.classList.toggle("on",b.dataset.v===LIVE_VIEW));
  if(!st.length){B.innerHTML='<div class="empty"><div class="em-i">🪑</div><h2>Aguardando os alunos…</h2><p>Projete o <b>telão de entrada</b>: ele mostra o código e quem já entrou. No QED Studio dos alunos: <b>🎓 Sala → Aluno</b>, a aula aparece na lista.</p><button class="pri bb" id="em_join">📽 Abrir o telão de entrada</button></div>';$("em_join").onclick=openProjectorJoin;return}
  const tot=LIVE.track_total;
  if(LIVE_VIEW==="mapa"){
    if(!tot){B.innerHTML='<div class="empty small"><p>Esta aula não tem trilha. Use <b>🧭 Trilha</b> para enviar uma à turma.</p></div>';return}
    const ms=LIVE.track_missions;
    let h='<div class="mapa"><table><thead><tr><th>Aluno</th>'+ms.map((m,i)=>'<th title="'+esc(m.t)+'"><span>'+(i+1)+'</span><small>'+esc(String(m.t).slice(0,14))+'</small></th>').join("")+'<th>Agora</th></tr></thead><tbody>';
    st.forEach(u=>{const d=new Set(u.done_ids||[]);h+='<tr data-sid="'+esc(u.student_id)+'"><td><div class="mp-n">'+avatar(u.name)+'<span>'+esc(u.name)+'</span><i class="sdot s-'+u.status+'"></i></div></td>'
      +ms.map(m=>{const now=u.mission===m.id&&!d.has(m.id);const bad=now&&(u.status==="dificuldade"||u.status==="ajuda");return'<td><span class="cell '+(d.has(m.id)?"ok":bad?"bad":now?"now":"")+'" title="'+esc(m.t)+(d.has(m.id)?": concluída":now?": trabalhando agora":"")+'">'+(d.has(m.id)?"✓":bad?"!":now?"•":"")+'</span></td>'}).join("")
      +'<td class="mp-w">'+esc(u.where||"—")+'</td></tr>'});
    B.innerHTML=h+'</tbody></table><div class="legend"><span class="cell ok">✓</span> concluída <span class="cell now">•</span> trabalhando <span class="cell bad">!</span> travado / pediu ajuda</div></div>';
    B.querySelectorAll("tr[data-sid]").forEach(r=>r.onclick=()=>openDrawer(r.dataset.sid));return;
  }
  if(LIVE_VIEW==="tempo"){
    const ev=[];st.forEach(u=>(u.events||[]).forEach(e=>ev.push(Object.assign({n:u.name,sid:u.student_id},e))));ev.sort((a,b)=>b.t-a.t);
    B.innerHTML='<div class="timeline">'+(ev.slice(0,80).map(e=>'<div class="tl-row" data-sid="'+esc(e.sid)+'"><span class="tl-at">'+esc(e.at)+'</span>'+avatar(e.n)+'<b>'+esc(e.n)+'</b><span class="tl-i">'+e.i+'</span><span class="tl-x">'+esc(e.x)+'</span></div>').join("")||'<div class="hint">Nada ainda.</div>')+'</div>';
    B.querySelectorAll("[data-sid]").forEach(r=>r.onclick=()=>openDrawer(r.dataset.sid));return;
  }
  const G=el("div","grid");
  st.forEach(u=>{const[ic,lb]=ST_INFO[u.status]||["",""],pct=tot?Math.round(100*u.track_done/tot):0;
    const c=el("div","sc s-"+u.status+(u.student_id===LIVE_SEL?" sel":""));c.tabIndex=0;
    c.innerHTML='<div class="sc-top">'+avatar(u.name)+'<div class="sc-n"><b title="'+esc(u.name)+'">'+esc(u.name)+'</b><small title="'+esc(u.where||"")+'">'+esc(u.where||(u.mission?"Missão "+u.mission:"—"))+'</small></div></div>'
      +'<div class="sc-prog"><span class="pill">'+ic+' '+lb+'</span>'+(tot?'<div class="bar"><i style="width:'+pct+'%"></i></div><small>'+u.track_done+'/'+tot+'</small>':'<span style="flex:1"></span><small>'+(+u.done_count||0)+' missões · '+(+u.xp||0)+' XP</small>')+'</div>'
      +'<div class="sc-meta">'+stuMeta(u).map(x=>'<span>'+x+'</span>').join("")+'</div>'
      +(u.last_error&&u.errs?'<div class="sc-err" title="'+esc(u.last_error)+'">'+esc(u.last_error)+'</div>':"")
      +(u.status==="ajuda"?'<div class="sc-help">'+(u.help_text?'“'+esc(u.help_text)+'”':"")+'<button class="pri" data-ack="'+esc(u.student_id)+'">👀 Vou ajudar</button></div>':"");
    c.onclick=e=>{if(e.target.dataset.ack){e.stopPropagation();ackHelp(e.target.dataset.ack);return}openDrawer(u.student_id)};
    c.onkeydown=e=>{if(e.key==="Enter")openDrawer(u.student_id)};G.append(c)});
  B.textContent="";B.append(G);
}
async function ackHelp(sid){const r=await api("/api/class/ack",{code:STUDIO_SESS,sid});toast(r.ok?"O aluno foi avisado de que você vai ajudar":"✖ "+r.error);liveRefresh()}
function openDrawer(sid){LIVE_SEL=sid;drawDrawer();document.querySelectorAll(".sc").forEach(c=>c.classList.remove("sel"))}
function drawDrawer(){
  const D=$("lv_drawer");if(!D||!LIVE)return;const u=LIVE.students.find(x=>x.student_id===LIVE_SEL);if(!u){D.hidden=true;LIVE_SEL="";return}
  const[ic,lb]=ST_INFO[u.status]||["",""],tot=LIVE.track_total;
  const box=(v,t)=>'<div class="dbx"><b>'+v+'</b><small>'+t+'</small></div>';
  D.innerHTML='<button class="dr-x" aria-label="Fechar">✕</button><div class="dr-h">'+avatar(u.name,1)+'<div><h2>'+esc(u.name)+'</h2><span class="pill s-'+u.status+'">'+ic+' '+lb+'</span></div></div>'
   +'<div class="dr-where">📍 '+esc(u.where||"—")+(u.file?'<small>'+esc(u.file)+'</small>':"")+'</div>'
   +'<div class="dgrid">'+box(tot?u.track_done+"/"+tot:(+u.done_count||0),"missões")+box(+u.xp||0,"XP")+box(u.fail_streak||0,"erros seguidos")+box((u.checks_ok||0)+" / "+(u.checks_err||0),"verificações ✔ / ✖")+box(u.hints_used||0,"dicas")+box(u.idle_now!=null?fmtDur(u.idle_now):"—","sem mexer")+box(fmtDur(u.in_class_s),"na aula")+box(u.app_version?"v"+esc(u.app_version):"—","versão")+'</div>'
   +(u.last_error?'<div class="h">Último erro do Lean</div><pre class="dr-err">'+esc(u.last_error)+'</pre>':"")
   +(u.help_text&&u.status==="ajuda"?'<div class="h">Pedido de ajuda</div><div class="dr-help">“'+esc(u.help_text)+'”</div>':"")
   +'<div class="dr-act">'+(u.status==="ajuda"?'<button class="pri" id="dr_ack">👀 Vou ajudar</button>':"")+'<button id="dr_msg">💬 Mensagem só para '+esc(u.name.split(" ")[0])+'</button><button id="dr_rm" title="Tira da lista (se ele continuar conectado, volta a aparecer)">Remover</button></div>'
   +'<div class="h">O que aconteceu</div><div class="dr-ev">'+((u.events||[]).slice().reverse().map(e=>'<div><span>'+esc(e.at)+'</span>'+e.i+' '+esc(e.x)+'</div>').join("")||'<div class="hint">Nada ainda.</div>')+'</div>';
  D.hidden=false;D.querySelector(".dr-x").onclick=()=>{D.hidden=true;LIVE_SEL="";drawLiveBody()};
  if($("dr_ack"))$("dr_ack").onclick=()=>ackHelp(u.student_id);
  $("dr_msg").onclick=()=>msgDialog(u.student_id,u.name);
  $("dr_rm").onclick=async()=>{if(!confirm("Tirar "+u.name+" da lista?"))return;await api("/api/class/remove",{code:STUDIO_SESS,sid:u.student_id});D.hidden=true;LIVE_SEL="";liveRefresh()};
}
function salaModal(html){let m=$("sala_modal");if(!m){m=document.createElement("dialog");m.id="sala_modal";m.className="sala-modal";document.body.append(m)}m.innerHTML=html;if(!m.open)m.showModal();return m}
function msgDialog(to,name){
  const m=salaModal('<h3>'+(to==="*"?"📣 Mensagem para a turma toda":"💬 Mensagem para "+esc(name))+'</h3><div class="tpl">'+["Faltam 10 minutos!","Olhem para o telão, por favor.","Salvem o trabalho antes de sair.","Ótimo trabalho, turma! 🎉","Tentem usar a tática simp."].map(t=>'<button>'+esc(t)+'</button>').join("")+'</div><textarea class="fld" id="mm_t" rows="3" maxlength="280" placeholder="Escreva a mensagem (aparece na tela do aluno)"></textarea><div class="row" style="justify-content:flex-end"><button id="mm_x">Cancelar</button><button class="pri" id="mm_s">Enviar</button></div>');
  m.querySelectorAll(".tpl button").forEach(b=>b.onclick=()=>{$("mm_t").value=b.textContent;$("mm_t").focus()});
  $("mm_x").onclick=()=>m.close();$("mm_t").focus();
  $("mm_s").onclick=async()=>{const t=$("mm_t").value.trim();if(!t){$("mm_t").focus();return}const r=await api("/api/class/message",{code:STUDIO_SESS,text:t,to});if(r.error){toast(r.error);return}m.close();toast("Mensagem enviada — chega em até 8 s")};
}
function trackDialog(){
  const cur=LIVE&&LIVE.track;
  const m=salaModal('<h3>🧭 Trilha desta aula</h3><p class="hint">A trilha escolhida vai para todos os alunos, inclusive os que já entraram (chega em até 8 s).</p><div class="tcards" id="td_cards"></div><div class="row" style="justify-content:flex-end"><button id="td_x">Fechar</button></div>');
  const C=$("td_cards");
  const card=(t,val,title,sub,on)=>{const b=el("button","tcard"+(on?" on":""));b.innerHTML='<span class="te">'+t+'</span><b>'+esc(title)+'</b><small>'+esc(sub)+'</small>';b.onclick=async()=>{const tr=val==="-"?null:CUSTOM_TRACKS.find(x=>x._file===val);const r=await api("/api/class/track",{code:STUDIO_SESS,track:tr?Object.fromEntries(Object.entries(tr).filter(([k])=>!k.startsWith("_"))):null});if(r.error){toast(r.error);return}m.close();toast(tr?"📚 Trilha “"+tr.n+"” enviada à turma":"Aula sem trilha");liveRefresh()};C.append(b)};
  CUSTOM_TRACKS.forEach(t=>card(t.e||"🎓",t._file,t.n,(t.m||[]).length+" missões",cur&&cur.n===t.n));
  card("👀","-","Sem trilha","só acompanhar",!cur);
  if(!CUSTOM_TRACKS.length)C.prepend(el("div","hint","Você ainda não criou trilhas. Vá em 🧭 Trilhas no menu."));
  $("td_x").onclick=()=>m.close();
}
async function liveAction(a){
  const s=LIVE;if(!s)return;
  if(a==="net")netCheckDialog();
  else if(a==="save"){const r=await api("/api/session/save",{code:s.code});toast(r.error||"Retrato salvo no histórico ✔")}
  else if(a==="csv")exportCSV({code:s.code,students:Object.fromEntries(s.students.map(u=>[u.student_id,u]))});
  else if(a==="pkt"){if(!s.track){toast("Esta aula não tem trilha");return}const r=await api("/api/session/packet/encode",{code:s.code,payload:{track:s.track,title:s.title,scope:s.scope}});if(r.error){toast(r.error);return}showOut("sess_out",r.packet);toast("Pacote copiado: envie aos alunos sem rede junto com o código")}
  else if(a==="new"){STUDIO_SESS="";drawOpenClass(true)}
  else if(a==="close"){if(!confirm("Encerrar a aula “"+s.title+"”?\n\nA turma é salva no Histórico e os alunos são desconectados."))return;await api("/api/class/message",{code:s.code,text:"A aula foi encerrada. Obrigado pela participação!",to:"*"});const r=await api("/api/session/close",{code:s.code,archive:true});if(r.error){toast(r.error);return}STUDIO_SESS="";LIVE=null;await refreshSess();drawPage();toast("Aula encerrada e salva no Histórico")}
}
async function netCheckDialog(){
  const m=salaModal('<h3>🔌 Testar a rede</h3><p class="hint">⏳ Verificando…</p>');
  const r=await api("/api/class/netcheck",{});
  const row=(ok,t,d)=>'<div class="nc '+(ok===true?"ok":ok===false?"bad":"")+'"><b>'+(ok===true?"✔":ok===false?"✖":"•")+' '+t+'</b><small>'+d+'</small></div>';
  const pub=/Public/i.test(r.profile||"");
  m.innerHTML='<h3>🔌 Testar a rede</h3>'
   +row(r.lan_ip_ok,"Conectado a uma rede local",r.lan_ip_ok?"Os alunos precisam estar nesta mesma rede (Wi-Fi ou cabo).":"Este computador não está em nenhuma rede local: conecte ao Wi-Fi da escola e abra a sala de novo.")
   +row(r.listener,"Sala aberta para a rede",r.listener?"O QED Studio está recebendo alunos.":"Não consegui abrir a porta na rede local.")
   +row(r.self_reach,"O código leva até este computador",r.self_reach?"Testado agora.":"O teste falhou: veja o Firewall abaixo.")
   +row(r.port_in_code,"Porta do programa",r.port_in_code?"OK.":"O programa foi aberto com uma porta fora de 8877–8892: feche e abra sem --port.")
   +(r.profile?row(!pub,"Tipo de rede do Windows: "+esc(r.profile),pub?"A rede está como <b>Pública</b>: o Windows bloqueia os alunos. Em Configurações → Rede e Internet → (sua rede) → marque <b>Rede privada</b>, ou permita o QED Studio no Firewall.":"Rede privada: os alunos podem entrar."):"")
   +(r.adapters>1?row(null,"Vários adaptadores de rede ("+r.adapters+")","Com VPN ligada (ex.: Cloudflare WARP), desligue-a durante a aula se os alunos não conseguirem entrar."):"")
   +'<div class="row" style="justify-content:flex-end"><button id="nc_x">Fechar</button></div>';
  $("nc_x").onclick=()=>m.close();
}
function openProjectorJoin(){
  let p=$("pj_live");if(!p){p=el("div","pj-join");p.id="pj_live";document.body.append(p)}
  p.hidden=false;drawProjector();
  const close=()=>{p.hidden=true;p.remove();document.removeEventListener("keydown",esc_)};const esc_=e=>{if(e.key==="Escape")close()};document.addEventListener("keydown",esc_);
  p.onclick=e=>{if(e.target.closest(".pj-x"))close()};
}
function drawProjector(){
  const p=$("pj_live"),s=LIVE;if(!p||!s)return;
  const names=s.students.map(u=>u.name);
  p.innerHTML='<button class="pj-x">✕ Fechar (Esc)</button><div class="pj-in"><div class="pj-eb">'+({AULA:"Aula",MODULO:"Módulo",CURSO:"Curso"}[s.scope]||"Aula")+(s.teacher?" · "+esc(s.teacher):"")+'</div><h1>'+esc(s.title)+'</h1>'
   +'<div class="pj-steps"><div><span>1</span>Abra o <b>QED Studio</b></div><div><span>2</span>Clique em <b>🎓 Sala</b> → <b>Aluno</b></div><div><span>3</span>Digite o <b>código</b></div></div>'
   +'<div class="pj-code">'+esc(s.code)+'</div><div class="pj-addr">esteja na mesma rede Wi-Fi da sala</div>'
   +'<div class="pj-who"><div class="pj-n">'+names.length+' aluno'+(names.length===1?"":"s")+' na sala</div><div class="pj-chips">'+names.map(n=>'<span>'+avatar(n)+esc(n)+'</span>').join("")+'</div></div></div>';
}
function drawOpenClass(another){
  const M=$("sl_main");
  M.innerHTML=`<div class="hero"><div class="eyebrow">Professor</div><h1>Abrir uma sala</h1><p>Escolha a trilha, dê um nome e abra. Os alunos encontram a sala sozinhos na rede da escola, e você acompanha todos ao vivo.</p></div>
  <section class="step"><div class="sn">1</div><div class="sb"><h2>Qual trilha a turma vai fazer?</h2><div class="tcards" id="oc_tracks"></div></div></section>
  <section class="step"><div class="sn">2</div><div class="sb"><h2>Como se chama a aula?</h2>
   <div class="row"><input id="oc_title" placeholder="Ex.: Cálculo 1 — Aula 3: Indução" style="flex:2;min-width:220px;width:auto"><input id="oc_teacher" placeholder="Seu nome (aparece para os alunos)" style="flex:1;min-width:180px;width:auto"></div>
   <div class="seg" id="oc_scope"><button data-s="AULA">Aula</button><button data-s="MODULO">Módulo</button><button data-s="CURSO">Curso</button></div></div></section>
  <section class="step"><div class="sn">3</div><div class="sb"><button class="pri huge" id="oc_go">🚀 Abrir a sala</button><p class="hint">Os alunos entram só com o código, na mesma rede (Wi-Fi) que você. O QED Studio recebe alunos só enquanto houver sala aberta. No Windows, permita o acesso em <b>Redes privadas</b> se o Firewall perguntar.</p></div></section>`;
  if(another||(SDATA.active||[]).length){const sw=el("div","sess-switch");(SDATA.active||[]).forEach(a=>{const b=el("button","","↩ "+a.title);b.onclick=()=>{STUDIO_SESS=a.code;drawLive()};sw.append(b)});if(sw.children.length){sw.prepend(el("span","hint","Salas abertas:"));M.prepend(sw)}}
  const T=$("oc_tracks");
  const card=(e,val,title,sub)=>{const b=el("button","tcard"+(NEWSESS.track===val?" on":""));b.innerHTML='<span class="te">'+e+'</span><b>'+esc(title)+'</b><small>'+esc(sub)+'</small>';b.onclick=()=>{if(val==="+"){SL_PAGE.prof="trilhas";DRAFT=newDraft();drawPage();return}NEWSESS.track=val;T.querySelectorAll(".tcard").forEach(x=>x.classList.remove("on"));b.classList.add("on")};T.append(b)};
  if(!NEWSESS.track)NEWSESS.track=CUSTOM_TRACKS.length?CUSTOM_TRACKS[CUSTOM_TRACKS.length-1]._file:"-";
  CUSTOM_TRACKS.forEach(t=>card(t.e||"🎓",t._file,t.n,(t.m||[]).length+" missões"+(t.d?" · "+t.d:"")));
  card("👀","-","Sem trilha","só acompanhar a turma");card("＋","+","Criar uma trilha","missões validadas no Lean");
  $("oc_title").value=NEWSESS.title;$("oc_teacher").value=NEWSESS.teacher||(()=>{try{return localStorage.getItem("qed_prof")||""}catch(e){return""}})();
  const sc=$("oc_scope");sc.querySelectorAll("[data-s]").forEach(b=>{b.classList.toggle("on",b.dataset.s===NEWSESS.scope);b.onclick=()=>{NEWSESS.scope=b.dataset.s;sc.querySelectorAll("[data-s]").forEach(x=>x.classList.toggle("on",x===b))}});
  $("oc_go").onclick=async()=>{
    NEWSESS.title=$("oc_title").value.trim();NEWSESS.teacher=$("oc_teacher").value.trim();try{localStorage.setItem("qed_prof",NEWSESS.teacher)}catch(e){}
    if(!NEWSESS.title){toast("Dê um nome à aula");$("oc_title").focus();return}
    let tr=null;if(NEWSESS.track&&NEWSESS.track!=="-"){const t=CUSTOM_TRACKS.find(x=>x._file===NEWSESS.track);if(t)tr=Object.fromEntries(Object.entries(t).filter(([k])=>!k.startsWith("_")))}
    const r=await api("/api/session/create",{scope:NEWSESS.scope,title:NEWSESS.title,teacher:NEWSESS.teacher,track:tr});
    if(r.error){toast(r.error);return}STUDIO_SESS=r.code;NEWSESS.title="";LIVE=null;await refreshSess();drawPage();setTimeout(openProjectorJoin,250)};
}

// ---------- PROFESSOR · Trilhas ----------
function drawTrilhas(){
  const M=$("sl_main");
  M.innerHTML=`<div class="hero slim"><div class="eyebrow">Professor</div><h1>Trilhas</h1><p>Sequências de missões de código, validadas no Lean. Os alunos recebem a trilha ao entrar na aula.</p></div>
  <div class="tr-layout"><div class="tr-list"><button class="pri" id="tr_new">＋ Nova trilha</button><div id="tr_cards"></div>
    <details class="imp"><summary>📥 Importar trilha</summary><textarea class="fld mono" id="tr_imp" rows="3" placeholder="Cole um código QEDTRACK:…"></textarea><button id="tr_imp_b">Importar</button></details></div>
  <div class="tr-edit">
   <div class="card"><div class="row"><input id="tr_emoji" class="emo" title="Ícone"><input id="tr_name" placeholder="Nome da trilha (ex.: Aula 02 — Indução)" style="flex:2;min-width:200px;width:auto"></div><input id="tr_desc" placeholder="Descrição curta (opcional)"></div>
   <div class="card"><h3>Missões</h3><div id="tr_ms"></div></div>
   <div class="card ms-form"><h3>Missão <span id="ms_mode"></span></h3>
    <div class="row"><input id="ms_title" placeholder="Título (ex.: Soma com n + 0)" style="flex:1;min-width:180px;width:auto"><input id="ms_goal" placeholder="Objetivo (ex.: Prove n + 0 = n com simp)" style="flex:2;min-width:200px;width:auto"></div>
    <label class="hint">Explicação para o aluno<textarea class="fld" id="ms_story" rows="2" placeholder="O que a tática faz, por que funciona…"></textarea></label>
    <div class="st-2"><label class="hint">Código inicial (o aluno começa daqui, com sorry)<textarea class="fld mono" id="ms_start" rows="5">theorem minha_prova (n : Nat) : n + 0 = n := by
  sorry
</textarea></label><label class="hint">Solução oficial (mesmo enunciado)<textarea class="fld mono" id="ms_sol" rows="5">theorem minha_prova (n : Nat) : n + 0 = n := by
  simp
</textarea></label></div>
    <label class="hint">Dicas (uma por linha)<textarea class="fld" id="ms_hints" rows="2"></textarea></label>
    <div class="row"><button id="b_val_sol">✔ Validar no Lean</button><button class="pri" id="b_add_ms">➕ Adicionar missão</button><button id="b_clr_ms">Limpar</button><span class="hint" id="st_val_msg"></span></div></div>
   <div class="tr-save"><button class="pri bb" id="b_save_tr">💾 Salvar trilha</button><button id="b_open_code">📋 Copiar código aberto</button><button id="tr_del" class="danger">🗑 Excluir</button></div>
   <textarea class="fld mono" id="tr_out" rows="2" hidden readonly></textarea></div></div>`;
  fillTrackForm();fillPick();drawMs();
  ["tr_name","tr_emoji","tr_desc"].forEach(k=>$(k).oninput=()=>{syncTr();fillPick()});
  $("tr_new").onclick=()=>{DRAFT=newDraft();fillTrackForm();clearMs();fillPick();$("tr_name").focus()};
  $("tr_imp_b").onclick=async()=>{const s=await importTrackText($("tr_imp").value);if(s){$("tr_imp").value="";DRAFT=clone(s.track);DRAFT._file=s.file;fillTrackForm();clearMs();fillPick()}};
  $("tr_del").onclick=async()=>{if(!DRAFT._file){toast("Esta trilha ainda não foi salva.");return}if(!confirm("Excluir a trilha “"+DRAFT.n+"”?"))return;const r=await api("/api/tracks/delete",{slug:DRAFT._file.replace(/\.json$/,"")});if(r.error){toast(r.error);return}DRAFT=newDraft();await reloadCustomTracks();fillTrackForm();clearMs();fillPick();toast("Trilha excluída")};
  $("b_val_sol").onclick=async()=>{$("st_val_msg").textContent="⏳ Validando no Lean…";const v=await validateMs(readMs());$("st_val_msg").textContent=v.msg};
  $("b_clr_ms").onclick=clearMs;
  $("b_add_ms").onclick=async()=>{
    const ms=readMs();$("st_val_msg").textContent="⏳ Validando no Lean…";const v=await validateMs(ms);$("st_val_msg").textContent=v.msg;
    if(!v.ok&&!confirm("A solução não foi validada:\n"+v.msg+"\n\nAdicionar mesmo assim?"))return;
    const hd=declHeader(ms.start),prev=EDIT_MI>=0?DRAFT.m[EDIT_MI]:null;
    const m={id:prev?prev.id:"cm_"+Date.now().toString(36)+Math.random().toString(36).slice(2,5),t:ms.t,xp:25,k:"code",s:ms.s,goal:ms.goal,start:ms.start,sol:ms.sol,req:hd?[hd]:[],hints:ms.hints.length?ms.hints:["Use o painel 🎯 Objetivo para inspecionar o estado."],custom:true,validated:v.ok};
    if(prev)DRAFT.m[EDIT_MI]=m;else DRAFT.m.push(m);EDIT_MI=-1;drawMs();toast("Missão "+(prev?"atualizada":"adicionada")+" — não esqueça de 💾 Salvar trilha")};
  $("b_save_tr").onclick=async()=>{syncTr();if(!DRAFT.n){toast("Dê um nome à trilha");$("tr_name").focus();return}if(!DRAFT.m.length){toast("Adicione ao menos uma missão");return}
    const r=await api("/api/tracks/save",{track:DRAFT});if(r.error){toast(r.error);return}DRAFT=clone(r.track);DRAFT._file=r.file;await reloadCustomTracks();fillPick();drawMs();toast("Trilha salva ✔ — já pode abrir uma sala com ela")};
  $("b_open_code").onclick=async()=>{syncTr();const r=await api("/api/track/encode",{track:DRAFT});if(r.error){toast(r.error);return}showOut("tr_out",r.token)};
}
function fillPick(){
  const L=$("tr_cards");if(!L)return;L.textContent="";
  const mk=(t,file,on)=>{const b=el("button","trc"+(on?" on":""));b.innerHTML='<span class="te">'+esc(t.e||"🎓")+'</span><span><b>'+esc(t.n||"Nova trilha (rascunho)")+'</b><small>'+(t.m||[]).length+' missão(ões)'+(file?"":" · não salva")+'</small></span>';b.onclick=()=>{if(file){const x=CUSTOM_TRACKS.find(y=>y._file===file);if(x){DRAFT=clone(x);DRAFT.m=DRAFT.m||[]}}fillTrackForm();clearMs();fillPick()};L.append(b)};
  if(!DRAFT._file)mk(DRAFT,"",true);
  CUSTOM_TRACKS.forEach(t=>mk(t._file===DRAFT._file?DRAFT:t,t._file,t._file===DRAFT._file));
}
function fillTrackForm(){$("tr_name").value=DRAFT.n||"";$("tr_emoji").value=DRAFT.e||"🎓";$("tr_desc").value=DRAFT.d||""}
function syncTr(){DRAFT.n=$("tr_name").value.trim();DRAFT.e=$("tr_emoji").value.trim()||"🎓";DRAFT.d=$("tr_desc").value.trim()}
function drawMs(){
  const L=$("tr_ms");if(!L)return;L.textContent="";
  if(!DRAFT.m.length)L.append(el("div","hint","Nenhuma missão ainda — preencha a missão abaixo, valide e clique em ➕."));
  DRAFT.m.forEach((m,i)=>{const r=el("div","st-mi"+(EDIT_MI===i?" on":""));r.append(el("span","mnum",String(i+1)),el("b","",m.t),el("span",m.validated?"badge-ok":"badge-wa",m.validated?"✔ validada":"⚠ não validada"));
    const e=el("button","","✎");e.title="Editar";e.onclick=()=>loadMs(i);
    const up=el("button","","▲");up.title="Subir";up.disabled=!i;up.onclick=()=>{[DRAFT.m[i-1],DRAFT.m[i]]=[DRAFT.m[i],DRAFT.m[i-1]];EDIT_MI=-1;drawMs()};
    const x=el("button","","✕");x.title="Remover";x.onclick=()=>{DRAFT.m.splice(i,1);if(EDIT_MI===i)clearMs();else if(EDIT_MI>i)EDIT_MI--;drawMs()};
    r.append(e,up,x);L.append(r)});
  $("b_add_ms").textContent=EDIT_MI>=0?"💾 Atualizar missão "+(EDIT_MI+1):"➕ Adicionar missão";
  $("ms_mode").textContent=EDIT_MI>=0?"· editando a "+(EDIT_MI+1)+"ª":"· nova";
}
function loadMs(i){const m=DRAFT.m[i];EDIT_MI=i;$("ms_title").value=m.t||"";$("ms_goal").value=m.goal||"";$("ms_story").value=m.s||"";$("ms_start").value=m.start||"";$("ms_sol").value=m.sol||"";$("ms_hints").value=(m.hints||[]).join("\n");$("st_val_msg").textContent="";drawMs();$("ms_title").scrollIntoView({block:"center",behavior:"smooth"})}
function clearMs(){EDIT_MI=-1;["ms_title","ms_goal","ms_story","ms_hints"].forEach(k=>$(k)&&($(k).value=""));if($("st_val_msg"))$("st_val_msg").textContent="";drawMs()}
const readMs=()=>({t:$("ms_title").value.trim()||"Missão prática",goal:$("ms_goal").value.trim()||"Conclua a demonstração sem sorry.",s:$("ms_story").value.trim()||"Resolva a missão no editor e verifique com o Lean.",start:$("ms_start").value,sol:$("ms_sol").value,hints:$("ms_hints").value.split("\n").map(x=>x.trim()).filter(Boolean)});
async function validateMs(ms){
  if(!ms.sol.trim())return{ok:false,msg:"Escreva a solução oficial."};
  if(/\b(sorry|admit|axiom)\b/.test(ms.sol.replace(/--[^\n]*/g,"")))return{ok:false,msg:"A solução não pode conter sorry, admit ou axiom."};
  const hd=declHeader(ms.start);if(!hd)return{ok:false,msg:"O código inicial precisa de um theorem/lemma/example com :=."};
  if(!ms.sol.replace(/\s+/g," ").includes(hd))return{ok:false,msg:"A solução precisa manter o enunciado do código inicial: "+hd};
  if(!HASLEAN)return{ok:false,msg:"Lean não instalado: não dá para validar agora (🩺 Check-up)."};
  const r=await api("/api/check",{code:ms.sol});
  if(r.error)return{ok:false,msg:r.error};
  if(!r.ok)return{ok:false,msg:"Erro do Lean: "+(((r.messages||[]).find(x=>x.sev==="error")||{text:"erro"}).text.split("\n")[0])};
  return{ok:true,msg:"✔ A solução compila no Lean sem erros"+(r.mathlib?" (com Mathlib)":"")+"."};
}

// ---------- PROFESSOR · Histórico ----------
function studentsTable(studs){
  if(!studs.length)return "<div class='hint'>Nenhum aluno.</div>";
  return "<table class='stbl'><tr><th>Aluno</th><th>Missões</th><th>XP</th><th>Erros</th><th>Dicas</th><th>Último erro</th><th>Visto às</th></tr>"
   +studs.map(u=>"<tr><td><b>"+esc(u.name)+"</b></td><td>"+(+u.done_count||0)+"</td><td>"+(+u.xp||0)+"</td><td>"+(+u.fails||0)+"</td><td>"+(+u.hints_used||0)+(u.sol_used?" (viu sol.)":"")+"</td><td title='"+esc(u.last_error||"")+"'>"+esc((u.last_error||"").slice(0,40))+"</td><td>"+esc(u.updated_at||"")+"</td></tr>").join("")+"</table>";
}
function exportCSV(sess){
  const cols=[["name","Aluno"],["student_id","ID"],["mission","Missão atual"],["done_count","Missões concluídas"],["xp","XP"],["stars_total","Estrelas"],["fails","Erros"],["hints_used","Dicas"],["sol_used","Viu solução"],["checks_ok","Verificações ok"],["checks_err","Verificações com erro"],["last_error","Último erro"],["updated_at","Visto às"]];
  const q=v=>{let s=String(v==null?"":v);if(/^[=+\-@\t\r]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"'};
  const studs=Object.values(sess.students||{});
  if(!studs.length){toast("Esta aula ainda não tem alunos");return}
  const lines=[cols.map(c=>q(c[1])).join(";"),...studs.map(u=>cols.map(c=>q(c[0]==="sol_used"?(u.sol_used?"sim":"não"):u[c[0]])).join(";"))];
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["﻿"+lines.join("\r\n")],{type:"text/csv;charset=utf-8"}));
  a.download="turma_"+String(sess.code||"aula").replace(/[^A-Za-z0-9_-]/g,"_")+"_"+new Date().toISOString().slice(0,10)+".csv";a.click();toast("CSV exportado ("+studs.length+" aluno(s))");
}
function drawHistorico(){
  const M=$("sl_main");
  M.innerHTML=`<div class="hero slim"><div class="eyebrow">Professor</div><h1>Histórico</h1><p>Aulas encerradas e retratos salvos, com o desempenho de cada aluno.</p></div><div id="sess_saved_list" class="hist"></div>
  <div class="card"><h3>📦 Registrar aluno que enviou pacote (sem rede)</h3><p class="hint">O aluno gera o pacote em <b>Sala → Aluno → Sem rede</b> e te manda por e-mail ou chat.</p>
   <div class="row"><select id="hr_sess" style="flex:1"></select></div><textarea class="fld mono" id="sess_in" rows="2" placeholder="Cole o pacote QEDSESS:…"></textarea><div class="row"><button class="pri" id="b_reg_pkt">📥 Registrar</button></div></div>`;
  const sel=$("hr_sess");(SDATA.active||[]).forEach(a=>sel.append(new Option(a.title+" · "+a.code,a.code)));if(!sel.options.length)sel.append(new Option("Abra uma sala primeiro",""));
  $("b_reg_pkt").onclick=async()=>{const c=sel.value;if(!c){toast("Abra a sala que gerou o código");return}const r=await api("/api/session/packet/decode",{code:c,packet:$("sess_in").value,register_student:true});if(r.error){toast(r.error);return}$("sess_in").value="";toast("Desempenho de "+((r.data&&r.data.name)||"aluno")+" registrado ✔")};
  drawSaved();
}
function drawSaved(){
  const L=$("sess_saved_list");if(!L)return;const saved=SDATA.saved||[];L.textContent="";
  if(!saved.length){L.innerHTML='<div class="empty small"><div class="em-i">🗂</div><p>Nenhuma aula salva ainda. Ao encerrar uma aula, ela aparece aqui.</p></div>';return}
  saved.forEach(sv=>{const n=Object.keys(sv.students||{}).length,d=el("details","hcard");const s=el("summary","");s.innerHTML='<span class="hc-i">'+(sv.closed?"🏁":"📸")+'</span><span><b>'+esc(sv.title||sv.code)+'</b><small>'+esc(sv.saved_at||"")+' · '+n+' aluno'+(n===1?"":"s")+' · '+esc(sv.code)+'</small></span>';
    const b=el("div");b.innerHTML=studentsTable(Object.values(sv.students||{}));const x=el("button","","📊 Exportar CSV");x.onclick=()=>exportCSV(sv);b.append(x);d.append(s,b);L.append(d)});
}

// ---------- ALUNO ----------
function drawStudent(){
  if(SESS_STATE.joined){drawStudentLive();return}
  const M=$("sl_main");
  M.innerHTML=`<div class="hero"><div class="eyebrow">Aluno</div><h1>Entrar numa aula</h1><p>Digite o código que o professor mostrou no telão. Você precisa estar na mesma rede (Wi-Fi) da sala.</p></div>
  <section class="join-card"><label>Seu nome<input id="stu_name" placeholder="Como o professor vai te ver" autocomplete="name"></label>
   <label>Código da aula<input id="stu_code" class="codein" placeholder="XXXX-XXXX-XXXX" maxlength="20" autocomplete="off" spellcheck="false"></label>
   <button class="pri huge" id="stu_join">🔗 Entrar na aula</button><div id="stu_st" class="join-st"></div></section>
  <p class="privacy">🔒 Durante a aula, o professor vê seu nome, em que parte do QED Studio você está, seu progresso nas missões, os erros do Lean e há quanto tempo você não mexe no app. O conteúdo dos seus arquivos não é enviado, e tudo vai cifrado com o código da aula.</p>`;
  $("stu_name").value=SESS_STATE.name||"";$("stu_code").value=SESS_STATE.code||"";
  const fmt=v=>{const b=v.toUpperCase().replace(/[^A-Z0-9]/g,"").slice(0,12);return b.match(/.{1,4}/g)?b.match(/.{1,4}/g).join("-"):""};
  $("stu_code").oninput=e=>{const v=e.target.value;if(/^[A-Za-z0-9\s-]*$/.test(v))e.target.value=fmt(v)};
  $("stu_join").onclick=joinClass;$("stu_code").onkeydown=e=>{if(e.key==="Enter")joinClass()};
  (SESS_STATE.name?$("stu_code"):$("stu_name")).focus();
}
async function joinClass(){
  const name=$("stu_name").value.trim(),code=$("stu_code").value.replace(/\s+/g,"").toUpperCase();
  if(!name){toast("Escreva seu nome");$("stu_name").focus();return}
  if(code.replace(/-/g,"").length<8){toast("Digite o código que o professor mostrou");$("stu_code").focus();return}
  Object.assign(SESS_STATE,{name,code,host:"",joined:"",title:"",rev:"",last_msg:"",teacher:""});
  $("stu_st").innerHTML='<i class="spin"></i> Procurando a aula…';$("stu_join").disabled=true;
  SESS_STATE.joined="1";CL.silent=true;CL.msgs=[];const r=await classBeat();$("stu_join").disabled=false;
  if(!r||r.error||r.legacy){SESS_STATE.joined="";saveStudentState();$("stu_st").textContent="⚠ "+((r&&r.error)||(r&&r.legacy?"O professor usa uma versão antiga do QED Studio: peça para atualizar.":"sem resposta"));drawPill();return}
  SESS_STATE.rev="";const t=await fetchClassTrack(false);SESS_STATE.rev=String(r.rev||"");
  saveStudentState();startClassTimer();drawPill();toast("🎉 Você entrou na aula “"+(r.title||"")+"”"+(t&&t.track?" · trilha recebida":""));drawPage();
}
function drawStudentLive(){
  const M=$("sl_main");if(!M)return;
  if(!$("sl_conn"))M.innerHTML=`<div class="hero"><div class="eyebrow">Você está na aula</div><h1 id="sa_t"></h1><div class="chips" id="sa_chips"></div></div>
   <div class="sa-grid"><div class="card sa-main"><h3>📚 Trilha da aula</h3><div id="sa_track"></div><div class="row"><button class="pri bb" id="sa_go">▶ Continuar a trilha</button></div></div>
   <div class="card sa-side"><h3>✋ Precisa de ajuda?</h3><textarea class="fld" id="sa_help_t" rows="2" maxlength="140" placeholder="Opcional: diga em que parte travou"></textarea><button class="bb" id="sa_help"></button>
    <h3 style="margin-top:16px">📣 Recados do professor</h3><div id="sa_msgs"></div></div></div>
   <div class="row" style="margin-top:14px"><span id="sl_conn" class="hint"></span><span style="flex:1"></span><button id="sa_send">↻ Atualizar agora</button><button id="sa_leave" class="danger">🚪 Sair da aula</button></div>
   <p class="privacy">🔒 O professor vê seu nome, onde você está no QED Studio, seu progresso, os erros do Lean e há quanto tempo você não mexe no app, enquanto você estiver na aula.</p>`;
  $("sa_t").textContent=SESS_STATE.title||"Aula";
  $("sa_chips").innerHTML=(SESS_STATE.teacher?'<span class="chip">🧑‍🏫 '+esc(SESS_STATE.teacher)+'</span>':"")+'<span class="chip mono">'+esc(SESS_STATE.code)+'</span>';
  const tr=sessTrack(),T=$("sa_track");T.textContent="";
  if(!tr)T.append(el("div","hint","O professor ainda não enviou uma trilha. Enquanto isso, use o editor normalmente."));
  else{const ms=tr.m||[],done=ms.filter(m=>PROG[m.id]>0).length;T.innerHTML='<div class="sa-tr"><span class="te">'+esc(tr.e||"🎓")+'</span><div><b>'+esc(tr.n)+'</b><div class="bar"><i style="width:'+(ms.length?Math.round(100*done/ms.length):0)+'%"></i></div><small>'+done+' de '+ms.length+' missões</small></div></div>'
    +'<ol class="sa-ms">'+ms.map((m,i)=>{const ok=PROG[m.id]>0,now=!ok&&(i===0||PROG[ms[i-1].id]>0);return'<li class="'+(ok?"ok":now?"now":"")+'"><span>'+(ok?"✓":i+1)+'</span>'+esc(m.t)+(now?' <em>← próxima</em>':"")+'</li>'}).join("")+'</ol>'}
  $("sa_go").disabled=!tr;$("sa_go").onclick=()=>{const t=sessTrack();if(!t)return;const nx=(t.m||[]).find(m=>!(PROG[m.id]>0))||t.m[0];const m=ALL.find(x=>x.id===nx.id);if(m)openMission(m);else gameOpen()};
  $("sa_help").textContent=CL.help?"Cancelar pedido de ajuda":"✋ Pedir ajuda ao professor";$("sa_help").className="bb "+(CL.help?"":"pri");
  $("sa_help").onclick=()=>toggleHelp($("sa_help_t").value.trim());
  const ms=$("sa_msgs");ms.innerHTML=CL.msgs.length?CL.msgs.slice().reverse().map(m=>'<div class="msgi"><small>'+esc(m.at||"")+'</small>'+esc(m.text)+'</div>').join(""):'<div class="hint">Nenhum recado ainda.</div>';
  $("sl_conn").innerHTML=CL.connected===false?'<span class="dot off"></span> Sem conexão com o professor: '+esc(CL.lastErr)+' (tentando de novo…)':'<span class="dot on"></span> Conectado'+(CL.lastOk?" · último contato às "+new Date(CL.lastOk).toLocaleTimeString().slice(0,5):"");
  $("sa_send").onclick=()=>classBeat().then(r=>toast(r&&!r.error?"✔ Professor atualizado":"⚠ "+((r&&r.error)||"sem resposta")));
  $("sa_leave").onclick=()=>{if(!confirm("Sair da aula “"+(SESS_STATE.title||"")+"”?"))return;SESS_STATE.joined="";CL.help=false;saveStudentState();startClassTimer();drawPill();drawPage();toast("Você saiu da aula")};
}
function drawSemRede(){
  const M=$("sl_main");
  M.innerHTML=`<div class="hero slim"><div class="eyebrow">Aluno</div><h1>Sem rede?</h1><p>Troque arquivos cifrados com o professor por e-mail, chat ou pendrive. Só quem tem o código da aula consegue abrir.</p></div>
  <div class="card"><h3>1 · Receber a trilha</h3><input id="sr_code" class="codein" placeholder="CÓDIGO DA AULA"><textarea class="fld mono" id="stu_in" rows="3" placeholder="Cole aqui o pacote QEDSESS:… (ou um QEDTRACK:… aberto)"></textarea><div class="row"><button class="pri" id="stu_imp">📥 Importar trilha</button></div></div>
  <div class="card"><h3>2 · Mandar o meu progresso</h3><input id="sr_name" placeholder="Seu nome"><div class="row"><button class="pri" id="stu_pkt">📦 Gerar pacote de progresso</button></div><textarea class="fld mono" id="stu_out" rows="2" hidden readonly></textarea></div>`;
  $("sr_code").value=SESS_STATE.code||"";$("sr_name").value=SESS_STATE.name||"";
  const rd=()=>{SESS_STATE.code=$("sr_code").value.replace(/\s+/g,"").toUpperCase();SESS_STATE.name=$("sr_name").value.trim()||SESS_STATE.name;saveStudentState()};
  $("stu_imp").onclick=()=>{rd();importTrackText($("stu_in").value,SESS_STATE.code)};
  $("stu_pkt").onclick=async()=>{rd();if(!SESS_STATE.code){toast("Informe o código da aula");return}const r=await api("/api/session/packet/encode",{code:SESS_STATE.code,payload:studentPayload(CUR?CUR.id:"")});if(r.error){toast(r.error);return}showOut("stu_out",r.packet)};
}

function setMode(m){if(m==="aventura")gameOpen();else if(m==="estudio")openStudio();else{closeSideOverlays();if(cur<0)$("wel").hidden=false}}
function syncMode(){const st=$("studio_view"),m=st&&!st.hidden?"estudio":!$("game").hidden?"aventura":"editor";document.querySelectorAll(".modes [data-mode]").forEach(b=>{b.classList.toggle("on",b.dataset.mode===m);b.setAttribute("aria-pressed",b.dataset.mode===m)})}
new MutationObserver(syncMode).observe($("mid"),{attributes:true,subtree:true,childList:true,attributeFilter:["hidden"]});
document.querySelectorAll(".modes [data-mode]").forEach(b=>b.onclick=()=>setMode(b.dataset.mode));
$("w_game").onclick=gameOpen;
$("mission").innerHTML='<div class="hint" style="padding:12px">Nenhuma missão ativa. Abra a <b>🎮 Aventura Lean</b> e escolha uma missão de código: ela aparece aqui, com o editor ao lado.</div>';

let INTERACTED=false;["pointerdown","keydown"].forEach(ev=>addEventListener(ev,()=>{INTERACTED=true},{once:true,capture:true}));
// Inicialização: sem downloads automáticos; Check-up se faltar algo essencial ou se o usuário pediu para ver
(async()=>{
  const cfg=await loadPrefs();
  if(cfg.student_session)Object.assign(SESS_STATE,cfg.student_session);
  if(!SESS_STATE.student_id){SESS_STATE.student_id="stu_"+Math.random().toString(36).slice(2,10);saveStudentState()}
  if(SESS_STATE.joined){drawPill();startClassTimer();setTimeout(classBeat,1500)}
  await reloadCustomTracks();
  const s=await refresh();
  await loadTree();
  const first=TREE.find(x=>!x.protected&&x.path.endsWith(".lean")&&!isHid(x.path));
  if(first)await openFile(first.path);
  addMsg("a","Olá! Bem-vindo ao QED Studio. O Mathlib entra automaticamente e a IA consulta os manuais oficiais do Lean 4, a sua instalação local e o Loogle antes de responder. Clique em um erro para explicar ou peça o próximo passo.");
  if((cfg.show_preflight!==false||!s.essential_ready)&&!document.querySelector("dialog[open]")&&!INTERACTED)openPreflight(s);
})();
</script></body></html>'''.replace("__OWL_TOP__", owl_svg("t")).replace("__OWL_ABOUT__", owl_svg("a")).replace("__APP_VERSION__", APP_VERSION).replace("__OWL_WEL__", owl_svg("w")).replace("__OWL_PF__", owl_svg("p")).replace("__OWL_TPL__", OWL_SVG_TEMPLATE).replace("__FAVICON__", owl_favicon_uri())

if __name__ == "__main__":
    main()