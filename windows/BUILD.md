# Compilar os executáveis do Windows (em Linux, com clang + lld + llvm-rc)

Lançador (`QED Studio.exe`):
    cd windows/launcher
    for l in kernel32 user32 ole32; do llvm-dlltool -m i386:x86-64 -d $l.def -l $l.lib; done
    llvm-rc /FO qed.res qed.rc
    clang --target=x86_64-pc-windows-msvc -ffreestanding -fno-stack-protector -fno-builtin -O2 -fshort-wchar -c launcher.c -o launcher.obj
    lld-link /subsystem:windows /entry:WinMainCRTStartup /nodefaultlib /OUT:"QED Studio.exe" launcher.obj qed.res kernel32.lib user32.lib ole32.lib

Instalador (`QED-Studio-Setup.exe`): crie `payload.zip` com o conteúdo da pasta "QED Studio"
(QED Studio.exe, runtime/ = Python embutido, app/lean_app.py, LEIA-ME.txt) e então:
    cd windows/setup
    for l in kernel32 user32 gdi32 advapi32; do llvm-dlltool -m i386:x86-64 -d $l.def -l $l.lib; done
    llvm-rc /FO setup.res setup.rc
    clang --target=x86_64-pc-windows-msvc -ffreestanding -fno-stack-protector -fno-builtin -O2 -fshort-wchar -DAPPVER='"5.1.1"' -c setup.c -o setup.obj
    lld-link /subsystem:windows /entry:WinMainCRTStartup /nodefaultlib /OUT:QED-Studio-Setup.exe setup.obj setup.res kernel32.lib user32.lib gdi32.lib advapi32.lib
