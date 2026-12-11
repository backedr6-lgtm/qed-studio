/* QED Studio.exe — lançador nativo para Windows (sem CRT; só kernel32/user32/ole32).

   Modo normal:   executa <pasta>\runtime\pythonw.exe "<pasta>\app\lean_app.py" [argumentos]
   Modo janela:   QED Studio.exe --janela <url> <pasta-de-dados>
                  Abre a JANELA PRÓPRIA do QED Studio, com o motor WebView2 que já vem no Windows 10/11
                  (o mesmo do Edge, mas sem barra, abas ou perfil de navegador). O app em Python chama este modo;
                  se ele falhar, o app volta a usar a janela do Edge.
                  Códigos de saída: 0 = janela fechada pelo usuário; 3 = WebView2 não encontrado;
                  4 = WebView2 não respondeu / falhou ao criar. */
typedef unsigned short WCHAR;
typedef void *HANDLE;
typedef void *HWND;
typedef int BOOL;
typedef unsigned int UINT;
typedef unsigned long DWORD;
typedef long HRESULT;
typedef unsigned long long SIZE_T;
typedef unsigned long long WPARAM;
typedef long long LPARAM;
typedef long long LRESULT;
typedef struct { long left, top, right, bottom; } RECT;
typedef struct { HWND hwnd; UINT message; WPARAM wParam; LPARAM lParam; DWORD time; long ptx, pty; DWORD priv; } MSG;
typedef LRESULT(__stdcall *WNDPROC)(HWND, UINT, WPARAM, LPARAM);
typedef struct {
    UINT cbSize, style; WNDPROC lpfnWndProc; int cbClsExtra, cbWndExtra;
    HANDLE hInstance, hIcon, hCursor, hbrBackground; const WCHAR *lpszMenuName, *lpszClassName; HANDLE hIconSm;
} WNDCLASSEXW;
typedef struct {
    DWORD cb; WCHAR *lpReserved; WCHAR *lpDesktop; WCHAR *lpTitle;
    DWORD dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
    unsigned short wShowWindow, cbReserved2; unsigned char *lpReserved2;
    HANDLE hStdInput, hStdOutput, hStdError;
} STARTUPINFOW;
typedef struct { HANDLE hProcess, hThread; DWORD dwProcessId, dwThreadId; } PROCESS_INFORMATION;
typedef struct { DWORD lo, hi; } FILETIME;
typedef struct {
    DWORD dwFileAttributes; FILETIME c, a, w; DWORD nFileSizeHigh, nFileSizeLow, r0, r1;
    WCHAR cFileName[260]; WCHAR cAlternateFileName[14]; DWORD obs0, obs1; unsigned short obs2;
} WIN32_FIND_DATAW;

#define IMP __declspec(dllimport)
IMP DWORD __stdcall GetModuleFileNameW(HANDLE, WCHAR *, DWORD);
IMP HANDLE __stdcall GetModuleHandleW(const WCHAR *);
IMP WCHAR *__stdcall GetCommandLineW(void);
IMP BOOL __stdcall CreateProcessW(const WCHAR *, WCHAR *, void *, void *, BOOL, DWORD, void *,
                                  const WCHAR *, STARTUPINFOW *, PROCESS_INFORMATION *);
IMP BOOL __stdcall SetEnvironmentVariableW(const WCHAR *, const WCHAR *);
IMP DWORD __stdcall GetEnvironmentVariableW(const WCHAR *, WCHAR *, DWORD);
IMP DWORD __stdcall GetFileAttributesW(const WCHAR *);
IMP BOOL __stdcall CloseHandle(HANDLE);
IMP void __stdcall ExitProcess(unsigned);
IMP DWORD __stdcall GetLastError(void);
IMP HANDLE __stdcall LoadLibraryExW(const WCHAR *, HANDLE, DWORD);
IMP void *__stdcall GetProcAddress(HANDLE, const char *);
IMP HANDLE __stdcall FindFirstFileW(const WCHAR *, WIN32_FIND_DATAW *);
IMP BOOL __stdcall FindNextFileW(HANDLE, WIN32_FIND_DATAW *);
IMP BOOL __stdcall FindClose(HANDLE);
IMP HANDLE __stdcall CreateFileW(const WCHAR *, DWORD, DWORD, void *, DWORD, DWORD, HANDLE);
IMP BOOL __stdcall CreateDirectoryW(const WCHAR *, void *);
IMP int __stdcall MessageBoxW(HWND, const WCHAR *, const WCHAR *, UINT);
IMP unsigned short __stdcall RegisterClassExW(const WNDCLASSEXW *);
IMP HWND __stdcall CreateWindowExW(DWORD, const WCHAR *, const WCHAR *, DWORD, int, int, int, int, HWND, HANDLE, HANDLE, void *);
IMP LRESULT __stdcall DefWindowProcW(HWND, UINT, WPARAM, LPARAM);
IMP BOOL __stdcall GetMessageW(MSG *, HWND, UINT, UINT);
IMP BOOL __stdcall TranslateMessage(const MSG *);
IMP LRESULT __stdcall DispatchMessageW(const MSG *);
IMP void __stdcall PostQuitMessage(int);
IMP BOOL __stdcall ShowWindow(HWND, int);
IMP BOOL __stdcall UpdateWindow(HWND);
IMP BOOL __stdcall GetClientRect(HWND, RECT *);
IMP HANDLE __stdcall LoadIconW(HANDLE, const WCHAR *);
IMP HANDLE __stdcall LoadCursorW(HANDLE, const WCHAR *);
IMP SIZE_T __stdcall SetTimer(HWND, SIZE_T, UINT, void *);
IMP BOOL __stdcall KillTimer(HWND, SIZE_T);
IMP BOOL __stdcall DestroyWindow(HWND);
IMP BOOL __stdcall SystemParametersInfoW(UINT, UINT, void *, UINT);
IMP BOOL __stdcall SetWindowPos(HWND, HWND, int, int, int, int, UINT);
IMP BOOL __stdcall SetForegroundWindow(HWND);
IMP HRESULT __stdcall CoInitializeEx(void *, DWORD);

#define BUF 4096
#define INVALID_FILE_ATTRIBUTES ((DWORD)-1)
#define INVALID_HANDLE ((HANDLE)(long long)-1)
#define CREATE_UNICODE_ENVIRONMENT 0x00000400
#define FILE_ATTRIBUTE_DIRECTORY 0x10

void *memset(void *d, int c, SIZE_T n) { unsigned char *p = d; while (n--) *p++ = (unsigned char)c; return d; }
void *memcpy(void *d, const void *s, SIZE_T n) { unsigned char *a = d; const unsigned char *b = s; while (n--) *a++ = *b++; return d; }

static SIZE_T wlen(const WCHAR *s) { SIZE_T n = 0; while (s[n]) n++; return n; }
static WCHAR *wcat(WCHAR *d, const WCHAR *s, WCHAR *end) { while (*s && d < end - 1) *d++ = *s++; *d = 0; return d; }
static int wstarts(const WCHAR *s, const WCHAR *p) { while (*p) if (*s++ != *p++) return 0; return 1; }

static WCHAR exe[BUF], dir[BUF], py[BUF], app[BUF], cmd[BUF * 4], msg[BUF * 2];

static void fail(const WCHAR *what, const WCHAR *path) {
    WCHAR *p = msg, *e = msg + BUF * 2;
    p = wcat(p, what, e); p = wcat(p, L"\n\n", e); p = wcat(p, path, e);
    p = wcat(p, L"\n\nMantenha as pastas \"runtime\" e \"app\" ao lado do QED Studio.exe (extraia o .zip inteiro).", e);
    MessageBoxW(0, msg, L"QED Studio", 0x10 /* MB_ICONERROR */);
    ExitProcess(1);
}

/* Lê o próximo argumento (com ou sem aspas) da linha de comando; devolve o ponteiro após ele. */
static WCHAR *next_arg(WCHAR *cl, WCHAR *out, SIZE_T cap) {
    SIZE_T n = 0;
    while (*cl == L' ' || *cl == L'\t') cl++;
    if (*cl == L'"') { cl++; while (*cl && *cl != L'"') { if (n < cap - 1) out[n++] = *cl; cl++; } if (*cl) cl++; }
    else { while (*cl && *cl != L' ' && *cl != L'\t') { if (n < cap - 1) out[n++] = *cl; cl++; } }
    out[n] = 0;
    return cl;
}

/* ===================== Janela própria (WebView2) ===================== */
typedef struct { unsigned long a; unsigned short b, c; unsigned char d[8]; } GUID;
typedef struct Obj { void **vtbl; long ref; } Obj;
#define VT(o) (*(void ***)(o))

static HWND g_hwnd;
static void *g_ctl, *g_wv;           /* ICoreWebView2Controller*, ICoreWebView2* */
static int g_exit = 0;
static WCHAR g_url[BUF * 2], g_data[BUF], g_dll[BUF], g_flag[BUF];

static HRESULT __stdcall o_qi(Obj *t, const GUID *riid, void **ppv) {
    /* IMarshal ({00000003-0000-0000-C000-000000000046}) não é implementado; o resto é tratado como o próprio objeto */
    if (riid && riid->a == 3 && riid->b == 0 && riid->c == 0) { *ppv = 0; return (HRESULT)0x80004002L; }
    *ppv = t; t->ref++; return 0;
}
static unsigned long __stdcall o_addref(Obj *t) { return (unsigned long)++t->ref; }
static unsigned long __stdcall o_release(Obj *t) { return (unsigned long)(t->ref > 1 ? --t->ref : 1); }

static void resize(void) {
    if (!g_ctl) return;
    RECT r; GetClientRect(g_hwnd, &r);
    ((HRESULT(__stdcall *)(void *, RECT))VT(g_ctl)[6])(g_ctl, r);           /* put_Bounds */
}
static void focus_web(void) {
    if (g_ctl) ((HRESULT(__stdcall *)(void *, int))VT(g_ctl)[12])(g_ctl, 0); /* MoveFocus(PROGRAMMATIC) */
}
static void give_up(int code) { if (!g_ctl) { g_exit = code; DestroyWindow(g_hwnd); } }

static HRESULT __stdcall ctl_done(Obj *t, HRESULT hr, void *ctl) {
    (void)t;
    if (hr < 0 || !ctl) { give_up(4); return 0; }
    ((unsigned long(__stdcall *)(void *))VT(ctl)[1])(ctl);                  /* AddRef: guardamos o controller */
    g_ctl = ctl;
    KillTimer(g_hwnd, 1);
    resize();
    if (((HRESULT(__stdcall *)(void *, void **))VT(ctl)[25])(ctl, &g_wv) < 0 || !g_wv) { g_ctl = 0; give_up(4); return 0; } /* get_CoreWebView2 */
    ((HRESULT(__stdcall *)(void *, const WCHAR *))VT(g_wv)[5])(g_wv, g_url); /* Navigate */
    focus_web();
    HANDLE f = CreateFileW(g_flag, 0x40000000 /* GENERIC_WRITE */, 0, 0, 2 /* CREATE_ALWAYS */, 0x80, 0);
    if (f != INVALID_HANDLE) CloseHandle(f);                                   /* avisa o app: a janela abriu */
    return 0;
}
static void *ctl_vt[] = { (void *)o_qi, (void *)o_addref, (void *)o_release, (void *)ctl_done };
static Obj ctl_handler = { ctl_vt, 1 };

static HRESULT __stdcall env_done(Obj *t, HRESULT hr, void *env) {
    (void)t;
    if (hr < 0 || !env) { give_up(4); return 0; }
    /* ICoreWebView2Environment::CreateCoreWebView2Controller(parent, handler) */
    if (((HRESULT(__stdcall *)(void *, HWND, Obj *))VT(env)[3])(env, g_hwnd, &ctl_handler) < 0) give_up(4);
    return 0;
}
static void *env_vt[] = { (void *)o_qi, (void *)o_addref, (void *)o_release, (void *)env_done };
static Obj env_handler = { env_vt, 1 };

static LRESULT __stdcall wndproc(HWND h, UINT m, WPARAM w, LPARAM l) {
    switch (m) {
    case 0x0005: resize(); return 0;                                           /* WM_SIZE */
    case 0x0007: focus_web(); return 0;                                        /* WM_SETFOCUS */
    case 0x0003: if (g_ctl) ((HRESULT(__stdcall *)(void *))VT(g_ctl)[23])(g_ctl); break; /* WM_MOVE: NotifyParentWindowPositionChanged */
    case 0x0113: if (w == 1) { KillTimer(h, 1); give_up(4); } return 0;       /* WM_TIMER: WebView2 não respondeu */
    case 0x02E0: {                                                             /* WM_DPICHANGED: tamanho sugerido */
        RECT *r = (RECT *)l;
        SetWindowPos(h, 0, r->left, r->top, r->right - r->left, r->bottom - r->top, 0x0014 /* NOZORDER|NOACTIVATE */);
        return 0; }
    case 0x0002:                                                               /* WM_DESTROY */
        if (g_ctl) { ((HRESULT(__stdcall *)(void *))VT(g_ctl)[24])(g_ctl); g_ctl = 0; } /* Close */
        PostQuitMessage(g_exit);
        return 0;
    }
    return DefWindowProcW(h, m, w, l);
}

/* compara versões "120.0.2210.91" */
static int vercmp(const WCHAR *a, const WCHAR *b) {
    for (;;) {
        unsigned long x = 0, y = 0;
        while (*a >= L'0' && *a <= L'9') x = x * 10 + (*a++ - L'0');
        while (*b >= L'0' && *b <= L'9') y = y * 10 + (*b++ - L'0');
        if (x != y) return x < y ? -1 : 1;
        if (*a != L'.' && *b != L'.') return 0;
        if (*a == L'.') a++;
        if (*b == L'.') b++;
    }
}

/* Procura <base>\<versão>\EBWebView\x64\EmbeddedBrowserWebView.dll (pega a versão mais nova). */
static int find_in(const WCHAR *base) {
    static WCHAR pat[BUF], best[300], cand[BUF];
    static WIN32_FIND_DATAW fd;
    best[0] = 0;
    WCHAR *p = wcat(pat, base, pat + BUF); wcat(p, L"\\*", pat + BUF);
    HANDLE f = FindFirstFileW(pat, &fd);
    if (f == INVALID_HANDLE) return 0;
    do {
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || fd.cFileName[0] < L'0' || fd.cFileName[0] > L'9') continue;
        WCHAR *q = wcat(cand, base, cand + BUF); q = wcat(q, L"\\", cand + BUF); q = wcat(q, fd.cFileName, cand + BUF);
        wcat(q, L"\\EBWebView\\x64\\EmbeddedBrowserWebView.dll", cand + BUF);
        if (GetFileAttributesW(cand) == INVALID_FILE_ATTRIBUTES) continue;
        if (!best[0] || vercmp(fd.cFileName, best) > 0) { SIZE_T n = wlen(fd.cFileName); if (n < 299) memcpy(best, fd.cFileName, (n + 1) * 2); }
    } while (FindNextFileW(f, &fd));
    FindClose(f);
    if (!best[0]) return 0;
    WCHAR *q = wcat(g_dll, base, g_dll + BUF); q = wcat(q, L"\\", g_dll + BUF); q = wcat(q, best, g_dll + BUF);
    wcat(q, L"\\EBWebView\\x64\\EmbeddedBrowserWebView.dll", g_dll + BUF);
    return 1;
}

static int find_webview2(void) {
    static const WCHAR *vars[] = { L"ProgramFiles(x86)", L"ProgramFiles", L"LOCALAPPDATA" };
    static const WCHAR *subs[] = { L"\\Microsoft\\EdgeWebView\\Application", L"\\Microsoft\\Edge\\Application" };
    static WCHAR root[BUF], base[BUF];
    for (int s = 0; s < 2; s++)
        for (int v = 0; v < 3; v++) {
            DWORD n = GetEnvironmentVariableW(vars[v], root, BUF);
            if (!n || n >= BUF) continue;
            WCHAR *p = wcat(base, root, base + BUF); wcat(p, subs[s], base + BUF);
            if (find_in(base)) return 1;
        }
    return 0;
}

typedef HRESULT(__stdcall *CreateEnvInternal)(int checkRunningInstance, int runtimeType, const WCHAR *userDataFolder,
                                              void *environmentOptions, Obj *handler);

static void run_window(WCHAR *cl) {
    cl = next_arg(cl, g_url, BUF * 2);
    next_arg(cl, g_data, BUF);
    if (!g_url[0]) ExitProcess(4);
    if (!g_data[0]) { DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", g_data, BUF); if (!n || n >= BUF) g_data[0] = 0; else wcat(g_data + n, L"\\qed-studio\\webview2", g_data + BUF); }
    CreateDirectoryW(g_data, 0);
    WCHAR *p = wcat(g_flag, g_data, g_flag + BUF); wcat(p, L"\\qed-janela.ok", g_flag + BUF);

    if (!find_webview2()) ExitProcess(3);
    HANDLE dll = LoadLibraryExW(g_dll, 0, 0x00000008 /* LOAD_WITH_ALTERED_SEARCH_PATH */);
    if (!dll) ExitProcess(3);
    CreateEnvInternal create = (CreateEnvInternal)GetProcAddress(dll, "CreateWebViewEnvironmentWithOptionsInternal");
    if (!create) ExitProcess(3);
    CoInitializeEx(0, 0x2 /* COINIT_APARTMENTTHREADED */);

    HANDLE inst = GetModuleHandleW(0);
    WNDCLASSEXW wc; memset(&wc, 0, sizeof wc);
    wc.cbSize = sizeof wc; wc.style = 3; wc.lpfnWndProc = wndproc; wc.hInstance = inst;
    wc.hIcon = LoadIconW(inst, (const WCHAR *)1); wc.hIconSm = wc.hIcon;
    wc.hCursor = LoadCursorW(0, (const WCHAR *)32512);
    wc.hbrBackground = (HANDLE)(long long)(15 + 1); /* COLOR_BTNFACE */
    wc.lpszClassName = L"QEDStudioJanela";
    RegisterClassExW(&wc);

    RECT wa; wa.left = 0; wa.top = 0; wa.right = 1440; wa.bottom = 900;
    SystemParametersInfoW(0x0030 /* SPI_GETWORKAREA */, 0, &wa, 0);
    int ww = (int)((wa.right - wa.left) * 86 / 100), wh = (int)((wa.bottom - wa.top) * 90 / 100);
    int x = wa.left + ((wa.right - wa.left) - ww) / 2, y = wa.top + ((wa.bottom - wa.top) - wh) / 2;
    g_hwnd = CreateWindowExW(0, L"QEDStudioJanela", L"QED Studio", 0x00CF0000 /* WS_OVERLAPPEDWINDOW */,
                             x, y, ww, wh, 0, 0, inst, 0);
    if (!g_hwnd) ExitProcess(4);
    ShowWindow(g_hwnd, 1);
    UpdateWindow(g_hwnd);
    SetForegroundWindow(g_hwnd);
    SetTimer(g_hwnd, 1, 20000, 0);

    /* tipo de runtime: 0 = WebView2 instalado (evergreen); se o Windows recusar, tenta 1 */
    HRESULT hr = create(1, 0, g_data, 0, &env_handler);
    if (hr < 0) hr = create(1, 1, g_data, 0, &env_handler);
    if (hr < 0) { g_exit = 4; DestroyWindow(g_hwnd); }

    MSG m;
    while (GetMessageW(&m, 0, 0, 0) > 0) { TranslateMessage(&m); DispatchMessageW(&m); }
    ExitProcess((unsigned)g_exit);
}

/* ===================== Lançador ===================== */
void __stdcall WinMainCRTStartup(void) {
    /* argumentos repassados: tudo depois do 1º token da linha de comando */
    WCHAR *cl = GetCommandLineW();
    if (*cl == L'"') { cl++; while (*cl && *cl != L'"') cl++; if (*cl) cl++; }
    else { while (*cl && *cl != L' ' && *cl != L'\t') cl++; }
    while (*cl == L' ' || *cl == L'\t') cl++;
    if (wstarts(cl, L"--janela ")) run_window(cl + 9);

    DWORD n = GetModuleFileNameW(0, exe, BUF);
    if (n == 0 || n >= BUF) ExitProcess(2);
    memcpy(dir, exe, (n + 1) * sizeof(WCHAR));
    for (SIZE_T i = wlen(dir); i > 0; i--) if (dir[i - 1] == L'\\' || dir[i - 1] == L'/') { dir[i - 1] = 0; break; }

    WCHAR *p = wcat(py, dir, py + BUF); wcat(p, L"\\runtime\\pythonw.exe", py + BUF);
    p = wcat(app, dir, app + BUF); wcat(p, L"\\app\\lean_app.py", app + BUF);
    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) fail(L"Não encontrei o Python embutido:", py);
    if (GetFileAttributesW(app) == INVALID_FILE_ATTRIBUTES) fail(L"Não encontrei o aplicativo:", app);

    WCHAR *c = cmd, *ce = cmd + BUF * 4;
    c = wcat(c, L"\"", ce); c = wcat(c, py, ce); c = wcat(c, L"\" \"", ce); c = wcat(c, app, ce); c = wcat(c, L"\"", ce);
    if (*cl) { c = wcat(c, L" ", ce); c = wcat(c, cl, ce); }

    SetEnvironmentVariableW(L"QED_LAUNCHER", exe);
    SetEnvironmentVariableW(L"QED_PORTABLE", dir);
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");
    SetEnvironmentVariableW(L"PYTHONDONTWRITEBYTECODE", L"1");

    STARTUPINFOW si; PROCESS_INFORMATION pi;
    memset(&si, 0, sizeof si); memset(&pi, 0, sizeof pi);
    si.cb = sizeof si;
    if (!CreateProcessW(py, cmd, 0, 0, 0, CREATE_UNICODE_ENVIRONMENT, 0, dir, &si, &pi))
        fail(L"Não consegui iniciar o Python embutido.", py);
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
    ExitProcess(0);
}
