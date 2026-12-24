# Guia de desenvolvimento

Arquitetura, comandos e convenções do À Margem. A situação atual e os próximos passos ficam em [ROADMAP.md](../ROADMAP.md).

## Contexto

À Margem é um aplicativo de notas adesivas para o GNOME, de Davi Mascarenhas. O nome visível é sempre **À Margem**; o técnico é `a-margem` e o identificador é `io.github.bitdevy.amargem`. É irmão do Entrelinhas, um editor de textos.

## Filosofia

- A nota é o centro. Controles só aparecem quando são necessários.
- Tudo é local. Sem conta nem telemetria. A rede só é usada em `updates.py`, e só depois de um clique em **Procurar atualização**.
- Nenhum texto do usuário pode se perder.
- Nenhum botão sem função e nenhuma promessa que o Wayland não permita cumprir.
- Não virar uma plataforma genérica de widgets.

## Tecnologias

Python 3.12+, PyGObject, GTK 4.16+, Libadwaita 1.7+, SQLite e uma extensão ESM para o GNOME Shell 51. Sem dependências de terceiros no Python.

## Arquitetura

```text
extensão (GNOME Shell) ── D-Bus ── service.py ─┐
janelas GTK (amargem/ui) ──────────────────────┴─ notebook.py ─ storage.py ─ SQLite
```

- `notebook.py` é o único ponto de escrita. Interface e D-Bus passam por ele e reagem aos seus sinais.
- `edit()` agenda a gravação da digitação (400 ms); `update()` grava na hora.
- A extensão desenha e recebe eventos, sem acessar o banco. Ela se registra com `RegisterShell`; se sumir, o aplicativo abre as notas em janelas.
- O indicador acompanha o processo: some quando o aplicativo é encerrado e volta quando ele inicia.
- `palette.appearance()` calcula as cores das notas usadas nos dois lados; `atmosphere.py` guarda as seis atmosferas da interface.
- Clicar em uma nota no mural abre o `InlineEditor` (`ui/inline_editor.py`) no próprio cartão ou linha, com os mesmos editores da janela de nota. Tudo passa pelo `notebook`, e por isso a extensão e o mural se acompanham. Durante a edição, a ordem do mural fica parada e nenhum cartão troca de coluna.
- O `Mural` (`ui/mural.py`) distribui os cartões, porque a `GtkGridView` só tem colunas iguais. Ele mede todas as notas com um cartão modelo, mas só cria os cartões perto do trecho visível.
- A extensão nunca tira uma nota da camada da área de trabalho. Se uma nota recém-criada estiver coberta ou oculta, ela chama `EditNote`: o aplicativo abre o cartão, devolve o caminho da janela e a extensão a traz para a frente.
- `updates.py` consulta as versões do GitHub, baixa, confere (SHA-256 publicado, nome e versão do pacote) e instala com `pkexec apt-get`. Segue as regras do Entrelinhas: permissão a cada consulta, estável antes de prévia, só HTTPS e uma operação por vez. Depois de instalar, o processo salva tudo e se substitui pela versão nova.
- `sync.py` lê e escreve o arquivo de preferências em comum com o Entrelinhas. Só mudanças feitas pelo usuário deste lado são gravadas.

## Estrutura

| Caminho | Conteúdo |
| --- | --- |
| `amargem/app.py` | Ciclo de vida, linha de comando, janelas e notificações |
| `amargem/models.py` | Nota, validação e modelos prontos |
| `amargem/storage.py`, `migrations.py` | Banco, histórico e migrações |
| `amargem/reminders.py`, `linked.py`, `images.py` | Lembretes, arquivos vinculados e imagens |
| `amargem/exchange.py` | Importação, exportação e backup |
| `amargem/atmosphere.py`, `palette.py` | Atmosferas, cores e contraste |
| `amargem/sync.py` | Aparência sincronizada com o Entrelinhas |
| `amargem/entrelinhas.py` | Detecção, leitura das preferências e envio ao Entrelinhas |
| `amargem/updates.py`, `ui/update_control.py` | Atualização a pedido e seus controles na aba Sobre |
| `amargem/shell.py` | Estado, instalação e atalhos da extensão |
| `amargem/ui/` | Mural, janela de nota, diálogos, configurações e botão de envio |
| `extension/` | Extensão do GNOME Shell |
| `data/` | Ícones, `.desktop`, AppStream e serviços D-Bus |
| `scripts/` | Instalação local, extensão e pacote |
| `tests/` | Testes automatizados |

## Comandos

```sh
bin/a-margem                                # executar
python3 -m unittest discover -s tests -v    # testar
scripts/install-extension.sh                # extensão, só no usuário atual (--no-enable só copia)
scripts/install-local.sh                    # aplicativo e extensão, sem sudo (--uninstall remove)
scripts/build-deb.sh                        # pacote em dist/
```

Para experimentar sem tocar em notas reais, use um perfil temporário:

```sh
P=$(mktemp -d); XDG_DATA_HOME=$P/data XDG_CONFIG_HOME=$P/config dbus-run-session bin/a-margem
```

O `dbus-run-session` vem no pacote `dbus-daemon`.

Os testes de interface precisam de um monitor, mas não abrem janelas. A extensão pode ser testada em outra sessão com `gnome-shell --headless` ou `gnome-shell --devkit`, sempre com `dbus-run-session` e perfil temporário.

## Direção artística

- A mesma identidade do Entrelinhas: seis atmosferas, com as cores de lá em `atmosphere.py`. Nada de cor fixa na interface; use as variáveis de `ui/looks.py`.
- A tela inicial é o mural. Pesquisa, filtros, etiquetas e configurações ficam na barra lateral, fechada por padrão, que desliza por cima sem mover as notas e vai do topo ao rodapé da janela.
- A barra de título leva só o nome e os controles da janela, na posição que o GNOME definir. Os botões do mural ficam na faixa abaixo dela; com a barra lateral aberta, o botão de recolher passa para o cabeçalho dela, e o foco do teclado vai junto.
- As configurações são a mesma caixa do Entrelinhas: fixa sobre a janela desfocada, sem animação ao abrir ou fechar, com as medidas de lá em `ui/style.css` e as peças em `ui/setting_rows.py`.
- O arco-íris no canto do mural é só do tema Pride (`ui/pride.py`). Fica atrás das notas, não recebe cliques e quase some quando uma nota ocupa o canto.
- Os cartões do mural são quase quadrados: a altura padrão é 92% da largura, porque um quadrado exato com pouco texto parece alto. Com mais texto, o cartão cresce para baixo e depois para duas colunas, até 400 px de altura (`ui/mural.py`). O que passa disso termina em reticências na prévia e rola na edição.
- Notas novas usam o estilo Papel. A primeira é amarela e as seguintes variam na paleta, sem repetir a cor da anterior (`Notebook._new_color`). “Primeira” é a criada quando não há outra fora da lixeira. Uma nota existente só muda de aparência a pedido do usuário.
- Títulos e frases de abertura com serifa; o resto com a fonte do sistema.
- Botão de envio: só a seta em repouso; nome e cor de destaque no ponteiro e no foco de teclado. Sucesso só depois de confirmado.
- Ícones simbólicos do GNOME. Nunca emojis como ícones.
- Animações entre 100 e 200 ms, desligáveis.
- Contraste mínimo de 4,5:1 nos textos das notas e da interface, garantido em `palette.py` e `atmosphere.py`.
- O fundo do mural é liso, com o `bg` da atmosfera, igual ao da janela do Entrelinhas. Sem degradês. Evitar excesso de bordas, cartões dentro de cartões e textos enormes.

## Regras de desenvolvimento

- Código em inglês, comentários e textos em português brasileiro. Comentários explicam o porquê.
- Textos visíveis passam por `_()` ou `ngettext()`.
- Validação de dados fica em `models.py`, não na interface.
- Nunca registrar conteúdo de notas em logs.
- Testes de atualização usam um servidor local e comandos falsos. Nunca crie uma versão no GitHub para testar.
- Mudança no banco exige nova migração; migrações publicadas não mudam.
- Testes usam `ProfileTestCase`, que isola os diretórios XDG. Nunca use o perfil real.
- Atualize `ROADMAP.md` e `CHANGELOG.md` junto com o comportamento.

## Commits

- Pequenos e frequentes: um por funcionalidade, correção ou ajuste concluído.
- Uma linha, em português brasileiro, toda em minúsculas, com 2 a 6 palavras.
- Use `add` para adições. Exemplos: `add notas`, `corrige inicializacao`, `atualiza readme`.
- Sem ponto final, emojis, prefixos como `feat:` ou corpo de mensagem.
- Sem push forçado e sem reescrever histórico publicado.

## Versões

Versionamento semântico. O número fica em `amargem/__init__.py` e se repete em `metadata.json`, no AppStream e no `CHANGELOG.md`. A atualização pelo aplicativo depende da tag `vX.Y.Z` e do arquivo `a-margem_X.Y.Z_all.deb` na versão publicada; uma prévia (`-rc.1`) precisa estar marcada como pré-release. Só avance quando houver o que publicar, e só chame de estável o que foi validado em uso real.

## GNOME e Wayland

- Um aplicativo comum não escolhe a própria posição, não fica acima dos outros nem registra atalhos globais no Wayland. Isso é papel da extensão.
- Uma extensão nova só é reconhecida em uma nova sessão. Código alterado também exige sair e entrar.
- Trocar a cópia da extensão (perfil ou pacote) durante a sessão a deixa em `ERROR`, estado do qual o Shell não sai sem um novo login. `shell.outdated()` reconhece o caso.
- A camada das notas fica em `global.window_group`, logo acima do papel de parede e da janela de ícones do Ubuntu (DING). No grupo do papel de parede, o DING receberia os cliques.
- Posições são relativas ao monitor e guardam o conector. Se o monitor sumir, a nota aparece em outro sem perder a posição original.
- O desfoque do Shell é retangular; por isso, o estilo Vidro tem cantos quase retos. Janelas GTK são translúcidas, sem desfoque.
- Tudo o que `enable()` cria precisa ser desfeito em `disable()`.
- O Shell desliga as extensões ao bloquear a tela. O aplicativo escuta `org.gnome.Shell.ScreenShield` e só recorre às janelas se a extensão não voltar depois do desbloqueio.
- `org.gnome.Shell.Extensions` é um serviço auxiliar iniciado sob demanda. Consulte primeiro `/org/gnome/Shell`, do próprio Shell, que está sempre no ar.
- Diálogos embutidos encolhem com a central. Conteúdo maior usa `AuxiliaryWindow`, em `ui/modal.py`; perguntas da atualização usam `AskDialog`, no mesmo arquivo, igual às do Entrelinhas; os outros alertas curtos continuam nativos. As configurações são a exceção: ficam embutidas e se adaptam à menor largura da central.
- Com um diálogo embutido aberto, os atalhos da janela não chegam a ela e fechar a janela fecha só o diálogo.
- Para soltar o que uma janela conectou, use `unrealize`: `destroy` só chega quando mais nada a referencia.
- No CSS do Shell, a borda soma à largura do componente. Um realce no ponteiro muda só cores, nunca medidas.
- No Wayland, uma janela não se ergue sozinha, nem com licença criada pela extensão; quem a ativa é o Shell, com `Main.activateWindow`.
- `GtkViewport` encolhe áreas de rolagem internas até o mínimo; as páginas das configurações usam `NATURAL`.
- Declare em `metadata.json` só as versões do Shell testadas.

## Entrelinhas

Integração opcional. O contrato (arquivo `sync.json`, contagem dos 1.200 caracteres, comandos e códigos de erro) está em [integracao-entrelinhas.md](integracao-entrelinhas.md); mudanças nele precisam continuar legíveis para a versão anterior. Este projeto não altera o repositório nem os dados do Entrelinhas.

## Decisões

- Python e GTK pela integração nativa e pelo baixo custo em segundo plano.
- Um processo só, mantido por `Gio.Application`, para interface, lembretes e D-Bus.
- SQLite com WAL e gravação síncrona: a segurança do texto vale os poucos milissegundos.
- Histórico próprio por nota, igual na extensão e nas janelas; o desfazer do GTK fica desligado.
- Pacote `.deb` em vez de Flatpak, por causa da extensão.
- Na instalação local, o código fica em `~/.local/lib/a-margem`, separado das notas em `~/.local/share/a-margem`.
