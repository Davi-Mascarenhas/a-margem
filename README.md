# À Margem

**Pequenas anotações para grandes ideias.**

Notas adesivas para a área de trabalho do GNOME. Ficam sobre o papel de parede, atrás das janelas, e esperam você voltar.

![Notas sobre a área de trabalho](docs/imagens/area-de-trabalho.png)

## O que faz

- Texto, listas de tarefas, lembretes, imagens, links, código, contagem regressiva e Markdown.
- Quatro estilos: Papel, Vidro, Livre e Terminal.
- Cor, fonte, tamanho e opacidade próprios em cada nota.
- Três lugares: na área de trabalho, em janela ou sempre visível.
- Central com pesquisa, etiquetas, filtros, favoritas, arquivo e lixeira.
- Histórico, modelos, backup, importação e exportação em TXT, Markdown e JSON.
- Tudo salvo no próprio computador. Sem conta, sem internet, sem telemetria.

![Central de notas](docs/imagens/central.png)

## Instalar

Requisitos: Python 3.12, GTK 4.16, Libadwaita 1.7 e PyGObject. A extensão foi validada no GNOME Shell 51.

Baixe o pacote em [Releases](https://github.com/Davi-Mascarenhas/a-margem/releases) e instale:

```sh
sudo apt install ./a-margem_0.1.2_all.deb
```

Ou, a partir do repositório, instale só para o seu usuário, sem `sudo`:

```sh
scripts/install-local.sh
scripts/install-local.sh --uninstall   # remove o programa e mantém as notas
```

Abra o À Margem e ative a extensão na apresentação inicial ou em **Configurações > Área de trabalho**. No Wayland, o GNOME só reconhece uma extensão nova depois de sair da sessão e entrar de novo; o próprio aplicativo oferece esse passo.

Sem a extensão, as notas abrem em janelas comuns.

Fechar a central mantém as notas ativas. Para sair de vez, use **Encerrar o aplicativo** no indicador da barra superior; as notas voltam na próxima abertura.

## Executar sem instalar

```sh
bin/a-margem
scripts/install-extension.sh   # opcional, só para o seu usuário
```

## Atalhos

| Atalho | Ação |
| --- | --- |
| Ctrl+Alt+N | Nota rápida, em qualquer lugar |
| Ctrl+Alt+V | Nota com o conteúdo copiado |
| Ctrl+Alt+H | Mostrar ou ocultar todas |
| Ctrl+Alt+M | Abrir a central |
| Ctrl+N, F, D | Nova nota, pesquisar, duplicar |
| Ctrl+Z, Ctrl+Shift+Z | Desfazer, refazer |
| Ctrl+, | Configurações |

Os quatro primeiros dependem da extensão e podem ser trocados nas configurações.

## Linha de comando

```sh
a-margem --new
a-margem ideia.md
echo 'uma ideia' | a-margem --import-stdin
```

## Seus dados

- Notas e imagens: `~/.local/share/a-margem`
- Configurações: `~/.config/a-margem`

Remover o programa não apaga nenhum dos dois.

## Entrelinhas

Quando uma nota pedir mais espaço, continue no [Entrelinhas](https://github.com/Davi-Mascarenhas/entrelinhas). A integração é opcional e está descrita em [docs/integracao-entrelinhas.md](docs/integracao-entrelinhas.md).

## Desenvolvimento

```sh
python3 -m unittest discover -s tests -v
```

Arquitetura e convenções em [AGENTS.md](AGENTS.md). Próximos passos em [ROADMAP.md](ROADMAP.md).

## Licença

[MIT](LICENSE)
