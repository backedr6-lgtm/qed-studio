# Trilhas do livro "Lean 4 para Matemáticos"

Quatro trilhas do **QED Studio** (modo *Aventura*) com as **52 missões** do Caderno de Exercícios do livro,
uma por nível:

| Arquivo | Trilha | Missões |
|---|---|---|
| `livro_n1.json` | Nível 1 — Iniciante | 12 (ex. 1–12) |
| `livro_n2.json` | Nível 2 — Intermediário | 14 (ex. 13–26) |
| `livro_n3.json` | Nível 3 — Análise e espaços normados | 14 (ex. 27–40) |
| `livro_n4.json` | Nível 4 — Álgebra e Geometria Diferencial | 12 (ex. 41–52) |

## Como usar

**Jeito 1 — copiar os arquivos.** Copie os `.json` para `%USERPROFILE%\lean-projetos\trilhas\` e reabra o
QED Studio. As trilhas aparecem no modo **Aventura**.

**Jeito 2 — sem copiar.** No QED Studio, clique em **Aventura → Importar / Código** (ou **Sala → Aluno → Sem rede**), cole uma linha
`QEDTRACK:…` de [`QEDTRACK_codigos.txt`](QEDTRACK_codigos.txt) no campo *1 · Receber a trilha* e clique em *Importar trilha*.

Deixe o **Mathlib automático** ligado (as missões não têm `import`).

## Aviso

As soluções vêm do Gabarito do livro e foram conferidas no Lean 4 com a Mathlib de dezembro de 2026 (arquivo `LivroCompleto.lean`). Se encontrar um erro, abra uma *issue* com o número do exercício e a mensagem do Lean.

Aplicativo: <https://github.com/backedr6-lgtm/qed-studio/releases/tag/qed-studio>
