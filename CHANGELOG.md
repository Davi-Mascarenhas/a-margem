# Histórico de versões

O projeto segue o [versionamento semântico](https://semver.org/lang/pt-BR/).

## 0.1.2 (em desenvolvimento)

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
