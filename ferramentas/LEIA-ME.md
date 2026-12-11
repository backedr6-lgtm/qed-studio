# Ferramentas de teste do QED Studio

Os scripts usam só o Python que já vem com o QED Studio (no Windows) ou o `python3` do sistema (Linux). Nada é instalado e seus arquivos e configurações não são tocados.

| O que | Windows | Linux | Resultado para enviar |
|---|---|---|---|
| **Bateria completa** (recomendado): diagnóstico + telas + Sala + janela própria | `Bateria.bat` | `./bateria.sh` | `qed-bateria-<sistema>-<data>.zip` |
| Sala de Aula num computador só | `Sala-Local.bat` | `./sala-local.sh` | `qed-sala-local-*.md` |
| Sala entre dois computadores, lado do professor | `Sala-Professor.bat` | `./sala-professor.sh` | `qed-sala-professor-*.md` |
| Sala entre dois computadores, lado do aluno | `Sala-Aluno.bat` | `./sala-aluno.sh` | `qed-sala-aluno-*.md` |
| **Instalar a Mathlib mostrando tudo** (feche o QED Studio antes) | `Mathlib.bat` | `./mathlib.sh` | `qed-mathlib-*.md` |
| Só o diagnóstico | `Diagnostico.bat` | `python3 qed_diagnostico.py` | `qed-relatorio-*.md` |
| Só as telas | `Visual.bat` | `python3 qed_visual.py` | `qed-visual-*.zip` |

**Teste entre dois computadores:** os dois precisam estar na mesma rede (Wi-Fi). Rode primeiro o do professor: ele mostra um código. No outro computador, rode o do aluno e digite esse código. O roteiro leva cerca de 2 minutos: entrar, recado, erros, pedido de ajuda, aluno parado, troca de trilha e fim. No Windows, se o Firewall perguntar no computador do professor, permita em *Redes privadas*.

Deixe todos estes arquivos juntos na mesma pasta.
