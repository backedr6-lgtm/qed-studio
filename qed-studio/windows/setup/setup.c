/* Instalador/Desinstalador do QED Studio para Windows (sem CRT; kernel32/user32/gdi32/advapi32).
   Setup.exe            -> instala em %ProgramFiles%\QED Studio (pede administrador)
   Setup.exe /S         -> instalação silenciosa
   Setup.exe /DIR=<pasta> (opcional; precisa terminar em "QED Studio")
   Desinstalar.exe      -> remove (chamado também por "Aplicativos instalados") */
typedef unsigned short W;
typedef void *H;
typedef int B;
typedef unsigned long D;
typedef unsigned long long Z;
typedef long long LR;
typedef struct { D cb; W *r1, *desk, *title; D x, y, xs, ys, xc, yc, fill, flags; unsigned short sw, cb2; unsigned char *r2; H in, out, err; } SI;
typedef struct { H hp, ht; D pid, tid; } PI;
typedef struct { unsigned style; LR (__stdcall *proc)(H, unsigned, Z, LR); int ce, we; H inst, icon, cur, bg; const W *menu, *cls; } WC;
typedef struct { H hw; unsigned msg; Z wp; LR lp; D t; long x, y; } MSG_;

#define DI __declspec(dllimport) __stdcall
DI D GetModuleFileNameW(H, W *, D);  DI W *GetCommandLineW(void);
DI B CreateProcessW(const W *, W *, void *, void *, B, D, void *, const W *, SI *, PI *);
DI D GetEnvironmentVariableW(const W *, W *, D);  DI B SetEnvironmentVariableW(const W *, const W *);
DI D GetFileAttributesW(const W *);  DI B CloseHandle(H);  DI void ExitProcess(unsigned);
DI D GetTempPathW(D, W *);  DI H CreateFileW(const W *, D, D, void *, D, D, H);  DI B WriteFile(H, const void *, D, D *, void *);
DI H FindResourceW(H, const W *, const W *);  DI H LoadResource(H, H);  DI void *LockResource(H);  DI D SizeofResource(H, H);
DI D WaitForSingleObject(H, D);  DI B GetExitCodeProcess(H, D *);  DI B CopyFileW(const W *, const W *, B);
DI B CreateDirectoryW(const W *, void *);  DI H GetModuleHandleW(const W *);  DI void Sleep(D);  DI B DeleteFileW(const W *);
DI int MessageBoxW(H, const W *, const W *, unsigned);  DI unsigned short RegisterClassW(const WC *);
DI H CreateWindowExW(D, const W *, const W *, D, int, int, int, int, H, H, H, void *);
DI LR DefWindowProcW(H, unsigned, Z, LR);  DI B ShowWindow(H, int);  DI B UpdateWindow(H);
DI B PeekMessageW(MSG_ *, H, unsigned, unsigned, unsigned);  DI B TranslateMessage(const MSG_ *);  DI LR DispatchMessageW(const MSG_ *);
DI B DestroyWindow(H);  DI B SetWindowTextW(H, const W *);  DI int GetSystemMetrics(int);  DI LR SendMessageW(H, unsigned, Z, LR);
DI H LoadCursorW(H, const W *);  DI D MsgWaitForMultipleObjects(D, H *, B, D, D);  DI H LoadIconW(H, const W *);
DI H GetStockObject(int);
DI long RegCreateKeyExW(H, const W *, D, W *, D, D, void *, H *, D *);
DI long RegSetValueExW(H, const W *, D, D, const void *, D);  DI long RegCloseKey(H);  DI long RegDeleteKeyW(H, const W *);

#define BUF 2048
#define HKLM ((H)(Z)0x80000002ULL)
#define KEY "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\QEDStudio"
#define VER L"" APPVER
#ifndef EST_KB
#define EST_KB 120000
#endif

void *memset(void *d, int c, Z n) { unsigned char *p = d; while (n--) *p++ = (unsigned char)c; return d; }
void *memcpy(void *d, const void *s, Z n) { unsigned char *a = d; const unsigned char *b = s; while (n--) *a++ = *b++; return d; }
static Z wlen(const W *s) { Z n = 0; while (s[n]) n++; return n; }
static W *wcat(W *d, const W *s, W *end) { while (*s && d < end - 1) *d++ = *s++; *d = 0; return d; }
static int wieq(const W *a, const W *b) {
    for (;; a++, b++) { W x = *a, y = *b; if (x >= 'A' && x <= 'Z') x += 32; if (y >= 'A' && y <= 'Z') y += 32; if (x != y) return 0; if (!x) return 1; } }
static int wprefix(const W *s, const W *p) { while (*p) { W x = *s++, y = *p++; if (x >= 'a' && x <= 'z') x -= 32; if (y >= 'a' && y <= 'z') y -= 32; if (x != y) return 0; } return 1; }

static W self[BUF], dir[BUF], tmp[BUF], zip[BUF], cmd[BUF * 3], t1[BUF], t2[BUF], sysroot[BUF], arg[8][BUF];
static int nargs, silent;
static H win, label;

static LR __stdcall wp(H h, unsigned m, Z w, LR l) { if (m == 0x0010 /* WM_CLOSE */) return 0; return DefWindowProcW(h, m, w, l); }
static void pump(void) { MSG_ m; while (PeekMessageW(&m, 0, 0, 0, 1)) { TranslateMessage(&m); DispatchMessageW(&m); } }
static void say(const W *s) { if (label) { SetWindowTextW(label, s); pump(); } }
static void open_win(const W *title, const W *text) {
    if (silent) return;
    WC c; memset(&c, 0, sizeof c);
    c.proc = wp; c.inst = GetModuleHandleW(0); c.icon = LoadIconW(c.inst, (const W *)(Z)1); c.cur = LoadCursorW(0, (const W *)(Z)32512);
    c.bg = (H)(Z)6; c.cls = L"QEDSetup";
    RegisterClassW(&c);
    int w = 440, h = 130, sx = GetSystemMetrics(0), sy = GetSystemMetrics(1);
    win = CreateWindowExW(0x8, L"QEDSetup", title, 0x00C00000 | 0x10000000, (sx - w) / 2, (sy - h) / 2, w, h, 0, 0, c.inst, 0);
    label = CreateWindowExW(0, L"STATIC", text, 0x50000000 | 0x1, 12, 28, w - 40, 50, win, 0, c.inst, 0);
    SendMessageW(label, 0x30, (Z)GetStockObject(17), 1);
    UpdateWindow(win); pump();
}
static void say_box(const W *text, const W *title, unsigned fl) { if (!silent) MessageBoxW(win, text, title, fl); }

static int run(W *cl, int hidden) {
    SI si; PI pi; memset(&si, 0, sizeof si); memset(&pi, 0, sizeof pi); si.cb = sizeof si;
    if (!CreateProcessW(0, cl, 0, 0, 0, hidden ? 0x08000000 : 0, 0, 0, &si, &pi)) return -1;
    for (;;) { D r = MsgWaitForMultipleObjects(1, &pi.hp, 0, 100, 0x04FF); pump(); if (r == 0) break; if (r == 0xFFFFFFFF) break; }
    D code = 1; GetExitCodeProcess(pi.hp, &code); CloseHandle(pi.ht); CloseHandle(pi.hp); return (int)code;
}
static void spawn_detached(W *cl) {
    SI si; PI pi; memset(&si, 0, sizeof si); memset(&pi, 0, sizeof pi); si.cb = sizeof si;
    if (CreateProcessW(0, cl, 0, 0, 0, 0x08000000, 0, 0, &si, &pi)) { CloseHandle(pi.ht); CloseHandle(pi.hp); }
}
static void ps(const W *script) {
    W *c = cmd, *e = cmd + BUF * 3;
    c = wcat(c, L"powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command \"", e); c = wcat(c, script, e); wcat(c, L"\"", e);
    run(cmd, 1);
}
static void cmdexe(const W *line) { W *c = cmd, *e = cmd + BUF * 3; c = wcat(c, sysroot, e); c = wcat(c, L"\\System32\\cmd.exe /c ", e); wcat(c, line, e); run(cmd, 1); }

static void parse_args(void) {
    W *p = GetCommandLineW(); nargs = 0;
    while (*p && nargs < 8) {
        while (*p == ' ' || *p == '\t') p++;
        if (!*p) break;
        W *o = arg[nargs]; W *oe = o + BUF - 1; int q = 0;
        while (*p && (q || (*p != ' ' && *p != '\t'))) { if (*p == '"') { q = !q; p++; continue; } if (o < oe) *o++ = *p; p++; }
        *o = 0; nargs++;
    }
}
static int has(const W *flag) { for (int i = 1; i < nargs; i++) if (wieq(arg[i], flag)) return 1; return 0; }
static W *val(const W *prefix) { for (int i = 1; i < nargs; i++) if (wprefix(arg[i], prefix)) return arg[i] + wlen(prefix); return 0; }

static int ends_with_qed(const W *p) { Z n = wlen(p); static const W k[] = L"\\QED Studio"; Z m = wlen(k); if (n < m) return 0; return wieq(p + n - m, k); }
static int exists(const W *p) { return GetFileAttributesW(p) != 0xFFFFFFFFu; }
static void join(W *out, const W *a, const W *b) { W *e = out + BUF; W *p = wcat(out, a, e); wcat(p, b, e); }

static void set_str(H k, const W *name, const W *v) { RegSetValueExW(k, name, 0, 1, v, (D)((wlen(v) + 1) * 2)); }
static void set_dw(H k, const W *name, D v) { RegSetValueExW(k, name, 0, 4, &v, 4); }

static const W PS_LINKS[] =
    L"$ErrorActionPreference='Stop';"
    L"$p=Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'QED Studio';New-Item -ItemType Directory -Force -Path $p|Out-Null;"
    L"$w=New-Object -ComObject WScript.Shell;"
    L"function L($f,$t){$s=$w.CreateShortcut($f);$s.TargetPath=$t;$s.WorkingDirectory=$env:QDIR;$s.IconLocation=$env:QEXE+',0';$s.Description='QED Studio - Lean 4 + Mathlib';$s.Save()};"
    L"L (Join-Path $p 'QED Studio.lnk') $env:QEXE;"
    L"L (Join-Path $p 'Desinstalar QED Studio.lnk') $env:QUN;"
    L"L (Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'QED Studio.lnk') $env:QEXE";
static const W PS_UNLINKS[] =
    L"$p=Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'QED Studio';"
    L"Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue;"
    L"Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'QED Studio.lnk') -Force -ErrorAction SilentlyContinue;"
    L"foreach($d in 'Desktop','Programs'){$f=Join-Path ([Environment]::GetFolderPath($d)) 'QED Studio.lnk';Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue}";

static int do_install(void) {
    static const W NAME[] = L"Instalador do QED Studio " VER;
    W *pf = t1; if (!GetEnvironmentVariableW(L"ProgramFiles", pf, BUF)) wcat(pf, L"C:\\Program Files", pf + BUF);
    W *d = val(L"/DIR="); if (d && ends_with_qed(d)) wcat(dir, d, dir + BUF); else join(dir, pf, L"\\QED Studio");

    if (!silent) {
        W *c = cmd, *e = cmd + BUF * 3;
        c = wcat(c, L"Instalar o QED Studio " VER L" em:\n\n", e); c = wcat(c, dir, e);
        c = wcat(c, L"\n\nSerão criados atalhos no Menu Iniciar e na Área de Trabalho.\nSeus arquivos e configurações ficam em %LOCALAPPDATA%\\qed-studio e são preservados.", e);
        if (MessageBoxW(0, cmd, NAME, 0x24) != 6) return 3;
    }
    open_win(NAME, L"Preparando…");
    GetTempPathW(BUF, tmp); join(zip, tmp, L"qed-studio-setup.zip");
    say(L"Extraindo o pacote…");
    H res = FindResourceW(0, (const W *)(Z)2, (const W *)(Z)10);
    H lr = res ? LoadResource(0, res) : 0; void *data = lr ? LockResource(lr) : 0; D sz = res ? SizeofResource(0, res) : 0;
    if (!data || !sz) { say_box(L"O pacote de instalação está corrompido (recurso ausente). Baixe o instalador novamente.", NAME, 0x10); return 1; }
    H f = CreateFileW(zip, 0x40000000, 0, 0, 2, 0x80, 0);
    if (f == (H)(Z)-1) { say_box(L"Não consegui gravar na pasta temporária.", NAME, 0x10); return 1; }
    { const unsigned char *p = data; D left = sz; while (left) { D n = left > (1u << 20) ? (1u << 20) : left, w = 0; if (!WriteFile(f, p, n, &w, 0) || !w) break; p += w; left -= w; } CloseHandle(f);
      if (left) { say_box(L"Disco cheio ou sem permissão na pasta temporária.", NAME, 0x10); DeleteFileW(zip); return 1; } }

    if (exists(dir)) { say(L"Removendo a versão anterior…"); W *c = t2, *e = t2 + BUF; c = wcat(c, L"rmdir /s /q \"", e); c = wcat(c, dir, e); wcat(c, L"\"", e); cmdexe(t2); }
    SetEnvironmentVariableW(L"QDIR", dir); SetEnvironmentVariableW(L"QZIP", zip);
    CreateDirectoryW(dir, 0);
    say(L"Copiando os arquivos (pode levar um minuto)…");
    { W *c = cmd, *e = cmd + BUF * 3; c = wcat(c, sysroot, e); c = wcat(c, L"\\System32\\tar.exe -xf \"", e); c = wcat(c, zip, e); c = wcat(c, L"\" -C \"", e); c = wcat(c, dir, e); wcat(c, L"\"", e);
      int rc = run(cmd, 1); join(t2, dir, L"\\QED Studio.exe");
      if (rc != 0 || !exists(t2)) ps(L"Expand-Archive -LiteralPath $env:QZIP -DestinationPath $env:QDIR -Force"); }
    join(t2, dir, L"\\QED Studio.exe");
    if (!exists(t2)) { DeleteFileW(zip); say_box(L"Não foi possível extrair os arquivos. Verifique o espaço em disco e se o antivírus não bloqueou o instalador.", NAME, 0x10); return 1; }
    DeleteFileW(zip);

    say(L"Criando atalhos e registrando o aplicativo…");
    join(t1, dir, L"\\Desinstalar.exe"); CopyFileW(self, t1, 0);
    { static W fl[BUF]; join(fl, dir, L"\\installed.flag"); H h = CreateFileW(fl, 0x40000000, 0, 0, 2, 0x80, 0); if (h != (H)(Z)-1) CloseHandle(h); }
    SetEnvironmentVariableW(L"QEXE", t2); SetEnvironmentVariableW(L"QUN", t1);
    ps(PS_LINKS);

    H k = 0; D disp;
    if (RegCreateKeyExW(HKLM, L"" KEY, 0, 0, 0, 0x20006 | 0x100, 0, &k, &disp) == 0) {
        static W un[BUF * 2]; W *c = un, *e = un + BUF * 2; c = wcat(c, L"\"", e); c = wcat(c, t1, e); wcat(c, L"\" /uninstall", e);
        static W ic[BUF]; W *ci = ic, *ei = ic + BUF; ci = wcat(ci, t2, ei); wcat(ci, L",0", ei);
        set_str(k, L"DisplayName", L"QED Studio"); set_str(k, L"DisplayVersion", VER); set_str(k, L"Publisher", L"QED Studio");
        set_str(k, L"DisplayIcon", ic); set_str(k, L"InstallLocation", dir); set_str(k, L"UninstallString", un);
        set_dw(k, L"EstimatedSize", EST_KB); set_dw(k, L"NoModify", 1); set_dw(k, L"NoRepair", 1);
        RegCloseKey(k);
    }
    if (win) { DestroyWindow(win); win = 0; label = 0; }
    if (!silent) {
        if (MessageBoxW(0, L"QED Studio foi instalado.\n\nAbrir agora?", NAME, 0x24) == 6) {
            W *c = cmd, *e = cmd + BUF * 3; c = wcat(c, sysroot, e); c = wcat(c, L"\\explorer.exe \"", e); c = wcat(c, t2, e); wcat(c, L"\"", e); spawn_detached(cmd); }
    }
    return 0;
}

static int do_uninstall(void) {
    static const W NAME[] = L"Desinstalar o QED Studio";
    W *rm = val(L"/remove=");
    if (!rm) {
        wcat(dir, self, dir + BUF); for (Z i = wlen(dir); i > 0; i--) if (dir[i - 1] == '\\') { dir[i - 1] = 0; break; }
        join(t2, dir, L"\\installed.flag");
        if (!ends_with_qed(dir) || !exists(t2)) { say_box(L"Este desinstalador precisa estar dentro da pasta do QED Studio.", NAME, 0x10); return 1; }
        if (!silent && MessageBoxW(0, L"Remover o QED Studio deste computador?\n\nSeus arquivos e configurações em %LOCALAPPDATA%\\qed-studio serão mantidos (apague essa pasta se quiser removê-los também).", NAME, 0x24) != 6) return 3;
        GetTempPathW(BUF, tmp); join(t1, tmp, L"qed-studio-uninstall.exe"); CopyFileW(self, t1, 0);
        W *c = cmd, *e = cmd + BUF * 3; c = wcat(c, L"\"", e); c = wcat(c, t1, e); c = wcat(c, L"\" /remove=\"", e); c = wcat(c, dir, e); c = wcat(c, L"\"", e); if (silent) c = wcat(c, L" /S", e);
        spawn_detached(cmd); return 0;
    }
    wcat(dir, rm, dir + BUF); join(t2, dir, L"\\installed.flag");
    if (!ends_with_qed(dir) || !exists(t2)) return 1;
    Sleep(1200);
    open_win(NAME, L"Removendo o QED Studio…");
    { W *c = t1, *e = t1 + BUF; c = wcat(c, L"rmdir /s /q \"", e); c = wcat(c, dir, e); wcat(c, L"\"", e); cmdexe(t1); }
    ps(PS_UNLINKS);
    RegDeleteKeyW(HKLM, L"" KEY);
    if (win) { DestroyWindow(win); win = 0; label = 0; }
    if (exists(dir)) say_box(L"Alguns arquivos não puderam ser removidos (o QED Studio ainda está aberto?). Feche-o e apague a pasta manualmente em Arquivos de Programas.", NAME, 0x30);
    else say_box(L"O QED Studio foi removido.", NAME, 0x40);
    { W *c = cmd, *e = cmd + BUF * 3; c = wcat(c, sysroot, e); c = wcat(c, L"\\System32\\cmd.exe /c ping -n 3 127.0.0.1 >nul & del \"", e); c = wcat(c, self, e); wcat(c, L"\"", e); spawn_detached(cmd); }
    return 0;
}

void __stdcall WinMainCRTStartup(void) {
    D n = GetModuleFileNameW(0, self, BUF); if (!n || n >= BUF) ExitProcess(2);
    parse_args(); silent = has(L"/S");
    GetEnvironmentVariableW(L"SystemRoot", sysroot, BUF); if (!sysroot[0]) wcat(sysroot, L"C:\\Windows", sysroot + BUF);
    int uninstall = has(L"/uninstall") || val(L"/remove=") != 0;
    if (!uninstall) { Z l = wlen(self); static const W k[] = L"\\Desinstalar.exe"; if (l > wlen(k) && wieq(self + l - wlen(k), k)) uninstall = 1; }
    ExitProcess((unsigned)(uninstall ? do_uninstall() : do_install()));
}
