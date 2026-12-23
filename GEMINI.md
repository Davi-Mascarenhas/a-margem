# Guia de desenvolvimento do À Margem

Ponto de partida para continuar o projeto. `GEMINI.md` tem o mesmo conteúdo; altere os dois juntos (há um teste para isso). A situação atual fica em `ROADMAP.md`.

## Contexto

À Margem é um aplicativo de notas adesivas para o GNOME, de Davi Mascarenhas. O nome visível é sempre **À Margem**; o técnico é `a-margem` e o identificador é `io.github.bitdevy.amargem`. É irmão do Entrelinhas, um editor de textos.

## Filosofia

- A nota é o centro. Controles só aparecem quando são necessários.
- Tudo é local. Sem conta, rede ou telemetria.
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
- `palette.appearance()` calcula as cores usadas nos dois lados.

## Estrutura

| Caminho | Conteúdo |
| --- | --- |
| `amargem/app.py` | Ciclo de vida, linha de comando, janelas e notificações |
| `amargem/models.py` | Nota, validação e modelos prontos |
| `amargem/storage.py`, `migrations.py` | Banco, histórico e migrações |
| `amargem/reminders.py`, `linked.py`, `images.py` | Lembretes, arquivos vinculados e imagens |
| `amargem/exchange.py` | Importação, exportação e backup |
| `amargem/entrelinhas.py` | Integração com o Entrelinhas |
| `amargem/shell.py` | Estado, instalação e atalhos da extensão |
| `amargem/ui/` | Central, janela de nota, diálogos e configurações |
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

- Papelaria contemporânea e design editorial: superfícies neutras, tons pastéis e verde-sálvia.
- Títulos da interface com serifa; o resto com a fonte do sistema.
- Ícones simbólicos do GNOME. Nunca emojis como ícones.
- Animações entre 100 e 200 ms, desligáveis.
- Contraste mínimo de 4,5:1 no texto das notas, garantido em `palette.py`.
- Evitar gradientes, excesso de bordas, cartões dentro de cartões e textos enormes.

## Regras de desenvolvimento

- Código em inglês, comentários e textos em português brasileiro. Comentários explicam o porquê.
- Textos visíveis passam por `_()` ou `ngettext()`.
- Validação de dados fica em `models.py`, não na interface.
- Nunca registrar conteúdo de notas em logs.
- Mudança no banco exige nova migração; migrações publicadas não mudam.
- Testes usam `ProfileTestCase`, que isola os diretórios XDG. Nunca use o perfil real.
- Atualize `ROADMAP.md` e `CHANGELOG.md` junto com o comportamento.

## Commits

- Pequenos e frequentes: um por funcionalidade, correção ou ajuste concluído.
- Uma linha, em português brasileiro, toda em minúsculas, com 2 a 6 palavras.
- Use `add` para adições. Exemplos: `add notas`, `corrige inicializacao`, `atualiza readme`.
- Sem ponto final, emojis, prefixos como `feat:` ou corpo de mensagem.
- Autoria exclusiva do desenvolvedor, sem coautores nem assinaturas de ferramentas. O mesmo vale para PRs, código e documentação.
- Sem push forçado e sem reescrever histórico publicado.

## Versões

Versionamento semântico. O número fica em `amargem/__init__.py` e se repete em `metadata.json`, no AppStream e no `CHANGELOG.md`. Só avance quando houver o que publicar, e só chame de estável o que foi validado em uso real.

## GNOME e Wayland

- Um aplicativo comum não escolhe a própria posição, não fica acima dos outros nem registra atalhos globais no Wayland. Isso é papel da extensão.
- Uma extensão nova só é reconhecida em uma nova sessão. Código alterado também exige sair e entrar.
- A camada das notas fica em `global.window_group`, logo acima do papel de parede e da janela de ícones do Ubuntu (DING). No grupo do papel de parede, o DING receberia os cliques.
- Posições são relativas ao monitor e guardam o conector. Se o monitor sumir, a nota aparece em outro sem perder a posição original.
- O desfoque do Shell é retangular; por isso, o estilo Vidro tem cantos quase retos. Janelas GTK são translúcidas, sem desfoque.
- Tudo o que `enable()` cria precisa ser desfeito em `disable()`.
- O Shell desliga as extensões ao bloquear a tela. O aplicativo escuta `org.gnome.Shell.ScreenShield` e só recorre às janelas se a extensão não voltar depois do desbloqueio.
- `org.gnome.Shell.Extensions` é um serviço auxiliar iniciado sob demanda. Consulte primeiro `/org/gnome/Shell`, do próprio Shell, que está sempre no ar.
- Diálogos embutidos encolhem com a central. Conteúdo maior usa `AuxiliaryWindow`, em `ui/modal.py`; alertas curtos continuam nativos.
- Declare em `metadata.json` só as versões do Shell testadas.

## Entrelinhas

Integração opcional, descrita em `docs/integracao-entrelinhas.md`. O repositório e os dados do Entrelinhas são somente leitura para este projeto; qualquer mudança lá precisa de autorização do desenvolvedor.

## Decisões

- Python e GTK pela integração nativa e pelo baixo custo em segundo plano.
- Um processo só, mantido por `Gio.Application`, para interface, lembretes e D-Bus.
- SQLite com WAL e gravação síncrona: a segurança do texto vale os poucos milissegundos.
- Histórico próprio por nota, igual na extensão e nas janelas; o desfazer do GTK fica desligado.
- Pacote `.deb` em vez de Flatpak, por causa da extensão.
- Na instalação local, o código fica em `~/.local/lib/a-margem`, separado das notas em `~/.local/share/a-margem`.

## Limitações e andamento

Limitações, pendências e testes feitos ou por fazer estão em `ROADMAP.md`.
