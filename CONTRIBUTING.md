# Como contribuir

1. Faça um fork e crie um ramo (`git checkout -b minha-melhoria`).
2. O app é um único arquivo (`lean_app.py`), somente biblioteca padrão do Python 3.8+. Não adicione dependências.
3. Rode os testes: `python3 -m unittest test_lean_app` (os testes que dependem do Lean são pulados se ele não estiver instalado).
4. Se mexer na interface, abra o app e confira em tamanhos de janela pequenos, nos temas claro/escuro e no Modo Projetor.
5. Atualize `CHANGELOG.md` e abra um Pull Request descrevendo o que mudou e por quê.

Missões novas: cada uma tem `id`, `t` (título), `k` (tipo), `xp` e, nas de código, o objetivo, o código inicial e as exigências. Verifique no Lean real antes de enviar, e confira se os nomes declarados não colidem com a Mathlib.
Os executáveis do Windows são compilados a partir de `windows/` (veja `windows/BUILD.md`).
