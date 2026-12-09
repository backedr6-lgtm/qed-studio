# Guia do professor — Estúdio e Sala

A aba **🎓 Estúdio do Professor** permite montar trilhas de atividades, abrir uma sala e acompanhar a turma.

## Fluxo de uma aula
1. **Antes:** abra o Estúdio e monte uma trilha (ou use as 12 trilhas prontas). No **Check-up**, instale o Lean e o Mathlib com antecedência e teste em um arquivo.
2. **Abrir a sala:** crie uma sessão. O programa gera um **código da sessão**. Só então a porta da rede local é aberta (no Windows, o Firewall pode perguntar: escolha *Redes privadas*).
3. **Alunos entram** pelo endereço mostrado na tela (computadores na mesma rede) e digitam o código.
4. **Durante a aula:** use o **Modo Projetor** (`Alt+P`). Acompanhe os relatórios dos alunos no Estúdio.
5. **Depois:** exporte o relatório em **CSV** e feche a sessão (**Encerrar sessão**). A porta da rede local é fechada.

## Trilhas
- Uma trilha é uma sequência de módulos e atividades. Pode ser compartilhada como pacote (`QEDTRACK:`) por qualquer canal (e-mail, chat, pen drive), com ou sem rede local.
- Quem recebe a trilha com o mesmo código de sessão a vê automaticamente.
- Campos de texto das trilhas são sanitizados antes de aparecer na tela.

## Pacotes protegidos
Pacotes de sessão (`QEDSESS:`) são cifrados com uma chave derivada do código da sessão (PBKDF2-HMAC-SHA256, cifra SHA-256 em modo contador e autenticação HMAC). Quem não tem o código não consegue ler nem alterar o pacote.
Isso protege o conteúdo em trânsito; não substitui outras medidas de segurança da sua rede.

## Limites
- No máximo 40 sessões ativas e 300 alunos por sessão.
- Tentativas inválidas repetidas são bloqueadas temporariamente.

## Dicas para oficinas
- Chegue 10 minutos antes: confirme o Check-up (✔ Lean, ✔ Mathlib) e o Modo Projetor no telão.
- Para turmas sem internet, use o **modo offline** e instale tudo antes.
- Peça que cada aluno abra o programa pelo próprio computador; a sala só troca relatórios e trilhas, o Lean roda localmente em cada máquina.
- Ao final, o certificado em PNG pode ser emitido por cada aluno após concluir as missões.
