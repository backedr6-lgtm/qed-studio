# Instalação

## Windows (64 bits)
**Instalador (recomendado):** baixe `QED-Studio-<versão>-Setup.exe`, execute e aceite o pedido de administrador.
- Instala em `C:\Program Files\QED Studio`, cria atalhos no Menu Iniciar e na Área de Trabalho e aparece em *Configurações → Aplicativos*.
- O Python vem junto: **não precisa ter Python instalado**.
- O Windows pode mostrar "O Windows protegeu o computador" (programa sem assinatura digital paga): *Mais informações → Executar assim mesmo*.
- Instalação silenciosa: `QED-Studio-<versão>-Setup.exe /S` (opcional: `/DIR=C:\Pasta\QED Studio`).
- Desinstalar: *Configurações → Aplicativos → QED Studio*, ou o atalho "Desinstalar QED Studio". Seus arquivos e configurações são mantidos.

**Portátil:** extraia o `.zip` inteiro numa pasta sua e abra `QED Studio.exe`. Se o antivírus bloquear o `.exe`, use `Iniciar (alternativo).bat`.

**Requisitos:** Windows 10 ou 11 com Edge (já incluso) ou Chrome. Para a Mathlib, Git for Windows: `winget install Git.Git`.

## Linux (Debian/Ubuntu)
    sudo apt install ./qed-studio_<versão>_all.deb
    qed-studio
Dependência: `python3`. Recomendados: `git`, `curl`, `zstd` e, para janela própria, `python3-gi`, `gir1.2-gtk-3.0` e `gir1.2-webkit2-4.1`. Sem eles o app abre no navegador.

## Qualquer sistema (a partir do código)
    python3 lean_app.py
Precisa de Python 3.8 ou mais novo, nada além da biblioteca padrão.

## Lean 4, Mathlib e IA
Instale pelo **🩺 Check-up** (sem senha de administrador):
- **Lean 4:** instalador oficial `elan`.
- **Mathlib:** projeto `mathlib_pronto` (baixa o cache oficial; precisa de Git).
- **IA local:** Ollama oficial e um modelo recomendado.
- **Manuais:** documentação oficial do Lean, guardada para uso offline.

## Atualizar
Rode o novo instalador por cima (Windows) ou instale o novo `.deb`. Seus dados não são tocados.
