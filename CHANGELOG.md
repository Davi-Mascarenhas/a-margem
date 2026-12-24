# Histórico de versões

O projeto segue o [versionamento semântico](https://semver.org/lang/pt-BR/).

## 0.2.7 - 2026-12-24

- Fundo da janela principal em cor lisa, a mesma do Entrelinhas em cada atmosfera. O arco-íris do Pride continua no canto.
- A primeira nota é amarela, e cada nota nova recebe uma cor da paleta, diferente da anterior. Vale como primeira a nota criada quando não há outra fora da lixeira; as arquivadas contam. Modelos, cópias e importações mantêm a cor que já têm.
- **Variar as cores** substitui **Alternar cores** nas configurações e vem ligado. Desligado, todas as notas novas usam a cor inicial.
- O estilo de fábrica das notas novas volta a ser Papel, que mostra a cor. Quem já usava o aplicativo continua com o estilo que estava em uso; no Atmosfera, a nota segue o tema, e a cor só aparece ao trocar de estilo.

## 0.2.6 - 2026-12-24

- Cartões do mural um pouco mais baixos, mais próximos de um post-it.
- O cartão cresce com o texto: primeiro para baixo e, se for longo, para o lado, ocupando duas colunas. Um texto de 1.200 caracteres aparece inteiro em uma janela de tamanho normal; o que passa do limite termina em reticências e rola durante a edição.
- Durante a edição, os outros cartões não trocam de coluna.

## 0.2.5 - 2026-12-24

- Cartões do mural quadrados, como post-its.
- Clicar em uma nota no mural abre a edição no próprio cartão, para todos os tipos de nota. As mudanças aparecem na área de trabalho, e as de lá aparecem no cartão.
- As notas da área de trabalho ficam sempre atrás das janelas, inclusive ao serem criadas.
- Permissão, confirmação e aviso de senha da atualização em caixas do próprio aplicativo, como no Entrelinhas.
- As cores do menu da nota não tremem mais ao passar o mouse.

## 0.2.4 - 2026-12-23

- Notas novas quase quadradas, como um post-it. As existentes mantêm o tamanho.
- Clicar em uma nota no mural leva a ela na área de trabalho, pronta para escrever, em vez de abrir outra janela. Se as notas estiverem ocultas, o aplicativo pergunta antes de mostrá-las.
- Atualização em **Configurações > Sobre**: procura, baixa, confere e instala uma versão nova, sempre a pedido e com confirmação extra para pré-releases. É o único acesso do aplicativo à internet.
- Aba Sobre com um único link, o do repositório.

## 0.2.3 - 2026-12-23

- Barra lateral do topo ao rodapé da janela, com o botão de recolher no próprio cabeçalho. Pesquisa em toda a largura, filtro e menu ao lado de "Notas", e ícones e textos na mesma linha.
- Barra de título e controles da janela mais próximos do Entrelinhas.
- Tema Pride com o arco-íris no canto do mural e uma linha de cores na atmosfera e no item selecionados.
- Configurações abrem e fecham na hora, sem animação.

## 0.2.2 - 2026-12-23

- Configurações na mesma caixa do Entrelinhas: fixa sobre a janela, com o fundo escurecido e desfocado, sombra, categorias ao lado, listas e botões em caixas e réguas para tamanho e opacidade. Fecha com Esc, Ctrl+W ou um clique fora.
- Fechar a janela principal com um diálogo aberto fecha só o diálogo, sem deixar a central parada.

## 0.2.1 - 2026-12-23

- Botões da barra lateral e de nova nota em uma faixa própria, abaixo da barra de título, com o nome da seção e a quantidade de notas.
- Configurações com a mesma organização do Entrelinhas: um cabeçalho, categorias ao lado e linhas sem cartões.
- Quando o GNOME ainda usa a cópia anterior da extensão, o aplicativo explica o motivo e oferece encerrar a sessão, em vez de mostrar só um erro.

## 0.2.0 - 2026-12-23

- Central refeita como um mural de notas. Pesquisa, filtros, etiquetas e configurações ficam em uma barra lateral que desliza por cima, com F9.
- Seis atmosferas, as mesmas do Entrelinhas: Claro, Escuro, Sépia Noturno, Carmim, Pride e Maré. Valem para todas as janelas e para as notas da área de trabalho.
- Estilo **Atmosfera**, padrão das notas novas. As notas existentes não mudam, e quem já tinha escolhido estilo ou cor próprios continua com eles.
- Aparência sincronizada com o Entrelinhas por um arquivo em comum, com oferta de importar na primeira abertura e depois da atualização.
- Seta em cada nota para levá-la ao Entrelinhas. A confirmação só aparece quando o documento foi mesmo aberto, e a nota continua aqui.
- Textos vindos do Entrelinhas têm limite de 1.200 caracteres. Acima dele, são recusados com um aviso, nunca cortados.
- Configurações e apresentação inicial redesenhadas.
- Cursor em bloco ou fino, à escolha.

## 0.1.2 - 2026-12-23

- Opção **Encerrar o aplicativo** no indicador da barra superior. O texto em edição é salvo antes, e as notas voltam quando o aplicativo é aberto de novo ou inicia com o sistema.
- O indicador só aparece com o aplicativo em execução.

## 0.1.1 - 2026-12-23

- Extensão detectada mesmo quando o serviço auxiliar do GNOME ainda não está em execução.
- Ativação pelo aplicativo em um clique, inclusive com as extensões desativadas no sistema, e atalho para encerrar a sessão quando o Wayland exige.
- Aviso na central quando as notas da área de trabalho estão abrindo em janelas.
- Apresentação inicial refeita, com prévia da nota e rolagem em janelas baixas.
- Configurações em janela própria, com as categorias ao lado.
- Lembrete e histórico em janelas próprias, inteiras em qualquer tamanho de central.
- Cores que o estilo escolhido não usa ficam desligadas, e o anel da cor escolhida não é mais cortado.
- Indicador da barra superior com a mesma largura dos demais, sem espaço vazio em volta do ícone.
- Ícone do aplicativo centralizado e ícones simbólicos preparados para qualquer tamanho.
- Título das notas ocupa a largura toda enquanto os controles estão ocultos, também na área de trabalho.
- Data do lembrete não é mais cortada pelos botões ocultos nas notas da área de trabalho.
- Títulos com serifa não perdem mais o topo das letras.
- Recolher uma nota não seleciona mais o título.
- Estilo Livre: sem sombra no painel de aparência e com cartão mais leve na central.
- A instalação local copia a extensão e deixa a ativação por conta do usuário.

## 0.1.0 - 2026-12-22

- Oito tipos de nota: texto, tarefas, lembrete, imagem, links, código, contagem regressiva e Markdown.
- Estilos Papel, Vidro, Livre e Terminal, com contraste calculado para cada cor.
- Extensão do GNOME Shell com notas sobre o papel de parede, atalhos globais e indicador.
- Notas em janelas, usadas também quando a extensão não está ativa.
- Central com pesquisa, etiquetas, filtros, seleção múltipla, arquivo e lixeira.
- Lembretes com repetição e adiamento.
- Histórico por nota, modelos, backup e restauração.
- Importação e exportação em TXT, Markdown e JSON.
- Notas vinculadas a arquivos e integração opcional com o Entrelinhas.
- Pacote `.deb` e instalação local, sem `sudo`.
