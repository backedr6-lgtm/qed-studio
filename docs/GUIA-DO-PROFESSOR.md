# Guia do professor — Sala de Aula

A **🎓 Sala** (no topo do programa) tem dois lados: **Professor** e **Aluno**. O professor abre uma sala e acompanha a turma ao vivo. O aluno entra na aula e recebe a trilha sozinho.

## Uma aula em 3 minutos
1. **Antes:** no **🩺 Check-up**, deixe o Lean e a Mathlib prontos (nas máquinas dos alunos também). Em **🎓 Sala → Professor → 🧭 Trilhas**, monte a trilha da aula. Cada missão é validada no Lean antes de entrar.
2. **Abrir a sala:** em **📡 Ao vivo**, escolha a trilha, dê um nome à aula e clique em **🚀 Abrir a sala**. O **telão de entrada** abre sozinho, com o código grande (ex.: `K7Q2-ZX9M-4PAB`) e os nomes de quem já entrou. No Windows, se o Firewall perguntar, permita em *Redes privadas*.
3. **Alunos entram:** no QED Studio deles, **🎓 Sala → Aluno**, escrevem o nome e o código e clicam em **Entrar**. Só isso: não há lista de aulas nem endereço para digitar. A trilha chega automaticamente. Os alunos precisam estar na mesma rede (Wi-Fi ou cabo) que o professor.
4. **Durante a aula:** feche o telão (Esc) e acompanhe o painel **Ao vivo**.
5. **Depois:** em **⋯ → Encerrar a aula**, a turma é salva no **🗂 Histórico** (com exportação em CSV) e os alunos são avisados.

## O painel ao vivo
Cada aluno é um cartão, atualizado a cada poucos segundos. Por padrão, os cartões ficam ordenados por quem precisa de atenção primeiro:

| Status | Quando aparece |
|---|---|
| ✋ **Pediu ajuda** | o aluno clicou em *Ajuda* (no topo da tela dele). Clique em **👀 Vou ajudar**: ele recebe o aviso na hora |
| 🔥 **Com dificuldade** | 3 verificações seguidas com erro, ou 5 min com o mesmo erro sem conseguir |
| ⏸ **Parado** | 3 min sem mexer no programa |
| 🪟 **Fora do app** | programa minimizado ou em segundo plano há mais de 1 min |
| ⚪ **Desconectado** | sem sinal há mais de 40 s (fechou o programa ou caiu a rede) |
| 🟢 **Ativo** / 🏁 **Concluiu** | trabalhando / terminou todas as missões da trilha |

O cartão mostra onde o aluno está (ex.: *🎯 Missão · Indução simples*), o progresso na trilha, os erros seguidos, as dicas usadas e o último erro do Lean. Clique no cartão para ver os detalhes, a linha do tempo do aluno e mandar uma mensagem só para ele.

Outras visões: **▤ Mapa da trilha** (alunos × missões: ✓ feita, • trabalhando, ! travado) e **⏱ Linha do tempo** (entradas, missões concluídas, pedidos de ajuda e erros da turma).

Botões do topo: **📣 Mensagem** (para a turma toda; chega em até 8 s), **🧭 Trilha** (troca a trilha no meio da aula: ela chega a todos, inclusive a quem já entrou) e **⋯** (salvar retrato, CSV, pacote cifrado para quem está sem rede, abrir outra sala, encerrar).

## Se os alunos não conseguem entrar
Use **⋯ → 🔌 Testar a rede**. O teste confere se o computador está numa rede local, se a sala recebe alunos e se o código leva até ele. No Windows, ele mostra também se a rede está como **Pública**, que bloqueia os alunos (troque para *Rede privada*). Se houver VPN ligada (ex.: Cloudflare WARP), desligue-a durante a aula.

Como funciona: o código tem 12 caracteres. Oito deles são o segredo da aula (a chave de toda a cifragem). O resto é o final do endereço do seu computador na rede e a porta do programa, embaralhados com o segredo. O QED Studio do aluno completa o início do endereço com o da própria rede. Por isso ninguém vê nem digita endereço, mas professor e alunos precisam estar na mesma rede.

## Sem rede local
Se os computadores não se enxergam, use **⋯ → Trilha cifrada (sem rede)** e mande o pacote `QEDSESS:…` junto com o código. O aluno importa em **Sala → Aluno → 📦 Sem rede** e de lá gera o pacote de progresso para devolver a você. Você registra esse pacote em **🗂 Histórico**.

## O que o aluno compartilha
Enquanto está na aula, o aluno vê um aviso na tela de entrada e na própria aula. O professor recebe: nome, em que parte do QED Studio o aluno está (editor, aventura, missão e nome do arquivo aberto), o progresso nas missões, os erros do Lean (contagem e a primeira linha do último erro), as dicas usadas e há quanto tempo o aluno não mexe no programa. O conteúdo dos arquivos não é enviado. Ao sair da aula (ou quando o professor encerra), o envio para.

## Segurança
- O código da aula (12 caracteres, sem 0/O/1/I; 40 bits secretos) é a chave: todo o tráfego entre aluno e professor vai cifrado e autenticado com ele (PBKDF2-HMAC-SHA256, cifra SHA-256 em modo contador e HMAC). Quem não tem o código não lê nem falsifica os dados.
- Não há busca nem anúncio da aula na rede: só quem tem o código encontra a sala.
- A porta da rede local só é aberta enquanto houver sala aberta. Tentativas com código errado são bloqueadas temporariamente.
- Limites: 40 salas abertas e 300 alunos por sala.

## Dicas para oficinas
- Chegue 10 minutos antes: confirme o Check-up (✔ Lean, ✔ Mathlib) e projete o telão de entrada.
- O Lean roda em cada computador. A sala só troca o progresso e as trilhas, então funciona até numa rede fraca.
- Use o **Modo Projetor** (`Alt+P`) para mostrar exemplos. O painel ao vivo fica no seu computador.
- Ao final, cada aluno pode emitir o certificado em PNG.
