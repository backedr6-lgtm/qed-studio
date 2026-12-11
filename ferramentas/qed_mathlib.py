#!/usr/bin/env python3
"""QED Studio — instalar a Mathlib mostrando tudo (e gerar um relatório para o suporte).

Faz a MESMA instalação do botão "Preparar Mathlib" do app (mesmo código, mesma pasta), mas numa janela
de console que mostra cada linha, sem tempo-limite, e no fim testa uma prova com Mathlib.
Grava qed-mathlib-<sistema>.md com o registro completo.

Uso: python qed_mathlib.py [--app CAMINHO\\lean_app.py]      (Windows: Mathlib.bat)
Antes: feche o QED Studio. Leva de 10 a 40 min na primeira vez (baixa alguns GB).
"""
import argparse, datetime, importlib.util, os, platform, shutil, subprocess, sys, tempfile, time, traceback

IS_WIN = os.name == "nt"
SO = "windows" if IS_WIN else "linux"


def achar_app(arg):
    here = os.path.dirname(os.path.abspath(__file__))
    for c in (arg, os.path.join(here, "lean_app.py"), os.path.join(here, "..", "lean_app.py"),
              os.path.join(os.environ.get("ProgramFiles", ""), "QED Studio", "app", "lean_app.py"), "/usr/lib/qed-studio/lean_app.py"):
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def processos_lean():
    try:
        if IS_WIN:
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=20, creationflags=0x08000000).stdout
            return sum(1 for l in out.splitlines() if l.lower().startswith(('"lean.exe"', '"lake.exe"')))
        out = subprocess.run(["ps", "-eo", "comm"], capture_output=True, text=True, timeout=20).stdout
        return sum(1 for l in out.split() if l in ("lean", "lake"))
    except Exception:
        return -1


def livre_gb(p):
    try:
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return -1


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Instalar a Mathlib mostrando tudo")
    ap.add_argument("--app")
    ap.add_argument("--saida", default="")
    ap.add_argument("--sim", action="store_true", help="não perguntar antes de começar")
    a = ap.parse_args()
    app_path = achar_app(a.app)
    if not app_path:
        print("lean_app.py não encontrado. Use --app CAMINHO.")
        sys.exit(2)
    elan_bin = os.path.join(os.path.expanduser("~"), ".elan", "bin")
    if os.path.isdir(elan_bin):
        os.environ["PATH"] = elan_bin + os.pathsep + os.environ.get("PATH", "")
    spec = importlib.util.spec_from_file_location("lean_app", app_path)
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    cfg = app.load_cfg()
    app.ARGS = app.default_args(project=cfg.get("workspace") or os.path.join(os.path.expanduser("~"), "lean-projetos"))
    t0 = time.time()
    info = []
    base = app.mathlib_base()
    proj = os.path.join(base, "mathlib_pronto")
    home = os.path.expanduser("~")
    info += ["- **QED Studio:** %s (%s)" % (app.APP_VERSION, app_path), "- **Sistema:** %s" % platform.platform(),
             "- **Pasta de trabalho:** %s" % app.ARGS.project, "- **Pasta da Mathlib:** %s" % proj,
             "- **Nome de usuário com espaço/acento:** %s" % ("SIM (%s)" % home if not app._path_is_safe(home) else "não"),
             "- **Espaço livre:** %.1f GB" % livre_gb(base if os.path.isdir(base) else home),
             "- **RAM:** %.1f GB" % app.detect_ram_gb(),
             "- **git:** %s" % (shutil.which("git") or "NÃO ENCONTRADO"), "- **lake:** %s" % (shutil.which("lake") or "NÃO ENCONTRADO"),
             "- **Defender (🛡 Acelerar já usado):** %s" % ("sim" if cfg.get("defender_done") else "não"),
             "- **Processos lean/lake abertos antes:** %s" % processos_lean()]
    print("\n".join(l.replace("**", "") for l in info))
    print()
    if processos_lean() > 0:
        print("⚠ Há processos do Lean abertos (QED Studio ou VS Code?). No Windows eles prendem arquivos da Mathlib.")
        print("  Feche o QED Studio e o VS Code antes de continuar.\n")
    if not a.sim:
        try:
            input("Pressione Enter para instalar a Mathlib em %s (ou feche esta janela para cancelar)… " % proj)
        except EOFError:
            pass
    if not app.job_mathlib("mathlib_pronto"):
        print("Já existe uma tarefa em andamento.")
        sys.exit(1)
    lf, pos = "", 0
    while app.JOB["running"] or not lf:
        lf = app.JOB.get("logfile") or ""
        if lf and os.path.isfile(lf):
            with open(lf, encoding="utf-8", errors="replace") as f:
                f.seek(pos)
                novo = f.read()
                pos = f.tell()
            for l in novo.splitlines():
                print("  " + l[:200], flush=True)
        time.sleep(1)
        if not app.JOB["running"] and lf:
            break
    time.sleep(1)
    with open(lf, encoding="utf-8", errors="replace") as f:
        f.seek(pos)
        for l in f.read().splitlines():
            print("  " + l[:200])
    ok = bool(app.JOB.get("ok"))
    dur_inst = time.time() - t0
    teste = "não executado"
    if ok:
        print("\n▶ Testando uma prova com Mathlib…")
        tmpd = tempfile.mkdtemp(prefix="qed-ml-")
        tf = os.path.join(tmpd, "Teste.lean")
        with open(tf, "w", encoding="utf-8") as f:
            f.write("import AutoMathlib\n\nexample (a b : ℕ) : (a + b) ^ 2 = a ^ 2 + 2 * a * b + b ^ 2 := by ring\n"
                    "example (x : ℝ) (h : 0 < x) : 0 < x ^ 2 + x := by positivity\n")
        t = time.time()
        try:
            r = subprocess.run(["lake", "env", "lean", tf], cwd=proj, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                               **({"creationflags": 0x08000000} if IS_WIN else {}))
            teste = ("✔ prova com Mathlib verificada em %.1f s" % (time.time() - t)) if r.returncode == 0 else ("✖ erro (%.1f s):\n%s" % (time.time() - t, (r.stdout + r.stderr)[-1500:]))
        except Exception as e:
            teste = "✖ não executou: %s" % e
        print("  " + teste.splitlines()[0])
        ok = ok and teste.startswith("✔")
    linhas = open(lf, encoding="utf-8", errors="replace").read().splitlines() if lf else []
    rel = ["# Instalação da Mathlib — QED Studio %s (%s)" % (app.APP_VERSION, SO), "",
           "Gerado em %s · duração %.0f min" % (datetime.datetime.now().strftime("%d/%m/%Y %H:%M"), (time.time() - t0) / 60), "",
           "**Resultado: %s**" % ("✔ MATHLIB PRONTA" if ok else "✖ FALHOU"), "", "## Ambiente", ""] + info + [
           "- **Arquivos compilados da Mathlib na pasta:** %s" % app.mathlib_oleans(proj),
           "- **Tempo da instalação:** %.0f min" % (dur_inst / 60), "", "## Teste com Mathlib", "", "```", teste, "```", "",
           "## Registro completo (%d linhas%s)" % (len(linhas), ", mostrando o início e as últimas 400" if len(linhas) > 420 else ""), "", "```"]
    rel += (linhas[:15] + ["…"] + linhas[-400:]) if len(linhas) > 420 else linhas
    rel += ["```"]
    out = os.path.join(os.path.abspath(a.saida or os.getcwd()), "qed-mathlib-%s.md" % SO)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(rel) + "\n")
    print("\n" + "=" * 64)
    print("✔ MATHLIB PRONTA: abra o QED Studio." if ok else "✖ A instalação não terminou. Envie ao desenvolvedor o relatório:")
    print("Relatório: " + out)
    print("=" * 64)
    try:
        app.final_cleanup()
    except Exception:
        pass
    os._exit(0 if ok else 1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        os._exit(1)
