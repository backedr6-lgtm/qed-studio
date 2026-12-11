# Segurança e privacidade

## Privacidade
- O programa roda **localmente**. Seus arquivos `.lean` não são enviados a ninguém.
- Sem IA online configurada e com o modo offline ligado, **nenhuma consulta de rede** é feita.
- Se você usar IA online, o texto enviado ao provedor segue as regras dele. A chave de API fica só no seu computador (arquivo de configuração com permissão restrita no Linux).

## Rede
- O servidor local escuta apenas em `127.0.0.1`. A porta da rede local só é aberta quando o professor abre uma sala ou liga o compartilhamento.
- Na Sala de Aula, o aluno é informado do que o professor vê (onde está no programa, progresso, erros do Lean, tempo sem mexer). O conteúdo dos arquivos não é enviado.
- Proteção contra requisições de outros sites (verificação de `Origin` e do tipo de conteúdo), lista de hosts permitidos e limite de requisições por endereço.
- Pacotes de sessão cifrados e autenticados (ver [Guia do professor](GUIA-DO-PROFESSOR.md)).

## Arquivos
- Extração de pacotes `.zip`/`.tar` recusa caminhos que saiam da pasta de destino.
- Arquivos e pastas críticos do programa são somente leitura (interface e servidor recusam alterações).

## Relatar uma falha de segurança
Abra um aviso privado pela aba **Security** do repositório no GitHub (ou contate o mantenedor). Evite publicar detalhes antes da correção.
