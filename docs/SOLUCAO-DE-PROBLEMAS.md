# Solução de problemas e perguntas frequentes

## Informações para pedir ajuda
Clique na versão no topo → **⧉ Copiar informações**. No Windows, o registro fica em `%LOCALAPPDATA%\qed-studio\debug.log`. A aba **Debug** também mostra o registro.

## Diagnóstico automático
A pasta `ferramentas/` tem um script que testa a instalação, o servidor local, o Lean, o Mathlib e a segurança, e grava um relatório (`qed-relatorio-windows.md` ou `qed-relatorio-linux.md`) para você anexar a um pedido de ajuda.
- **Windows:** dê dois cliques em `Diagnostico.bat` (usa o Python que vem com o programa; nenhuma instalação extra).
- **Linux:** `python3 qed_diagnostico.py` (opções: `--rapido`, `--abrir`, `--app CAMINHO`).
O script não altera seus arquivos: usa uma pasta temporária.

**Bateria completa (recomendado):** `Bateria.bat` (Windows) ou `bateria.sh` (Linux) roda o diagnóstico, a verificação visual, o teste da Sala de Aula e (no Windows) o teste da janela própria, e junta tudo num `.zip` para enviar.

**Sala de Aula entre dois computadores:** `Sala-Professor.bat` num computador e `Sala-Aluno.bat` (com o código mostrado) em outro da mesma rede. Cada um grava o seu relatório (`qed-sala-professor-*.md`, `qed-sala-aluno-*.md`). Os relatórios não trazem os endereços completos.

**Verificação visual:** `qed_visual.py` (Windows: `Visual.bat`) abre o programa num Edge/Chrome sem janela, percorre as telas principais em três tamanhos de janela, tira prints, mede layout cortado e erros de JavaScript e cria `qed-visual-<sistema>.zip` com um `index.html` para olhar as imagens. Também não instala nada.

## Perguntas frequentes
**Preciso ter Python?** No Windows com o instalador, não: ele vem junto. No Linux, `python3` é dependência do `.deb`.

**Funciona sem internet?** Sim, depois de instalar Lean, Mathlib e (se quiser) a IA local. Ative o modo offline nas Configurações.

**Por que o programa não baixou nada sozinho?** É proposital. Tudo é instalado só quando você clica no Check-up.

**A verificação está lenta.** A primeira verificação com Mathlib carrega bastante coisa. As seguintes são rápidas (servidor Lean persistente). Confira em ⚙ que a *verificação rápida* está ativa. Cada arquivo aberto ocupa um processo do Lean com a Mathlib (1–2 GB): com menos de 10 GB de RAM, o programa mantém só 2 arquivos "quentes" ao mesmo tempo. Com pouca RAM livre, feche outros programas pesados. Prefira também não escrever `import Mathlib` inteiro: sem linha de import, o programa usa um conjunto leve e pré-compilado.

## Problemas comuns
| Sintoma | O que fazer |
|---|---|
| "Lean não encontrado" | Check-up → **⬇ Instalar Lean 4**. Depois reabra o programa |
| Mathlib não instala no Windows | Feche o QED Studio e o VS Code e rode **`Mathlib.bat`** (pasta de ferramentas): ele instala mostrando tudo e gera `qed-mathlib-windows.md` para o suporte. Antes, instale o Git (`winget install Git.Git`), use 🛡 **Acelerar** no Check-up e desligue VPN (ex.: Cloudflare WARP). Com espaço ou acento no nome de usuário, a Mathlib vai para `C:\QED`. O log da tarefa mostra ⏳ com o tempo e os GB já baixados. A primeira instalação leva de 10 a 40 min |
| A janela abre no Edge (Windows) | Falta o WebView2 Runtime (comum só no Windows 10). Instale-o pelo site da Microsoft e reabra o programa |
| Windows bloqueou o `.exe` | *Mais informações → Executar assim mesmo*; ou use o `.bat` alternativo |
| Antivírus removeu o `.exe` | Restaure e adicione exceção, ou use `python lean_app.py` |
| A janela não abre (Linux) | Instale `python3-gi gir1.2-webkit2-4.1`, ou rode `qed-studio --browser` |
| Porta ocupada | Use `--port 8890` |
| Alunos não conseguem entrar | Mesma rede (Wi-Fi)? Na Sala do professor: **⋯ → 🔌 Testar a rede** (rede *Pública* no Windows bloqueia; VPN ligada atrapalha). Código digitado certo? |
| Instalação do Ollama falhou | Use o botão do Check-up de novo; não precisa de `sudo`. Veja o registro |
| Missão de código não conta | O Lean precisa estar ✔ e a prova não pode ter `sorry`, `admit` ou `axiom` |
| Aviso de arquivo protegido (403) | É uma proteção de arquivos críticos do programa. Trabalhe na sua pasta de trabalho |

## Limpeza completa
Apague (se quiser) `%LOCALAPPDATA%\qed-studio`, `%APPDATA%\qed-studio` e `%USERPROFILE%\.elan` (Windows), além da sua pasta de trabalho, se não precisar mais dela.
