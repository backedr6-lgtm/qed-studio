# Histórico de versões

## 5.1.1

- Correção de lentidão: em algumas redes, a consulta do nome do computador espera o DNS por vários segundos. Isso deixava em ~5 s cada pergunta de status da tela e a abertura da sala. Agora o resultado é guardado por 30 s e a consulta tem tempo-limite de 0,8 s.
- Diagnóstico: mede o tempo de resposta do status e avisa se passar de 0,5 s.

## 5.1.0 — Entrar na aula só com o código

- **O aluno entra só com o código.** Saíram a lista automática de aulas na rede e o endereço do professor. O código passou a ter 12 caracteres (`K7Q2-ZX9M-4PAB`) e leva, embaralhado com o segredo da aula, o caminho até o computador do professor. Ninguém vê nem digita endereço, e a aula não é anunciada na rede.
- Telão e painel do professor mostram só o código. O endereço também saiu das Configurações.
- Novo **⋯ → 🔌 Testar a rede** no painel do professor: confere a rede local, a sala aberta, se o código leva até o computador, rede Pública no Windows e VPN.
- O aluno é avisado quando a aula é encerrada. Uma queda rápida da rede não o tira da aula (ele reconecta sozinho).
- Escolha do adaptador de rede certo quando há VPN (ex.: Cloudflare WARP) ou adaptadores virtuais.
- Chave do código guardada em memória: menos processamento por aluno (40 alunos simultâneos: mediana de 28 ms).
- Códigos de 8 caracteres da 5.0 funcionam só no mesmo computador; abra a sala de novo na 5.1.

Ferramentas de teste
- `qed_bateria.py` (`Bateria.bat`/`bateria.sh`): roda diagnóstico, visual, Sala e janela própria (Windows) e gera um único `.zip`.
- `qed_teste_sala.py`: `--local` (código, conexão, 6 status, ajuda, recados, troca de trilha, segurança, carga de 40 alunos, fim da aula) e o teste real entre dois computadores (`--professor` / `--aluno CÓDIGO`, com `Sala-Professor.bat` e `Sala-Aluno.bat`).
- Teste da janela própria (WebView2) no Windows: abre a janela por alguns segundos e confere se a página e o JavaScript carregaram.

## 5.0.0 — Sala de Aula ao vivo

**O Estúdio virou a Sala de Aula:** uma área própria, em tela cheia, com dois lados (Professor e Aluno).

Professor
- **Abrir uma sala em 3 passos:** escolher a trilha (em cartões), dar um nome e abrir.
- **Telão de entrada** para projetar: código grande, os 3 passos e os nomes de quem entrou aparecendo ao vivo.
- **Painel ao vivo:** um cartão por aluno com status (✋ pediu ajuda, 🔥 com dificuldade, ⏸ parado, 🪟 fora do app, ⚪ desconectado, 🟢 ativo, 🏁 concluiu), onde ele está no programa, progresso na trilha, erros seguidos, dicas e último erro do Lean. Os cartões ficam ordenados por quem precisa de atenção.
- Indicadores da turma: conectados, pedindo ajuda, com dificuldade, parados e progresso médio.
- **Mapa da trilha** (alunos × missões) e **linha do tempo** da turma.
- Painel do aluno com detalhes e histórico, **👀 Vou ajudar** (o aluno é avisado) e mensagem individual.
- **📣 Mensagens** para a turma, com modelos prontos.
- **Trocar a trilha no meio da aula:** chega a todos automaticamente.
- Encerrar a aula avisa os alunos e salva a turma no **Histórico**, com CSV.
- Trilhas: editor com lista de trilhas em cartões e importação de `QEDTRACK`.

Aluno
- **Entrar numa aula sem digitar IP:** o programa encontra sozinho as aulas abertas na rede (busca por UDP). O endereço manual continua disponível.
- **Códigos curtos:** `K7Q2-ZX9M`, aceitos com ou sem traço, em maiúsculas ou minúsculas. Os códigos antigos continuam valendo.
- A trilha chega sozinha ao entrar e é substituída quando o professor troca.
- **Faixa da aula no topo** com ✋ **Ajuda** a um clique, de qualquer tela. Os recados do professor aparecem na hora.
- Página "Minha aula": trilha com a próxima missão, pedido de ajuda com texto opcional, recados e estado da conexão.
- Aviso claro do que o professor vê.

Por dentro
- Sinal de presença do aluno a cada 8 s, **cifrado com o código da aula**, como os pacotes.
- Rotas novas `/api/class/*`. Professores com a 4.x ainda recebem o progresso pelo envio antigo.
- Missões de trilhas personalizadas ficam liberadas também quando vêm de fora.
- Testes novos: sala ao vivo de ponta a ponta (entrar, status, ajuda, mensagens, troca de trilha, código errado) e regras de status.

## 4.10.0

- **Janela própria.** No Windows, o programa abre na própria janela com o motor WebView2 do sistema, sem barra, abas ou perfil do Edge. Se o WebView2 faltar ou falhar, volta sozinho para a janela do Edge. No Linux, o pacote `.deb` agora instala o GTK/WebKit como dependência obrigatória, e não mais só recomendada.
- **Correção grave: instalações travadas.** A função que registra o progresso das tarefas chamava a si mesma em loop (desde a 4.7). Instalar Lean, Mathlib, IA ou manuais travava logo na primeira linha, sem mostrar nada, e a tarefa ficava "em andamento" para sempre. Corrigido, com testes novos.
- Progresso visível nas etapas longas da Mathlib: ⏳ com o tempo decorrido e os GB já gravados, mesmo quando o `git`/`lake` ficam em silêncio. As linhas de progresso repetidas são substituídas em vez de encher o log.
- Windows: 🛡 **Acelerar** no Check-up exclui do Defender só as pastas do Lean, da Mathlib e do QED Studio (pede confirmação de administrador). O `git` usa caminhos longos e nunca fica parado esperando senha.
- Verificação mais leve em máquinas com pouca RAM: menos arquivos "quentes" ao mesmo tempo (2 com menos de 10 GB, 3 com menos de 14 GB).
- A pasta de trabalho não pode mais ser uma pasta do sistema (`C:\`, `C:\Windows`, `/etc`…).
- Testes: corrigidas 3 falhas que só aconteciam no Windows (codificação de arquivo e caminho `/etc`).
- Diagnóstico: informa se o motor da janela própria (WebView2 ou GTK/WebKit) está disponível.

## 4.9.1

- Modo Projetor: a barra de projetor agora se adapta a janelas estreitas (rótulos curtos), sem cortar os botões do topo.
- `qed_visual.py`: o passo do chat de IA não espera mais a resposta (evita 90 s de travamento sem Ollama); novo teste de itens do topo que passam da borda.

## 4.9.0
- Resultados em tempo real durante a verificação, como no editor online do Lean: erros e avisos aparecem assim que o Lean os encontra, sem esperar o arquivo inteiro, e uma barra laranja na numeração mostra as linhas ainda em processamento.
- A barra de status mostra "até agora: N erro(s), N aviso(s)" enquanto a verificação roda.

## 4.8.1
- Corrigido: marcas vermelhas/amarelas e a lista de Problemas de um arquivo não aparecem mais em outro. Ao trocar de aba, a tela é limpa na hora e cada arquivo mostra só o seu resultado (com cache por arquivo).
- Resultados atrasados (de um texto que já mudou) são descartados e o arquivo é verificado de novo; mensagens de outros arquivos também são filtradas no modo clássico.
- Verificação automática mantida e mais ágil: dispara 250 ms depois de parar de digitar, e o arquivo é salvo em paralelo com a checagem.
- Aquecimento do Lean ao abrir o app (e quando o Lean passa a existir): a primeira verificação deixa de pagar o custo de carregar o Mathlib.

## 4.8.0
- Instalador para Windows (`Setup.exe`): instala em Arquivos de Programas, atalhos, entrada em Aplicativos instalados e desinstalador.
- Quando instalado pelo Setup, o app não cria atalhos duplicados.

## 4.7.0
- Versão para Windows: lançador `QED Studio.exe`, Python embutido, instalação do Lean (elan) e do Ollama sem administrador, `lake env` portátil, janelas de console ocultas, caminhos de arquivo do Windows.
- A porta da rede local só é aberta sob demanda.

## 4.6.x
- Verificação mais rápida com servidor Lean persistente (LSP) e fallback para a linha de comando.
- Versão do aplicativo visível no topo, com janela "Sobre".
- Modo Projetor melhorado (alinhamento de resultados, ajuste de fonte, tema claro).
- Interface reorganizada em módulos; exportação de relatórios em CSV; encerramento de sessões.

## 4.5.0
- Novo logo, janela de Check-up, Configurações em 4 abas, proteção de arquivos críticos.
- IA apoiada na documentação local do Lean/Mathlib, em manuais em cache e no Loogle.
- 5 novos módulos pedagógicos, Estúdio do Professor com pacotes cifrados, painel Antes → Depois, certificado em PNG.
- Instalação do Ollama sem `sudo`.
