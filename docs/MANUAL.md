# Manual de uso do QED Studio

O QED Studio é um ambiente local para aprender e ensinar **Lean 4** e **Mathlib**. Ele roda no seu computador,
abre numa janela própria e usa o Lean de verdade para conferir cada linha que você escreve.

## 1. Primeiros passos
1. Abra o programa (atalho **QED Studio** no Windows; `qed-studio` no Linux; ou `python3 lean_app.py`).
2. O número da versão aparece no topo (ex.: `v4.8.0`). Clique nele para ver "Sobre" e copiar as informações do sistema.
3. Clique em **🩺 Check-up** para ver o que está pronto:
   - ✔ pronto · ⚠ atenção · ○ ainda não instalado.
   - Nada é baixado sozinho. Cada instalação (Lean 4, Mathlib, IA local, manuais) só acontece quando você clica no botão.
4. Sem o Lean instalado, você ainda pode ler as lições, fazer quizzes e atividades. As missões de código precisam do Lean.

## 2. A tela
| Área | Para que serve |
|---|---|
| Barra do topo | Nome, versão, abas de modo (**Editor**, **Aventura**, **Estúdio**), comandos (Ctrl+K), tema e modo projetor |
| Coluna de ferramentas | Arquivos, Táticas, Símbolos, Exemplos, Problemas, Debug |
| Editor | Onde você escreve Lean. A verificação roda enquanto você digita |
| Painel de objetivo | Mostra o estado da prova (hipóteses e meta `⊢`) no cursor, com **Antes → Depois** |
| Painel de IA (✦) | Tutor opcional, apoiado nos textos do Lean/Mathlib instalados |

## 3. Editor
- **Verificar:** `Ctrl+Enter`. A verificação também roda sozinha ao parar de digitar.
- **Ver o objetivo:** `Ctrl+.` mostra a meta no cursor. Os painéis mostram o que mudou depois de cada tática.
- **Símbolos:** digite `\` + nome + espaço. Exemplos: `\forall` → ∀, `\exists` → ∃, `\to` → →, `\and` → ∧, `\or` → ∨, `\not` → ¬.
- **Tab:** aceita a sugestão, vai ao próximo campo ou indenta. `Shift+Tab` desindenta.
- **Mathlib:** entra automaticamente quando está instalado. Para desligar num arquivo, escreva `-- sem-mathlib`.
- **Problemas:** lista erros e avisos com explicação em português. Há exportação para CSV.
- **Arquivos:** crie, renomeie e apague na barra lateral. Itens apagados vão para a lixeira e podem ser restaurados.
  Alguns arquivos e pastas essenciais do programa são protegidos e não podem ser alterados.

## 4. Atalhos de teclado
| Atalho | Ação |
|---|---|
| `Ctrl+K` | Paleta de comandos |
| `Ctrl+B` | Mostrar/ocultar a barra lateral |
| `Ctrl+Enter` | Verificar agora |
| `Ctrl+.` | Mostrar o objetivo no cursor |
| `Ctrl` + `+` / `−` | Tamanho da fonte |
| `Alt+P` | Entrar/sair do Modo Projetor |
| `\` + nome + espaço | Inserir símbolo |

## 5. Aventura (missões)
São **48 atividades** em **12 módulos**, em ordem crescente de dificuldade:

1. 🌱 Primeiros Passos
2. 🔤 Símbolos e Estrutura das Proposições
3. 🧠 Primeiras Provas e Táticas
4. ⚖️ Lógica Clássica e Provas por Absurdo
5. 🔢 Números e Indução
6. ∑ Álgebra e Reescrita
7. 🗂️ Conjuntos, Relações e Funções
8. 🔁 Indução Forte e Divisibilidade
9. ∫ Rumo à Análise Real
10. 📈 Cálculo Diferencial e Continuidade em ℝ
11. 🏛️ Álgebra Abstrata: Grupos e Anéis
12. 🌐 Estruturas, Geometria e Projeto Final

Tipos de atividade: **lição** (leitura), **quiz**, **ligar pares**, **preencher lacunas**, **quebra-cabeça** e **código**.
Nas missões de código o Lean confere a sua prova. Provas com `sorry`, `admit` ou `axiom`, ou sem o que a missão exige, **não contam**.
Você ganha XP e pode emitir um certificado em PNG.

## 6. Modo Projetor (para aula)
Ative em **📽** ou com `Alt+P`: fonte grande e alto contraste. Use **A−/A+** no topo para ajustar o tamanho, **☀ Claro**
para alternar o tema e **✕ Sair** para voltar. O resultado de cada `#eval` aparece alinhado à linha correspondente.

## 7. IA (opcional)
A IA é um tutor. Ela responde com base nos textos (docstrings) do Lean/Mathlib que você tem instalados, nos manuais
baixados e, se estiver online, no Loogle. No **modo offline** nada é consultado na internet.

- **Grátis e local:** Ollama (instalado pelo Check-up, sem senha de administrador). Roda no seu computador.
- **Online:** Anthropic, OpenAI, Gemini ou OpenRouter, com uma chave de API sua. A chave pode vir da variável de
  ambiente (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`) ou das Configurações.
- Respostas da IA são sugestões: **o Lean é quem decide se a prova está certa.**

## 8. Configurações (⚙)
O diálogo tem quatro abas: **Lean & Mathlib**, **IA & Manuais**, **Aparência & Oficina** e **Workspace**.
Nelas você ajusta o Lean e o Mathlib, o provedor de IA e o modo offline, o tema, a fonte e o modo projetor,
o compartilhamento na rede local e a pasta de trabalho. No Windows, a aba Workspace também recria os atalhos.

## 9. Linha de comando
    python3 lean_app.py [opções]
| Opção | Significado |
|---|---|
| `--project PASTA` | Pasta de trabalho (padrão: `~/lean-projetos`) |
| `--port N` | Porta local (padrão: 8877) |
| `--browser` | Abrir no navegador em vez de janela própria |
| `--ai {anthropic,openai,gemini,openrouter,ollama}` | Provedor de IA |
| `--model NOME` / `--url URL` / `--key CHAVE` | Modelo, endereço e chave |
| `--no-mathlib` | Começar com o Mathlib automático pausado |

## 10. Onde ficam os dados
- Seus arquivos `.lean`: pasta de trabalho (padrão `~/lean-projetos`).
- Windows: configurações em `%APPDATA%\qed-studio`, registro e cache em `%LOCALAPPDATA%\qed-studio`.
- O programa instalado em Arquivos de Programas nunca guarda seus dados: atualizar ou desinstalar não apaga o seu trabalho.
