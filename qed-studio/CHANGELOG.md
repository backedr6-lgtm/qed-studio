# Histórico de versões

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
