# Situação do projeto

Atualizado em 24 de dezembro de 2026, na versão 0.2.7.

## Implementado

- Persistência em SQLite, migrações, histórico e cópia automática diária.
- Oito tipos de nota e cinco estilos, na extensão e em janelas.
- Extensão: camada na área de trabalho, atalhos globais, indicador, vários monitores e espaços de trabalho.
- Seis atmosferas em toda a interface e nas notas da área de trabalho.
- Mural de cartões quase quadrados, que crescem com o texto, com edição no lugar, barra lateral, configurações e apresentação inicial.
- Lembretes, contagem regressiva, modelos, etiquetas, lixeira, backup, importação e exportação.
- Entrelinhas, do lado do À Margem: aparência sincronizada, envio de notas com confirmação e recebimento com limite de 1.200 caracteres.
- Atualização pela aba Sobre, só a pedido, com o pacote conferido antes de instalar.
- Pacote `.deb`, instalação local sem `sudo`, ícone, metadados AppStream e ativação por D-Bus.

## Pendente

- Conferir a sincronização e o envio de textos com o Entrelinhas 2.4.12, o primeiro a conhecer o contrato, ainda em prévia. O contrato está em `docs/integracao-entrelinhas.md`.
- Desfoque nas janelas do estilo Vidro. O GTK não oferece esse recurso no Wayland.
- Cantos arredondados no desfoque da extensão.
- Traduções. As mensagens já passam por `gettext`; faltam os catálogos.
- Validar outras versões do GNOME Shell antes de declará-las em `metadata.json`.
- Reordenar itens arrastando dentro da nota da área de trabalho. Hoje: Alt+↑ e Alt+↓, ou arrastar na janela.

## Problemas conhecidos

- O GNOME guarda a extensão na memória. Trocar a cópia do perfil pela do pacote, ou o contrário, durante a sessão deixa a extensão com erro até o próximo login. O aplicativo avisa e oferece encerrar a sessão.
- A atualização pela aba Sobre vale só para o pacote `.deb`, e a extensão nova só entra em uso no próximo login. O botão **Atualizar** da área de trabalho só renova a cópia da extensão no perfil do usuário.
- O pacote baixado é conferido pelo SHA-256 que o GitHub publica, e não por uma assinatura própria. Isso protege contra um arquivo trocado ou corrompido no caminho, mas não contra uma conta do GitHub invadida.
- Notas criadas nos primeiros instantes da sessão, antes de a dock ocupar seu espaço, podem ficar próximas demais. **Trazer notas para a tela** reorganiza.
- Se a gravação de uma nota da área de trabalho falhar, o texto fica guardado no aplicativo e é tentado de novo, mas o aviso só aparece quando a nota está aberta em janela.
- O arquivo vinculado que muda fora enquanto a nota está sendo editada desfaz o vínculo, para não sobrescrever o que está no disco.

## Decisões

- Um só processo guarda e escreve os dados. A extensão nunca acessa o banco.
- As notas ficam acima do papel de parede e dos ícones, mas abaixo das janelas. Dentro do grupo do papel de parede, a extensão de ícones do Ubuntu receberia os cliques.
- Sem Flatpak por enquanto: a extensão precisa ser instalada no sistema ou no perfil.
- Lembretes usam o relógio do sistema (`timerfd`), que acorda corretamente depois de suspender.

## Testes

Feitos na 0.2.7, em um GNOME Shell 51 isolado, sem tela física, com perfil temporário e desenho por software:

- Fundo do mural comparado, ponto a ponto, com o CSS do Entrelinhas nas seis atmosferas.
- Cor das notas criadas por Ctrl+Alt+N, menu do indicador, texto copiado, botão e menu do mural, e de novo a primeira cor com notas só na lixeira.

Feitos na 0.2.6, em um GNOME Shell 51 isolado, sem tela física, com perfil temporário e desenho por software:

- Cartões vazios, curtos, longos, com 1.200 caracteres e acima disso, na prévia e em edição, em larguras de 420, 720, 1080 e 1800 px.
- Clique, menu, roda, setas, Enter e Esc no mural, com mouse e teclado.
- Mural com 300 e 1.000 notas.

Feitos na 0.2.5, em um GNOME Shell 51 isolado, sem tela física, com perfil temporário e desenho por software:

- Edição no mural e na área de trabalho com mouse e teclado, com o texto passando de um lado para o outro e a nota sempre atrás da janela.
- Nota rápida com o lugar livre e coberto por uma janela maximizada.
- Todos os tipos de nota em edição no cartão; modo de lista; larguras de 420, 720 e 1080 px; mural com 300 notas.
- Posição e tamanho das cores do menu da nota medidos com o ponteiro sobre cada uma.
- Caixas de atualização com um servidor local e instalação simulada.

Feitos na 0.2.4, em um GNOME Shell 51 isolado, sem tela física, com perfil temporário e desenho por software:

- Clique no mural em notas abertas, fechadas, recolhidas, ocultas, na lixeira e em outro espaço de trabalho, digitando logo depois.
- Atualização com um servidor local no lugar do GitHub e a instalação simulada: versão estável, pré-release, cancelamento da senha, erros e arquivo adulterado; reinício do aplicativo com o texto recém-digitado salvo.
- Consulta e download reais da versão publicada, sem instalar.

Feitos na 0.2.0, em um GNOME Shell 51 isolado, sem tela física, com perfil temporário e desenho por software:

- Mural, configurações, apresentação e notas da extensão nas seis atmosferas; mural, configurações e apresentação também em janela estreita.
- Contraste de 4,5:1 calculado para os textos de cada atmosfera, inclusive no ponto mais claro do mural.
- Barra lateral, pesquisa e configurações percorridas só com o teclado.
- Envio ao Entrelinhas verdadeiro, em perfil temporário, com ele fechado e aberto, e falha simulada na extensão.
- Linha de comando e D-Bus com 1.200 e 1.201 caracteres, emojis, CRLF e UTF-8 inválido.
- Atualização de um perfil da 0.1.2, com as notas idênticas.
- Mural com 300 notas: abertura, rolagem até o fim e troca de atmosfera sem demora perceptível.
- Arquivo de sincronização ausente, inválido, de versão futura e disputado por outro processo.

Feitos nas versões 0.1, em 22 e 23 de dezembro de 2026, em um GNOME Shell 51 isolado, sem tela física e com perfil temporário:

- Testes automatizados de dados, D-Bus, extensão e interface.
- Criar, editar, mover, redimensionar, recolher e excluir notas na área de trabalho.
- Encerramento forçado do aplicativo e recuperação das notas no lugar.
- Extensão desligada e religada com o aplicativo aberto.
- Bloqueio e desbloqueio da tela, inclusive com o aplicativo iniciado durante o bloqueio.
- Ativação da extensão sem o serviço auxiliar em execução, com ela ausente da sessão, desligada e com todas as extensões desativadas.
- Apresentação, seis seções das configurações e diálogos, em tamanho padrão e mínimo.
- Dois monitores virtuais e dois espaços de trabalho.
- Temas claro e escuro, central em janela estreita e com 300 notas.
- Lembrete com notificação, linha de comando e arquivo vinculado.
- Entrelinhas representado por um executável de teste.
- Indicador medido na barra superior: 36 × 32 px, igual aos demais; antes, 60 × 32 px.
- Encerrar pelo indicador logo depois de digitar e voltar pela abertura manual, pelo início automático e pelo atalho global, sem perder texto nem notas.
- Conteúdo do `.deb` extraído e executado sem instalação.
- Instalação local, atualização e remoção, com as notas preservadas.

Medidas na 0.1, nesse ambiente; ainda não foram refeitas na 0.2.0:

| Medida | 8 notas | 300 notas |
| --- | --- | --- |
| Serviço pronto | 0,23 s | 0,22 s |
| Notas na tela | 0,25 s | 0,25 s |
| Partida até a central aberta | 0,57 s | 0,97 s |
| Memória em segundo plano (PSS) | 28 MB | 29 MB |
| Memória com a central (PSS) | 80 MB | 103 MB |

A RSS correspondente é maior (70 MB em segundo plano e cerca de 216 a 239 MB com a central), porque conta bibliotecas compartilhadas com o sistema.

Ainda por fazer:

- Primeira ativação da extensão em uma sessão real, com novo login pelo botão **Encerrar sessão…**.
- Uso prolongado em uma sessão real, com suspensão e troca física de monitores.
- Instalação do `.deb` pelo gerenciador de pacotes.
- Sincronização com um Entrelinhas que já conheça o contrato.
- Edição simultânea de uma nota vinculada com o Entrelinhas verdadeiro.
- Leitor de tela.
- Instalação de uma atualização real pela aba Sobre.

## Próximos passos

1. Usar no dia a dia por algumas semanas e corrigir o que aparecer.
2. Validar a instalação do `.deb` e a extensão em uma sessão real.
3. Conferir a integração com o Entrelinhas 2.4.12.
