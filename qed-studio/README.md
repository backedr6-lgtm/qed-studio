# QED Studio

Ambiente local para ensinar e praticar **Lean 4 + Mathlib**: missões interativas, verificação rápida de provas,
modo projetor para aulas, Estúdio do Professor (trilhas e sessões) e IA local opcional (Ollama).
Um único arquivo Python (`lean_app.py`), só biblioteca padrão, Python 3.8+.

## Instalar
Baixe em **Releases**:
- **Windows:** `QED-Studio-<versão>-Setup.exe` (instala em Arquivos de Programas, com atalhos e desinstalador; o Python já vem junto) ou o `.zip` portátil.
  O Windows pode avisar "O Windows protegeu o computador" porque o programa não tem assinatura digital: *Mais informações → Executar assim mesmo*.
- **Linux (Debian/Ubuntu):** `sudo apt install ./qed-studio_<versão>_all.deb`

## Rodar a partir do código
    python3 lean_app.py

O Lean 4 e a Mathlib são instalados só quando você pedir, pelo botão 🩺 Check-up.

## Testes
    python3 -m unittest test_lean_app

## Windows
Os códigos do lançador e do instalador estão em `windows/` (veja `windows/BUILD.md`).

## Licença
Autor: Edvaldo Reis. Licença [MIT](LICENSE). O Python embutido, o Lean e a Mathlib têm as próprias licenças.

## Documentação
- [Manual de uso](docs/MANUAL.md)
- [Guia do professor (Estúdio e Sala)](docs/GUIA-DO-PROFESSOR.md)
- [Instalação (Windows e Linux)](docs/INSTALACAO.md)
- [Solução de problemas e perguntas frequentes](docs/SOLUCAO-DE-PROBLEMAS.md)
- [Segurança e privacidade](docs/SEGURANCA-E-PRIVACIDADE.md)
- [Como contribuir](CONTRIBUTING.md) · [Histórico de versões](CHANGELOG.md)
