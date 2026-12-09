/* QED Studio.exe — lançador nativo para Windows (sem CRT, só kernel32/user32).
   Executa: <pasta>\runtime\pythonw.exe "<pasta>\app\lean_app.py" [argumentos] */
typedef unsigned short WCHAR;
typedef void *HANDLE;
typedef int BOOL;
typedef unsigned long DWORD;
typedef unsigned long long SIZE_T;
typedef struct {
    DWORD cb; WCHAR *lpReserved; WCHAR *lpDesktop; WCHAR *lpTitle;
    DWORD dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
    unsigned short wShowWindow, cbReserved2; unsigned char *lpReserved2;
    HANDLE hStdInput, hStdOutput, hStdError;
} STARTUPINFOW;
typedef struct { HANDLE hProcess, hThread; DWORD dwProcessId, dwThreadId; } PROCESS_INFORMATION;

__declspec(dllimport) DWORD __stdcall GetModuleFileNameW(HANDLE, WCHAR *, DWORD);
__declspec(dllimport) WCHAR *__stdcall GetCommandLineW(void);
__declspec(dllimport) BOOL __stdcall CreateProcessW(const WCHAR *, WCHAR *, void *, void *, BOOL, DWORD, void *,
                                                    const WCHAR *, STARTUPINFOW *, PROCESS_INFORMATION *);
__declspec(dllimport) BOOL __stdcall SetEnvironmentVariableW(const WCHAR *, const WCHAR *);
__declspec(dllimport) DWORD __stdcall GetFileAttributesW(const WCHAR *);
__declspec(dllimport) BOOL __stdcall CloseHandle(HANDLE);
__declspec(dllimport) void __stdcall ExitProcess(unsigned);
__declspec(dllimport) DWORD __stdcall GetLastError(void);
__declspec(dllimport) int __stdcall MessageBoxW(HANDLE, const WCHAR *, const WCHAR *, unsigned);

#define BUF 4096
#define INVALID_FILE_ATTRIBUTES ((DWORD)-1)
#define CREATE_UNICODE_ENVIRONMENT 0x00000400

void *memset(void *d, int c, SIZE_T n) { unsigned char *p = d; while (n--) *p++ = (unsigned char)c; return d; }
void *memcpy(void *d, const void *s, SIZE_T n) { unsigned char *a = d; const unsigned char *b = s; while (n--) *a++ = *b++; return d; }

static SIZE_T wlen(const WCHAR *s) { SIZE_T n = 0; while (s[n]) n++; return n; }
static WCHAR *wcat(WCHAR *d, const WCHAR *s, WCHAR *end) { while (*s && d < end - 1) *d++ = *s++; *d = 0; return d; }

static WCHAR exe[BUF], dir[BUF], py[BUF], app[BUF], cmd[BUF * 4], msg[BUF * 2];

static void fail(const WCHAR *what, const WCHAR *path) {
    WCHAR *p = msg, *e = msg + BUF * 2;
    p = wcat(p, what, e); p = wcat(p, L"\n\n", e); p = wcat(p, path, e);
    p = wcat(p, L"\n\nMantenha as pastas \"runtime\" e \"app\" ao lado do QED Studio.exe (extraia o .zip inteiro).", e);
    MessageBoxW(0, msg, L"QED Studio", 0x10 /* MB_ICONERROR */);
    ExitProcess(1);
}

void __stdcall WinMainCRTStartup(void) {
    DWORD n = GetModuleFileNameW(0, exe, BUF);
    if (n == 0 || n >= BUF) ExitProcess(2);
    memcpy(dir, exe, (n + 1) * sizeof(WCHAR));
    for (SIZE_T i = wlen(dir); i > 0; i--) if (dir[i - 1] == L'\\' || dir[i - 1] == L'/') { dir[i - 1] = 0; break; }

    WCHAR *p = wcat(py, dir, py + BUF); wcat(p, L"\\runtime\\pythonw.exe", py + BUF);
    p = wcat(app, dir, app + BUF); wcat(p, L"\\app\\lean_app.py", app + BUF);
    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) fail(L"Não encontrei o Python embutido:", py);
    if (GetFileAttributesW(app) == INVALID_FILE_ATTRIBUTES) fail(L"Não encontrei o aplicativo:", app);

    /* argumentos repassados: tudo depois do 1º token da linha de comando */
    WCHAR *cl = GetCommandLineW();
    if (*cl == L'"') { cl++; while (*cl && *cl != L'"') cl++; if (*cl) cl++; }
    else { while (*cl && *cl != L' ' && *cl != L'\t') cl++; }
    while (*cl == L' ' || *cl == L'\t') cl++;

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
