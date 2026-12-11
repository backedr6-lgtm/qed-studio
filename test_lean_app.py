#!/usr/bin/env python3
"""Testes automatizados do QED Studio (somente biblioteca padrão; não precisam do Lean nem de internet).

Uso:  python3 test_lean_app.py            (procura lean_app.py ao lado, ou /usr/lib/qed-studio/lean_app.py)
      QED_APP=/caminho/lean_app.py python3 test_lean_app.py -v
"""
import base64, ctypes, time, ctypes.util, importlib.util, io, json, os, shutil, sys, tarfile, tempfile, threading, types, unittest, urllib.error, urllib.request, zlib

# Com o Lean instalado pelo elan, o elan procura as ferramentas em ~/.elan: aponta para a pasta real ANTES de trocar o HOME.
_REAL_ELAN = os.path.join(os.path.expanduser("~"), ".elan")
if not os.environ.get("ELAN_HOME") and os.path.isdir(_REAL_ELAN):
    os.environ["ELAN_HOME"] = _REAL_ELAN
# Isola HOME/config ANTES de importar o app, para não tocar na configuração real do usuário.
_HOME = tempfile.mkdtemp(prefix="qedtest-home-")
os.environ["HOME"] = _HOME
os.environ["XDG_CONFIG_HOME"] = os.path.join(_HOME, ".config")


def _load_app():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.environ.get("QED_APP"), os.path.join(here, "lean_app.py"), "/usr/lib/qed-studio/lean_app.py"):
        if p and os.path.isfile(p):
            spec = importlib.util.spec_from_file_location("lean_app", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise SystemExit("lean_app.py não encontrado (defina QED_APP=/caminho/lean_app.py)")


app = _load_app()


class Workspace(unittest.TestCase):
    """Base: cria uma pasta de trabalho temporária com uma 'mathlib_pronto' falsa."""

    def setUp(self):
        self.ws = tempfile.mkdtemp(prefix="qedtest-ws-")
        app.ARGS = app.default_args(project=self.ws)
        app._MLDIR_CACHE.clear()
        ml = os.path.join(self.ws, "mathlib_pronto")
        os.makedirs(ml)
        with open(os.path.join(ml, "lakefile.toml"), "w", encoding="utf-8") as f:
            f.write('[[require]]\nname = "mathlib"\n')
        os.makedirs(os.path.join(self.ws, "aulas", "sub"))
        with open(os.path.join(self.ws, "aulas", "a.lean"), "w", encoding="utf-8") as f:
            f.write("theorem t : 1 = 1 := rfl\n")
        with app.SESSIONS_LOCK:
            app.ACTIVE_SESSIONS.clear()

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)


class TestCrypto(unittest.TestCase):
    def test_roundtrip(self):
        pkt = app.encrypt_session_packet("QED-AULA-X-ABC123", {"name": "Ana", "xp": 40})
        self.assertTrue(pkt.startswith("QEDSESS:"))
        self.assertEqual(app.decrypt_session_packet("qed-aula-x-abc123 ", pkt)["name"], "Ana")

    def test_wrong_code(self):
        pkt = app.encrypt_session_packet("QED-AULA-X-ABC123", {"a": 1})
        with self.assertRaises(ValueError):
            app.decrypt_session_packet("QED-AULA-X-ABC124", pkt)

    def test_tampered(self):
        pkt = app.encrypt_session_packet("CODE", {"a": 1})
        env = json.loads(base64.urlsafe_b64decode(pkt[8:]))
        c = bytearray(base64.urlsafe_b64decode(env["c"]))
        c[0] ^= 1
        env["c"] = base64.urlsafe_b64encode(bytes(c)).decode()
        bad = "QEDSESS:" + base64.urlsafe_b64encode(json.dumps(env).encode()).decode()
        with self.assertRaises(ValueError):
            app.decrypt_session_packet("CODE", bad)

    def test_nonce_unique(self):
        self.assertNotEqual(app.encrypt_session_packet("C", {"a": 1}), app.encrypt_session_packet("C", {"a": 1}))

    def test_session_code_format(self):
        c = app.make_session_code("curso", "Cálculo 1!")
        self.assertRegex(c, r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")  # sem 0/O/1/I
        self.assertEqual(app.norm_code(" " + c.replace("-", "").lower()), c)
        self.assertEqual(app.norm_code("QED-AULA-X-ABC234"), "QED-AULA-X-ABC234")  # códigos antigos continuam valendo
        self.assertEqual(app.norm_code("k7q2zx9m"), "K7Q2-ZX9M")

    def test_code_carries_teacher_path(self):
        for ip, port in (("192.168.15.42", 8877), ("10.20.3.250", 8884), ("172.20.0.9", 8892)):
            c = app.make_session_code(ip=ip, port=port)
            a = [int(x) for x in ip.split(".")]
            self.assertEqual(app.code_address(c), ((a[2] << 8) | a[3], port))
            self.assertEqual(app.code_address(c.lower().replace("-", " ")), app.code_address(c))
            self.assertEqual(app.code_address(c.lower()), app.code_address(c))
        self.assertIsNone(app.code_address("K7Q2-ZX9M"))
        # códigos diferentes do mesmo professor não se parecem (o endereço vai embaralhado com o segredo)
        cs = [app.make_session_code(ip="192.168.0.10", port=8877) for _ in range(5)]
        self.assertEqual(len({c[-4:] for c in cs}), 5)


class TestOpenTrack(unittest.TestCase):
    TR = {"n": "Trilha", "m": [{"id": "x", "t": "M"}]}

    def test_roundtrip(self):
        self.assertEqual(app.decode_open_track(app.encode_open_track(self.TR))["n"], "Trilha")

    def test_legacy_std_base64(self):  # formato antigo (CompressionStream deflate + base64 padrão)
        tok = "QEDTRACK:" + base64.b64encode(zlib.compress(json.dumps(self.TR).encode())).decode()
        self.assertEqual(app.decode_open_track(tok)["m"][0]["id"], "x")

    def test_invalid(self):
        for bad in ("QEDTRACK:!!!", "QEDTRACK:" + base64.urlsafe_b64encode(zlib.compress(b'{"n":"x"}')).decode()):
            with self.assertRaises(Exception):
                app.decode_open_track(bad)


class TestParsers(unittest.TestCase):
    def test_parse_curl(self):
        r = app.parse_curl("curl https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent -H 'x-goog-api-key: AIzaABC123'")
        self.assertEqual((r["ai"], r["key"], r["model"]), ("gemini", "AIzaABC123", "gemini-2.5-flash"))
        r = app.parse_curl('curl https://api.openai.com/v1/chat/completions -H "Authorization: Bearer sk-xyz"')
        self.assertEqual((r["ai"], r["key"]), ("openai", "sk-xyz"))
        self.assertEqual(app.parse_curl("curl https://api.anthropic.com/v1/messages -H 'x-api-key: $ANTHROPIC_API_KEY'")["key"], "")
        self.assertIsNone(app.parse_curl("sem url aqui"))

    def test_norm_host(self):
        self.assertEqual(app.norm_host("192.168.0.10"), "http://192.168.0.10:8877")
        self.assertEqual(app.norm_host("http://prof.local:9000/"), "http://prof.local:9000")
        self.assertEqual(app.norm_host(""), "")
        for bad in ("http://a/b", "ftp://x", "http://u:p@h:1", "http://h:99999"):
            self.assertIsNone(app.norm_host(bad), bad)

    def test_norm_code(self):
        self.assertEqual(app.norm_code(" qed-aula -x "), "QED-AULA-X")

    def test_sem_mathlib(self):
        self.assertTrue(app.file_disables_mathlib("-- sem-mathlib\ntheorem t : True := trivial"))
        self.assertFalse(app.file_disables_mathlib("theorem t : True := trivial -- ok"))

    def test_extract_ai_text(self):
        self.assertEqual(app.extract_ai_text("openai", {"choices": [{"message": {"content": "oi"}}]}), "oi")
        self.assertEqual(app.extract_ai_text("anthropic", {"content": [{"type": "text", "text": "a"}, {"text": "b"}]}), "ab")
        self.assertEqual(app.extract_ai_text("openai", {"choices": [{"message": {"content": [{"text": "x"}]}}]}), "x")
        self.assertEqual(app.extract_ai_text("openai", {"message": {"content": "nativo"}}), "nativo")
        for bad in ({"choices": []}, {"choices": [{"message": {"content": None}}]}, {"error": {"message": "cota"}}, [], {"content": None}):
            with self.assertRaises(ValueError):
                app.extract_ai_text("openai" if not isinstance(bad, dict) or "content" not in bad else "anthropic", bad)


class TestProtection(Workspace):
    def test_critical_files(self):
        for rel in ("lakefile.toml", "x/lean-toolchain", "AutoMathlib.lean", "mathlib_pronto", "mathlib_pronto/Main.lean",
                    ".lake/x", ".git/config", "aulas/.git/HEAD"):
            self.assertTrue(app.is_protected_rel(rel), rel)
        for rel in ("aulas/a.lean", "novo.lean", "aulas/sub", ""):
            self.assertFalse(app.is_protected_rel(rel), rel)

    def test_contains_protected(self):
        self.assertFalse(app.contains_protected(os.path.join(self.ws, "aulas")))
        os.makedirs(os.path.join(self.ws, "aulas", "sub", "proj"))
        open(os.path.join(self.ws, "aulas", "sub", "proj", "lakefile.lean"), "w", encoding="utf-8").close()
        self.assertTrue(app.contains_protected(os.path.join(self.ws, "aulas")))

    def test_safe_path(self):
        with self.assertRaises(ValueError):
            app.safe("../fora.lean")


class TestSessionsAndLimits(Workspace):
    def test_register_and_caps(self):
        app.ACTIVE_SESSIONS["C1"] = {"code": "C1", "scope": "AULA", "title": "T", "track": None, "students": {}, "created_at": ""}
        self.assertEqual(app.register_student("C1", {"student_id": "s1", "name": "Ana", "xp": "12"}), "T")
        self.assertEqual(app.ACTIVE_SESSIONS["C1"]["students"]["s1"]["xp"], 12)
        self.assertIsNone(app.register_student("NAO-EXISTE", {"name": "x"}))
        old = app.MAX_STUDENTS_PER_SESSION
        try:
            app.MAX_STUDENTS_PER_SESSION = 1
            app.register_student("C1", {"student_id": "s1", "xp": 50})  # mesmo aluno: atualiza
            with self.assertRaises(ValueError):
                app.register_student("C1", {"student_id": "s2"})
        finally:
            app.MAX_STUDENTS_PER_SESSION = old

    def test_bad_numbers_dont_crash(self):
        app.ACTIVE_SESSIONS["C2"] = {"code": "C2", "scope": "AULA", "title": "T", "track": None, "students": {}, "created_at": ""}
        app.register_student("C2", {"name": "<b>x</b>", "xp": "abc", "fails": None, "stars_total": 10 ** 12})
        rec = list(app.ACTIVE_SESSIONS["C2"]["students"].values())[0]
        self.assertEqual((rec["xp"], rec["fails"]), (0, 0))
        self.assertLessEqual(rec["stars_total"], 10 ** 7)

    def test_rate_limiter(self):
        rl = app.RateLimiter(3, 60)
        self.assertEqual([rl.allow("ip") for _ in range(4)], [True, True, True, False])
        self.assertTrue(rl.blocked("ip"))
        self.assertTrue(rl.allow("outro"))


class TestFilesystemHelpers(unittest.TestCase):
    def test_cleanup_temp(self):
        fd, p = tempfile.mkstemp(prefix=app.TMP_PREFIX, suffix=".lean")
        os.close(fd)
        self.assertGreaterEqual(app.cleanup_temp(), 1)
        self.assertFalse(os.path.exists(p))

    def test_safe_extract_rejects_traversal(self):
        bio = io.BytesIO()
        with tarfile.open(fileobj=bio, mode="w", encoding="utf-8") as tf:
            ti = tarfile.TarInfo("../fora.txt")
            ti.size = 1
            tf.addfile(ti, io.BytesIO(b"x"))
        d = tempfile.mkdtemp()
        with self.assertRaises(ValueError):
            app._safe_extract_tar(io.BytesIO(bio.getvalue()), d)
        shutil.rmtree(d)

    def test_safe_extract_zip(self):
        import zipfile
        d = tempfile.mkdtemp()
        ok = os.path.join(d, "ok.zip")
        with zipfile.ZipFile(ok, "w") as z:
            z.writestr("ollama.exe", b"MZ")
            z.writestr("lib/ollama/a.dll", b"x")
        out = os.path.join(d, "out")
        self.assertTrue(app._safe_extract_zip(ok, out))
        self.assertTrue(os.path.isfile(os.path.join(out, "lib", "ollama", "a.dll")))
        bad = os.path.join(d, "bad.zip")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../fora.txt", b"x")
        with self.assertRaises(ValueError):
            app._safe_extract_zip(bad, os.path.join(d, "out2"))
        shutil.rmtree(d)

    def test_windows_shortcuts_elsewhere(self):
        if os.name != "nt":
            self.assertIn("error", app.windows_shortcuts())

    @unittest.skipUnless(ctypes.util.find_library("zstd"), "libzstd ausente")
    def test_zstd_reader(self):
        z = ctypes.CDLL(ctypes.util.find_library("zstd"))
        z.ZSTD_compressBound.restype = ctypes.c_size_t
        z.ZSTD_compress.restype = ctypes.c_size_t
        z.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
        raw = os.urandom(300000) + b"A" * 3000000
        out = ctypes.create_string_buffer(z.ZSTD_compressBound(len(raw)))
        n = z.ZSTD_compress(out, len(out), raw, len(raw), 3)
        fd, p = tempfile.mkstemp(suffix=".zst")
        os.write(fd, out.raw[:n])
        os.close(fd)
        with app._ZstdReader(open(p, "rb")) as r:
            self.assertEqual(r.read(), raw)
        os.remove(p)


class TestMathlibSetup(unittest.TestCase):
    def test_windows_unsafe_paths(self):
        self.assertFalse(app._path_is_safe(r"C:\Users\Edvaldo Reis\lean-projetos"))
        self.assertFalse(app._path_is_safe(r"C:\Users\José\lean-projetos"))
        self.assertTrue(app._path_is_safe(r"C:\QED"))

    def test_pin_toolchain_uses_project_lean(self):
        """O Lean usado com a Mathlib tem que ser o da pasta da Mathlib, não o padrão (senão: 'incompatible header')."""
        eh = tempfile.mkdtemp()
        tc = "leanprover/lean4:v4.99.0-rc1"
        b = os.path.join(eh, "toolchains", "leanprover--lean4---v4.99.0-rc1", "bin")
        os.makedirs(b)
        exe = os.path.join(b, "lean.exe" if os.name == "nt" else "lean")
        open(exe, "w").close()
        proj = tempfile.mkdtemp()
        with open(os.path.join(proj, "lean-toolchain"), "w") as f:
            f.write(tc + "\n")
        old = os.environ.get("ELAN_HOME")
        os.environ["ELAN_HOME"] = eh
        try:
            env = app.pin_toolchain({"PATH": ""}, proj)
        finally:
            if old is None:
                os.environ.pop("ELAN_HOME", None)
            else:
                os.environ["ELAN_HOME"] = old
        self.assertEqual(env["QED_LEAN"], exe)
        self.assertEqual(env["ELAN_TOOLCHAIN"], tc)

    def test_broken_mathlib_does_not_break_simple_files(self):
        prep = {"mathlib": True, "offset": 1}
        bad = {"messages": [{"line": 1, "sev": "error", "text": "failed to read file 'c:\\x\\Init.olean', incompatible header"}]}
        self.assertTrue(app._mathlib_broke(bad, prep))
        self.assertFalse(app._mathlib_broke(bad, {"mathlib": True, "offset": 0}))  # import escrito pelo aluno: não desliga nada
        self.assertFalse(app._mathlib_broke({"messages": [{"line": 3, "sev": "error", "text": "type mismatch"}]}, prep))

    def test_no_build_from_source_without_cache(self):
        """Sem o cache da Mathlib, nunca chamar 'lake build' (compilaria a Mathlib inteira por horas)."""
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, ".lake", "packages", "mathlib", "Mathlib", "Tactic"))
        open(os.path.join(d, ".lake", "packages", "mathlib", "Mathlib", "Tactic", "Ring.lean"), "w").close()
        open(os.path.join(d, "lakefile.toml"), "w").close()
        self.assertEqual(app.mathlib_oleans(d), 0)
        called = []
        orig = app.run
        app.run = lambda cmd, **k: (called.append(cmd), (0, "", ""))[1]
        try:
            self.assertFalse(app.setup_auto_mathlib(d, build=True))
        finally:
            app.run = orig
        self.assertFalse(any("build" in c for c in called), called)


class TestJobs(unittest.TestCase):
    """Tarefas (instalar Lean/Mathlib/IA): o registro tem que aparecer e a tarefa tem que terminar."""
    def wait(self):
        t0 = time.time()
        while app.JOB["running"] and time.time() - t0 < 30:
            time.sleep(0.1)
        self.assertFalse(app.JOB["running"])

    def test_job_log_appends_and_collapses_progress(self):
        app.JOB["lines"].clear()
        for l in ["▶ etapa", "Downloaded: 1/100", "Downloaded: 99/100", "fim", "⏳ 1 s", "⏳ 2 s"]:
            app.job_log(l)
        self.assertEqual(list(app.JOB["lines"]), ["▶ etapa", "Downloaded: 99/100", "fim", "⏳ 2 s"])

    def test_job_finishes_even_if_step_raises(self):
        def boom():
            raise RuntimeError("falha de teste")
        self.assertTrue(app.start_job("teste", [("explode", boom)]))
        self.wait()
        self.assertIs(app.JOB["ok"], False)
        self.assertTrue(any("falha de teste" in l for l in app.JOB["lines"]))

    @unittest.skipIf(os.name == "nt", "usa sh")
    def test_sh_shows_heartbeat_when_silent(self):
        self.assertTrue(app.start_job("teste", [("quieto", app.sh(["sh", "-c", "sleep 3; echo pronto"], quiet_after=1))]))
        self.wait()
        lines = list(app.JOB["lines"])
        self.assertIs(app.JOB["ok"], True)
        self.assertTrue(any(l.startswith("⏳ Ainda trabalhando") for l in lines), lines)
        self.assertIn("pronto", lines)


class TestDeclIndex(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="qedtest-ml-")
        os.makedirs(os.path.join(self.root, "Algebra", "Group"))
        with open(os.path.join(self.root, "Algebra", "Group", "Basic.lean"), "w", encoding="utf-8") as f:
            f.write("namespace X\n/-- Inverso do produto. -/\n@[to_additive]\ntheorem mul_inv_rev (a b : G) : (a * b)⁻¹ = b⁻¹ * a⁻¹ := sorry\n"
                    "@[to_additive abs_sub_le]\ntheorem mabs_div_le (a b c : G) : 1 = 1 := rfl\nprotected theorem sq_nonneg (m : Int) : 0 ≤ m ^ 2 := sorry\nend X\n")
        with open(os.path.join(self.root, "Sq.lean"), "w", encoding="utf-8") as f:
            f.write("theorem sq_nonneg (a : R) : 0 ≤ a ^ 2 := sorry\n")
        self._old = app._lean_src_roots
        app._lean_src_roots = lambda: [("Mathlib local", self.root)]
        app._DECL.update(ready=False, key=None, building=False)
        app._LEAN_INDEX.clear()

    def tearDown(self):
        app._lean_src_roots = self._old
        app._DECL.update(ready=False, key=None, building=False)
        shutil.rmtree(self.root, ignore_errors=True)

    def test_to_additive_name(self):
        self.assertEqual(app._to_additive_name("mul_inv_rev"), "add_neg_rev")
        self.assertEqual(app._to_additive_name("mabs_div_le"), "abs_sub_le")
        self.assertIsNone(app._to_additive_name("le_refl"))

    def test_lookup(self):
        self.assertIsNotNone(app.decl_index(wait=10))
        sn = app._local_lean_snippets(["mul_inv_rev", "add_neg_rev", "abs_sub_le", "sq_nonneg", "como"])
        txt = "\n".join(sn)
        self.assertIn("Basic.lean:4] theorem mul_inv_rev", txt)
        self.assertIn("— Inverso do produto.", txt)
        self.assertIn("add_neg_rev (gerado por @[to_additive]", txt)
        self.assertIn("abs_sub_le (gerado por @[to_additive]", txt)
        self.assertIn("Sq.lean:1] theorem sq_nonneg (a : R)", txt)  # prefere a de raiz à protected
        self.assertEqual(app._local_lean_snippets(["como", "para"]), [])


class TestHTTP(Workspace):
    """Sobe o servidor real em 127.0.0.1 (porta livre) e testa as rotas."""

    def setUp(self):
        super().setUp()
        self.srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
        app.SRV = self.srv
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def call(self, path, body=None, headers=None):
        h = {"content-type": "application/json"} if body is not None else {}
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_classroom_live(self):
        """Sala ao vivo: aluno entra (direto e pela rede), professor vê status, manda mensagem, atende pedido e troca a trilha."""
        tr = {"n": "Aula 1", "m": [{"id": "m1", "t": "Soma"}, {"id": "m2", "t": "Indução"}]}
        old_base = app.CODE_PORT_BASE
        app.CODE_PORT_BASE = self.srv.server_address[1]  # a porta de teste cabe no código
        self.addCleanup(setattr, app, "CODE_PORT_BASE", old_base)
        code, r = self.call("/api/session/create", {"title": "Cálculo 1", "track": tr, "teacher": "Prof. Ana"})
        self.assertEqual(code, 200)
        cc = r["code"]
        self.assertRegex(cc, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        # o código leva até este computador: algum candidato responde à sondagem; código errado não
        cands = app.teacher_candidates(cc)
        self.assertTrue(any(app.probe_teacher(h, cc) is True for h in cands), cands)
        self.assertFalse(any(app.probe_teacher(h, "ZZZZ-ZZZZ-ZZZZ") is True for h in cands))
        self.assertEqual(app.norm_code(cc.replace("-", "").lower()), cc)
        host = "127.0.0.1:%d" % self.srv.server_address[1]
        base = {"student_id": "s1", "name": "Bia", "view": "missao", "where": "Aventura · Soma", "done_ids": [], "idle_s": 2}
        code, b = self.call("/api/class/beat", {"host": host, "code": cc.replace("-", ""), "payload": base})
        self.assertEqual((code, b.get("ok"), b.get("title"), b.get("rev")), (200, True, "Cálculo 1", 1))
        # segundo aluno no mesmo PC (sem endereço), com dificuldade
        self.call("/api/class/beat", {"host": "", "code": cc, "payload": {"student_id": "s2", "name": "Caio", "fail_streak": 4, "last_error": "type mismatch"}})
        st = self.call("/api/class/state?code=" + cc)[1]
        by = {u["name"]: u for u in st["students"]}
        self.assertEqual((by["Bia"]["status"], by["Caio"]["status"]), ("ativo", "dificuldade"))
        self.assertEqual(st["track_total"], 2)
        # pedido de ajuda + conclusão de missão viram eventos; professor atende
        self.call("/api/class/beat", {"host": host, "code": cc, "payload": dict(base, help=True, help_at=111, done_ids=["m1"])})
        st = self.call("/api/class/state?code=" + cc)[1]
        bia = [u for u in st["students"] if u["name"] == "Bia"][0]
        self.assertEqual((bia["status"], bia["track_done"]), ("ajuda", 1))
        self.assertTrue(any("concluiu Soma" in e["x"] for e in bia["events"]))
        self.assertEqual(self.call("/api/class/ack", {"code": cc, "sid": "s1"})[0], 200)
        self.call("/api/class/message", {"code": cc, "text": "Faltam 10 minutos!"})
        b = self.call("/api/class/beat", {"host": host, "code": cc, "payload": dict(base, help=True, help_at=111, last_msg=0)})[1]
        self.assertTrue(b["help_ack"])
        self.assertEqual([m["kind"] for m in b["msgs"]], ["ack", "msg"])
        b2 = self.call("/api/class/beat", {"host": "", "code": cc, "payload": {"student_id": "s2", "name": "Caio", "last_msg": 0}})[1]
        self.assertEqual([m["text"] for m in b2["msgs"]], ["Faltam 10 minutos!"])  # o "visto" era só para a Bia
        st = self.call("/api/class/state?code=" + cc)[1]
        self.assertEqual([u["status"] for u in st["students"] if u["name"] == "Bia"], ["ativo"])
        # trilha nova: revisão sobe e a turma recebe aviso
        self.assertEqual(self.call("/api/class/track", {"code": cc, "track": dict(tr, n="Aula 2")})[1]["rev"], 2)
        b = self.call("/api/class/beat", {"host": host, "code": cc, "payload": dict(base, last_msg=2)})[1]
        self.assertEqual((b["rev"], b["msgs"][-1]["kind"]), (2, "track"))
        # código errado não entra; o professor pode tirar um aluno da lista
        bad = self.call("/api/class/beat", {"host": host, "code": "ZZZZ-ZZZZ", "payload": base})[1]
        self.assertIn("error", bad)
        req = urllib.request.Request(self.base + "/api/class/ping", data=json.dumps({"code": cc, "packet": app.encrypt_session_packet("ERRA-DO22", base)}).encode(), headers={"content-type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 403)
        self.assertTrue(self.call("/api/class/remove", {"code": cc, "sid": "s2"})[1]["ok"])
        self.assertEqual(len(self.call("/api/class/state?code=" + cc)[1]["students"]), 1)
        nc = self.call("/api/class/netcheck", {})[1]
        self.assertTrue(nc["port_in_code"])
        # aula encerrada: a sondagem diz "ended" (o aluno é avisado em vez de ficar tentando)
        self.call("/api/session/close", {"code": cc, "archive": False})
        self.assertEqual(app.probe_teacher("127.0.0.1:%d" % self.srv.server_address[1], cc), "ended")

    def test_class_status_rules(self):
        now = 1000.0
        f = lambda **k: app.class_status(dict({"last_seen": now}, **k), now)
        self.assertEqual(f(), "ativo")
        self.assertEqual(app.class_status({"last_seen": now - 100}, now), "offline")
        self.assertEqual(f(idle_s=200), "parado")
        self.assertEqual(f(hidden=True), "fora")
        self.assertEqual(f(stuck_s=400), "dificuldade")
        self.assertEqual(f(help=True, help_at=5), "ajuda")
        self.assertEqual(f(help=True, help_at=5, ack_for=5), "ativo")
        self.assertEqual(app.class_status({"name": "antigo"}, now), "pacote")

    def test_status_and_job(self):
        code, s = self.call("/api/status")
        self.assertEqual((code, s["app"], s["version"]), (200, "qed-studio", app.APP_VERSION))
        code, j = self.call("/api/job")
        self.assertEqual(set(j), {"name", "running", "ok", "project", "auto", "lines"})

    def test_csrf_guards(self):
        req = urllib.request.Request(self.base + "/api/quit", data=b"{}", headers={"content-type": "text/plain"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 403)
        self.assertEqual(self.call("/api/file", {"path": "x.lean", "content": ""}, {"Origin": "http://evil.example"})[0], 403)

    def test_local_host_logic(self):
        fake = lambda ip, host: types.SimpleNamespace(client_address=(ip, 1), headers={"host": host})
        self.assertTrue(app.H.local_host(fake("127.0.0.1", "127.0.0.1:8877")))
        self.assertTrue(app.H.local_host(fake("127.0.0.1", "localhost")))
        self.assertFalse(app.H.local_host(fake("192.168.0.9", "127.0.0.1:8877")))  # Host forjado da rede
        self.assertFalse(app.H.local_host(fake("127.0.0.1", "evil.com")))          # DNS rebinding

    def test_files_protect_trash_restore(self):
        self.assertEqual(self.call("/api/file", {"path": "aulas/n.lean", "content": "-- oi"})[0], 200)
        self.assertEqual(self.call("/api/file", {"path": "mathlib_pronto/lakefile.toml", "content": "x"})[0], 403)
        self.assertEqual(self.call("/api/file/delete", {"path": "mathlib_pronto"})[0], 403)
        self.assertEqual(self.call("/api/file/rename", {"from": "aulas/n.lean", "to": "aulas/a.lean"})[0], 409)
        self.assertEqual(self.call("/api/file/delete", {"path": ""})[0], 403)
        code, r = self.call("/api/file/delete", {"path": "aulas/n.lean"})
        self.assertEqual(code, 200)
        self.assertFalse(os.path.exists(os.path.join(self.ws, "aulas", "n.lean")))
        self.assertEqual(self.call("/api/file/restore", {"trash_id": r["trash_id"], "orig_path": r["orig_path"]})[0], 200)
        self.assertTrue(os.path.exists(os.path.join(self.ws, "aulas", "n.lean")))
        code, t = self.call("/api/tree")
        self.assertIn("aulas/sub", [d["path"] for d in t["dirs"]])

    def test_session_flow(self):
        code, r = self.call("/api/session/create", {"scope": "AULA", "title": "Teste", "track": {"n": "T", "m": []}})
        sc = r["code"]
        pkt = app.encrypt_session_packet(sc, {"student_id": "s1", "name": "Bia", "xp": 7})
        self.assertEqual(self.call("/api/session/report", {"code": sc, "packet": pkt}), (200, {"ok": True, "session": "Teste"}))
        self.assertEqual(self.call("/api/session/report", {"code": sc, "packet": pkt[:-4] + "AAAA"})[0], 403)
        self.assertEqual(self.call("/api/session/report", {"code": "OUTRO", "packet": pkt})[0], 404)
        code, tr = self.call("/api/session/track?code=" + sc)
        self.assertEqual(app.decrypt_session_packet(sc, tr["packet"])["track"]["n"], "T")
        code, c = self.call("/api/session/close", {"code": sc})
        self.assertEqual(code, 200)
        self.assertTrue(c["file"].endswith("_final.json"))
        self.assertEqual(self.call("/api/session/report", {"code": sc, "packet": pkt})[0], 404)

    def test_tracks_sanitized(self):
        code, r = self.call("/api/tracks/save", {"track": {"n": "XSS", "e": "<img src=x onerror=alert(1)>", "c": "red;background:url(x)", "id": "a<b>", "m": [{"id": "m"}, "lixo"]}})
        self.assertEqual(code, 200)
        t = r["track"]
        self.assertNotIn("<", t["e"])
        self.assertEqual((t["c"], t["id"], len(t["m"])), ("#8b7bff", "ab", 1))
        code, e = self.call("/api/track/encode", {"track": t})
        self.assertEqual(self.call("/api/track/decode", {"token": e["token"]})[1]["track"]["n"], "XSS")

    def test_config_validation(self):
        self.assertEqual(self.call("/api/config", {"ai": "nada"})[0], 400)
        sysdir = os.environ.get("SystemRoot", r"C:\Windows") if os.name == "nt" else "/etc"
        self.assertEqual(self.call("/api/config", {"ai": "", "workspace": sysdir})[0], 400)
        self.assertTrue(app.unsafe_workspace(sysdir))
        self.assertFalse(app.unsafe_workspace(os.path.join(os.path.expanduser("~"), "lean-projetos")))
        self.assertEqual(self.call("/api/config", {"ai": "", "url": "javascript:alert(1)"})[0], 400)
        self.assertEqual(self.call("/api/config", {"ai": "", "model": "a b;rm"})[0], 400)
        self.assertEqual(self.call("/api/config", {"ai": "ollama", "model": "qwen2.5-coder:1.5b"})[0], 200)
        with open(app.cfg_path()) as f:
            self.assertEqual(json.load(f)["model"], "qwen2.5-coder:1.5b")
        if os.name != "nt":  # no Windows não existe esse tipo de permissão
            self.assertEqual(oct(os.stat(app.cfg_path()).st_mode & 0o777), "0o600")

    @unittest.skipUnless(shutil.which("lean"), "Lean não instalado")
    def test_fast_server_check_and_goal(self):
        app.ARGS.auto_mathlib = False
        app.ARGS.fast_check = True
        src = "theorem t (p q : Prop) (hp : p) (hq : q) : p ∧ q := by\n  constructor\n  · exact hp\n  · exact hq\n#eval 2 + 2\n"
        r = app.check(src, "", doc_key="teste.lean")
        self.assertEqual((r["engine"], r["ok"]), ("servidor", True), r)
        self.assertTrue(any(m["text"].strip() == "4" and m["line"] == 5 for m in r["messages"]))
        r2 = app.check(src.replace("exact hq", "exact hp"), "", doc_key="teste.lean")  # edição incremental
        self.assertFalse(r2["ok"])
        self.assertEqual([m["line"] for m in r2["messages"] if m["sev"] == "error"], [4])
        g = app.goal_fast(src, "", "teste.lean", 3)  # linha '· exact hp'
        self.assertEqual(len(g["before"]), 2)
        self.assertEqual(len(g["after"]), 1)
        self.assertIn("⊢ q", g["after"][0])
        self.assertEqual(app.goal_fast(src, "", "teste.lean", 4)["after"], [])  # prova concluída
        self.assertIsNone(app.goal_fast(src, "", "teste.lean", 5)["after"])     # fora de tática
        app.lsp_reset()

    @unittest.skipUnless(shutil.which("lean"), "Lean não instalado")
    def test_check_with_lean(self):
        app.ARGS.auto_mathlib = False
        r = app.check("#eval 1 + 1\ntheorem t : 2 + 2 = 4 := rfl\n", "")
        self.assertTrue(r["ok"], r)
        self.assertTrue(any(m["text"].strip() == "2" for m in r["messages"]))


class TestPartial(unittest.TestCase):
    def test_partial_sem_servidor(self):
        r = app.partial_state("arquivo_inexistente.lean")
        self.assertEqual(r["busy"], [])
        self.assertIsNone(r["messages"])

    def test_mensagens_lsp_filtram_cabecalho(self):
        dg = [{"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 1}}, "severity": 2, "message": "no cabeçalho"},
              {"range": {"start": {"line": 3, "character": 2}, "end": {"line": 3, "character": 5}}, "severity": 1, "message": "erro"}]
        m = app._lsp_messages(dg, 1)
        self.assertEqual([x["line"] for x in m], [3])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(_HOME, ignore_errors=True)
