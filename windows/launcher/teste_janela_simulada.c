/* Teste nativo (Linux) do modo --janela com um WebView2 simulado */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#define __declspec(x)
#define __stdcall
#define memset launcher_memset
#define memcpy launcher_memcpy
static int exit_code; static jmp_buf jb;
#include "launcher.c"
#undef memset
#undef memcpy
static void wcp(unsigned short *d,const unsigned short *s){if(!s){d[0]=0;return;}while((*d++=*s++));}
static void show(const char*lbl,const unsigned short*w){printf("%s",lbl);for(;*w;w++){unsigned c=*w;if(c<0x80)putchar(c);else if(c<0x800){putchar(0xC0|c>>6);putchar(0x80|(c&63));}else{putchar(0xE0|c>>12);putchar(0x80|((c>>6)&63));putchar(0x80|(c&63));}}printf("\n");}
static int weq(const unsigned short*a,const char*b){while(*a&&*b&&*a==(unsigned char)*b){a++;b++;}return !*a&&!*b;}
static int wends(const unsigned short*a,const char*b){size_t la=0,lb=strlen(b);while(a[la])la++;if(lb>la)return 0;return weq(a+la-lb,b);}
/* ---- cenário ---- */
static const unsigned short *CMDL; static int HAVE_RT, CREATE_FAIL, CB_FAIL, NO_CB;
static unsigned short NAV[4096], LOADED[4096], FLAG[4096]; static int bounds_calls, focus_calls, closed, flag_written, quit_posted=-1, timer_set;
static int find_state;
WCHAR *GetCommandLineW(void){return (WCHAR*)CMDL;}
DWORD GetModuleFileNameW(HANDLE h, WCHAR *b, DWORD n){wcp(b,u"C:\\QED\\QED Studio.exe");return 22;}
HANDLE GetModuleHandleW(const WCHAR*m){return (HANDLE)1;}
BOOL CreateProcessW(const WCHAR*a,WCHAR*c,void*x,void*y,BOOL z,DWORD f,void*e,const WCHAR*d,STARTUPINFOW*si,PROCESS_INFORMATION*pi){return 1;}
BOOL SetEnvironmentVariableW(const WCHAR*k,const WCHAR*v){return 1;}
DWORD GetEnvironmentVariableW(const WCHAR*k,WCHAR*b,DWORD n){
  if(weq(k,"ProgramFiles(x86)")){wcp(b,u"C:\\Program Files (x86)");return 22;}
  if(weq(k,"LOCALAPPDATA")){wcp(b,u"C:\\Users\\Ana\\AppData\\Local");return 26;}
  return 0;}
DWORD GetFileAttributesW(const WCHAR*p){ if(HAVE_RT && wends(p,"EmbeddedBrowserWebView.dll") && (weq(p,"C:\\Program Files (x86)\\Microsoft\\EdgeWebView\\Application\\120.0.2210.91\\EBWebView\\x64\\EmbeddedBrowserWebView.dll")||weq(p,"C:\\Program Files (x86)\\Microsoft\\EdgeWebView\\Application\\9.0.1\\EBWebView\\x64\\EmbeddedBrowserWebView.dll"))) return 0x20; return (DWORD)-1;}
BOOL CloseHandle(HANDLE h){return 1;} DWORD GetLastError(void){return 0;}
void ExitProcess(unsigned c){exit_code=c;longjmp(jb,1);}
static const char *DIRS[]={"Unins","120.0.2210.91","9.0.1","100.0.1185.36",0}; /* 100.x sem DLL */
HANDLE FindFirstFileW(const WCHAR*pat,WIN32_FIND_DATAW*fd){ if(!HAVE_RT||!weq(pat,"C:\\Program Files (x86)\\Microsoft\\EdgeWebView\\Application\\*")) return INVALID_HANDLE; find_state=0; return FindNextFileW((HANDLE)2,fd)?(HANDLE)2:INVALID_HANDLE;}
BOOL FindNextFileW(HANDLE h,WIN32_FIND_DATAW*fd){const char*s=DIRS[find_state];if(!s)return 0;find_state++;fd->dwFileAttributes=0x10;int i=0;for(;s[i];i++)fd->cFileName[i]=s[i];fd->cFileName[i]=0;return 1;}
BOOL FindClose(HANDLE h){return 1;}
HANDLE CreateFileW(const WCHAR*p,DWORD a,DWORD s,void*x,DWORD c,DWORD f,HANDLE t){wcp(FLAG,p);flag_written=1;return (HANDLE)5;}
BOOL CreateDirectoryW(const WCHAR*p,void*s){return 1;}
int MessageBoxW(HWND h,const WCHAR*m,const WCHAR*t,UINT u){return 1;}
static WNDPROC WP;
unsigned short RegisterClassExW(const WNDCLASSEXW*w){WP=w->lpfnWndProc;return w->cbSize==sizeof(WNDCLASSEXW);}
HWND CreateWindowExW(DWORD e,const WCHAR*c,const WCHAR*t,DWORD s,int x,int y,int w,int h,HWND p,HANDLE m,HANDLE i,void*l){printf("  janela %dx%d em (%d,%d)\n",w,h,x,y);return (HWND)7;}
LRESULT DefWindowProcW(HWND h,UINT m,WPARAM w,LPARAM l){return 0;}
static int msgs_left;
BOOL GetMessageW(MSG*m,HWND h,UINT a,UINT b){ if(quit_posted>=0) return 0; if(NO_CB){ m->message=0x113; m->wParam=1; m->hwnd=(HWND)7; return 1;} m->message=0x10;return 1;}
BOOL TranslateMessage(const MSG*m){return 1;}
LRESULT DispatchMessageW(const MSG*m){ if(m->message==0x10){ WP((HWND)7,0x0005,0,0); /* usuário fecha */ DestroyWindow((HWND)7);} else WP(m->hwnd,m->message,m->wParam,m->lParam); return 0;}
void PostQuitMessage(int c){quit_posted=c;}
BOOL ShowWindow(HWND h,int c){return 1;} BOOL UpdateWindow(HWND h){return 1;}
BOOL GetClientRect(HWND h,RECT*r){r->left=0;r->top=0;r->right=1200;r->bottom=800;return 1;}
HANDLE LoadIconW(HANDLE i,const WCHAR*n){return (HANDLE)3;} HANDLE LoadCursorW(HANDLE i,const WCHAR*n){return (HANDLE)4;}
SIZE_T SetTimer(HWND h,SIZE_T id,UINT ms,void*f){timer_set=ms;return id;} BOOL KillTimer(HWND h,SIZE_T id){timer_set=0;return 1;}
BOOL DestroyWindow(HWND h){WP(h,0x0002,0,0);return 1;}
BOOL SystemParametersInfoW(UINT a,UINT b,void*p,UINT c){RECT*r=p;r->left=0;r->top=0;r->right=1920;r->bottom=1040;return 1;}
BOOL SetWindowPos(HWND h,HWND a,int x,int y,int w,int z,UINT f){return 1;} BOOL SetForegroundWindow(HWND h){return 1;}
HRESULT CoInitializeEx(void*a,DWORD b){return 0;}
/* ---- WebView2 falso ---- */
static HRESULT f_qi(void*t,const GUID*g,void**p){*p=t;return 0;} static unsigned long f_ar(void*t){return 2;} static unsigned long f_rel(void*t){return 1;}
static HRESULT wv_nav(void*t,const WCHAR*u){wcp(NAV,u);return 0;}
static void *wv_vt[60]; static void *wv_obj=wv_vt;
static HRESULT c_bounds(void*t,RECT r){bounds_calls++;if(r.right!=1200||r.bottom!=800)printf("  ERRO bounds %ld %ld\n",r.right,r.bottom);return 0;}
static HRESULT c_focus(void*t,int why){focus_calls++;return 0;}
static HRESULT c_notify(void*t){return 0;}
static HRESULT c_close(void*t){closed++;return 0;}
static HRESULT c_getwv(void*t,void**p){*p=&wv_obj;return 0;}
static void *ctl_vtbl[30]; static void *ctl_obj=ctl_vtbl;
static HRESULT e_create(void*t,HWND h,Obj*hd){ if(CB_FAIL==2){((HRESULT(*)(Obj*,HRESULT,void*))hd->vtbl[3])(hd,(HRESULT)(int)0x80004005,(void*)&ctl_obj);return 0;} ((HRESULT(*)(Obj*,HRESULT,void*))hd->vtbl[3])(hd,0,&ctl_obj); return 0;}
static void *env_vtbl[8]; static void *env_obj=env_vtbl;
static int calls_rt[4],ncalls;
static HRESULT fake_create(int chk,int rt,const WCHAR*ud,void*opt,Obj*hd){ calls_rt[ncalls++]=rt; if(CREATE_FAIL&&rt==0) return (HRESULT)(int)0x80070057; if(NO_CB) return 0; if(CB_FAIL==1){((HRESULT(*)(Obj*,HRESULT,void*))hd->vtbl[3])(hd,(HRESULT)(int)0x80004005,(void*)&env_obj);return 0;} ((HRESULT(*)(Obj*,HRESULT,void*))hd->vtbl[3])(hd,0,&env_obj); return 0;}
HANDLE LoadLibraryExW(const WCHAR*p,HANDLE f,DWORD fl){wcp(LOADED,p);return (HANDLE)9;}
void *GetProcAddress(HANDLE m,const char*n){return strcmp(n,"CreateWebViewEnvironmentWithOptionsInternal")?0:(void*)fake_create;}
static void run(const char*name,const unsigned short*cl,int rt,int cf,int cbf,int nocb){
  CMDL=cl;HAVE_RT=rt;CREATE_FAIL=cf;CB_FAIL=cbf;NO_CB=nocb;NAV[0]=LOADED[0]=FLAG[0]=0;bounds_calls=focus_calls=closed=flag_written=ncalls=0;quit_posted=-1;exit_code=-1;
  printf("== %s\n",name); if(!setjmp(jb))WinMainCRTStartup();
  printf("  saída=%d  bounds=%d foco=%d fechou=%d aviso_gravado=%d tipos=",exit_code,bounds_calls,focus_calls,closed,flag_written);for(int i=0;i<ncalls;i++)printf("%d ",calls_rt[i]);printf("\n");
  if(LOADED[0])show("  dll: ",LOADED); if(NAV[0])show("  abriu: ",NAV); if(FLAG[0])show("  aviso: ",FLAG);}
int main(){
  for(int i=0;i<60;i++)wv_vt[i]=0; wv_vt[5]=(void*)wv_nav;
  for(int i=0;i<30;i++)ctl_vtbl[i]=0; ctl_vtbl[0]=f_qi;ctl_vtbl[1]=f_ar;ctl_vtbl[2]=f_rel;ctl_vtbl[6]=c_bounds;ctl_vtbl[12]=c_focus;ctl_vtbl[23]=c_notify;ctl_vtbl[24]=c_close;ctl_vtbl[25]=c_getwv;
  for(int i=0;i<8;i++)env_vtbl[i]=0; env_vtbl[3]=e_create;
  run("ok", u"\"C:\\QED\\QED Studio.exe\" --janela http://127.0.0.1:8877 \"C:\\Users\\Ana Lúcia\\AppData\\Local\\qed-studio\\webview2\"",1,0,0,0);
  run("sem WebView2", u"QED.exe --janela http://127.0.0.1:8877 C:\\x",0,0,0,0);
  run("tipo 0 recusado -> tenta 1", u"QED.exe --janela http://127.0.0.1:8878 C:\\x",1,1,0,0);
  run("ambiente falhou", u"QED.exe --janela http://127.0.0.1:8877 C:\\x",1,0,1,0);
  run("controller falhou", u"QED.exe --janela http://127.0.0.1:8877 C:\\x",1,0,2,0);
  run("sem resposta (timer)", u"QED.exe --janela http://127.0.0.1:8877 C:\\x",1,0,0,1);
  return 0;}
