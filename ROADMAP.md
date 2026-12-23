# Situação do projeto

Atualizado em 23 de dezembro de 2026, na versão 0.1.2, em desenvolvimento.

## Implementado

- Persistência em SQLite, migrações, histórico e cópia automática diária.
- Oito tipos de nota e quatro estilos, na extensão e em janelas.
- Extensão: camada na área de trabalho, atalhos globais, indicador, vários monitores e espaços de trabalho.
- Central, configurações e apresentação inicial.
- Lembretes, contagem regressiva, modelos, etiquetas, lixeira, backup, importação e exportação.
- Integração com o Entrelinhas do lado do À Margem.
- Pacote `.deb`, instalação local sem `sudo`, ícone, metadados AppStream e ativação por D-Bus.

## Pendente

- Enviar um trecho direto do Entrelinhas. Exige uma mudança lá; o contrato está em `docs/integracao-entrelinhas.md`.
- Desfoque nas janelas do estilo Vidro. O GTK não oferece esse recurso no Wayland.
- Cantos arredondados no desfoque da extensão.
- Traduções. As mensagens já passam por `gettext`; faltam os catálogos.
- Validar outras versões do GNOME Shell antes de declará-las em `metadata.json`.
- Reordenar itens arrastando dentro da nota da área de trabalho. Hoje: Alt+↑ e Alt+↓, ou arrastar na janela.

## Problemas conhecidos

- Notas criadas nos primeiros instantes da sessão, antes de a dock ocupar seu espaço, podem ficar próximas demais. **Trazer notas para a tela** reorganiza.
- Se a gravação de uma nota da área de trabalho falhar, o texto fica guardado no aplicativo e é tentado de novo, mas o aviso só aparece quando a nota está aberta em janela.
- O arquivo vinculado que muda fora enquanto a nota está sendo editada desfaz o vínculo, para não sobrescrever o que está no disco.

## Decisões

- Um só processo guarda e escreve os dados. A extensão nunca acessa o banco.
- As notas ficam acima do papel de parede e dos ícones, mas abaixo das janelas. Dentro do grupo do papel de parede, a extensão de ícones do Ubuntu receberia os cliques.
- Sem Flatpak por enquanto: a extensão precisa ser instalada no sistema ou no perfil.
- Lembretes usam o relógio do sistema (`timerfd`), que acorda corretamente depois de suspender.

## Testes

Feitos em 22 e 23 de dezembro de 2026, em um GNOME Shell 51 isolado, sem tela física e com perfil temporário:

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

Medidas nesse ambiente:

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
- Edição simultânea com o Entrelinhas verdadeiro.
- Leitor de tela.

## Próximos passos

1. Usar no dia a dia por algumas semanas e corrigir o que aparecer.
2. Validar a instalação do `.deb` e a extensão em uma sessão real.
3. Combinar com o Entrelinhas o envio de trechos.
