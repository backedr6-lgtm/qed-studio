# Solução de problemas e perguntas frequentes

## Informações para pedir ajuda
Clique na versão no topo → **⧉ Copiar informações**. No Windows, o registro fica em `%LOCALAPPDATA%\qed-studio\debug.log`. A aba **Debug** também mostra o registro.

## Perguntas frequentes
**Preciso ter Python?** No Windows com o instalador, não: ele vem junto. No Linux, `python3` é dependência do `.deb`.

**Funciona sem internet?** Sim, depois de instalar Lean, Mathlib e (se quiser) a IA local. Ative o modo offline nas Configurações.

**Por que o programa não baixou nada sozinho?** É proposital. Tudo é instalado só quando você clica no Check-up.

**A verificação está lenta.** A primeira verificação com Mathlib carrega bastante coisa. As seguintes são rápidas (servidor Lean persistente). Confira em ⚙ que a *verificação rápida* está ativa.

## Problemas comuns
| Sintoma | O que fazer |
|---|---|
| "Lean não encontrado" | Check-up → **⬇ Instalar Lean 4**. Depois reabra o programa |
| Mathlib não instala no Windows | Instale o Git: `winget install Git.Git` e tente de novo |
| Windows bloqueou o `.exe` | *Mais informações → Executar assim mesmo*; ou use o `.bat` alternativo |
| Antivírus removeu o `.exe` | Restaure e adicione exceção, ou use `python lean_app.py` |
| A janela não abre (Linux) | Instale `python3-gi gir1.2-webkit2-4.1`, ou rode `qed-studio --browser` |
| Porta ocupada | Use `--port 8890` |
| Alunos não conseguem entrar | Mesma rede? Firewall em *Redes privadas*? Sala criada pelo professor? |
| Instalação do Ollama falhou | Use o botão do Check-up de novo; não precisa de `sudo`. Veja o registro |
| Missão de código não conta | O Lean precisa estar ✔ e a prova não pode ter `sorry`, `admit` ou `axiom` |
| Aviso de arquivo protegido (403) | É uma proteção de arquivos críticos do programa. Trabalhe na sua pasta de trabalho |

## Limpeza completa
Apague (se quiser) `%LOCALAPPDATA%\qed-studio`, `%APPDATA%\qed-studio` e `%USERPROFILE%\.elan` (Windows), além da sua pasta de trabalho, se não precisar mais dela.
