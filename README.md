# À Margem

**Pequenas anotações para grandes ideias.**

Notas adesivas para a área de trabalho do GNOME. Ficam sobre o papel de parede, atrás das janelas, e esperam você voltar.

![Notas sobre a área de trabalho](docs/imagens/area-de-trabalho.png)

## O que faz

- Texto, listas de tarefas, lembretes, imagens, links, código, contagem regressiva e Markdown.
- Cinco estilos: Atmosfera, Papel, Vidro, Livre e Terminal.
- Seis atmosferas para o aplicativo inteiro: Claro, Escuro, Sépia Noturno, Carmim, Pride e Maré.
- Cor, fonte, tamanho e opacidade próprios em cada nota.
- Três lugares: na área de trabalho, em janela ou sempre visível.
- Mural de cartões quase quadrados, que crescem com o texto e são editáveis no lugar; pesquisa, etiquetas, filtros, arquivo e lixeira ficam na barra lateral.
- Histórico, modelos, backup, importação e exportação em TXT, Markdown e JSON.
- Tudo salvo no próprio computador. Sem conta e sem telemetria. O único acesso à internet é procurar atualizações, e só quando você pede.

![Mural de notas](docs/imagens/central.png)

![Barra lateral aberta, em Sépia Noturno](docs/imagens/central-escura.png)

## Instalar

Requisitos: Python 3.12, GTK 4.16, Libadwaita 1.7 e PyGObject. A extensão foi validada no GNOME Shell 51.

Baixe o pacote em [Releases](https://github.com/Davi-Mascarenhas/a-margem/releases) e instale:

```sh
sudo apt install ./a-margem_0.2.6_all.deb
```

Ou, a partir do repositório, instale só para o seu usuário, sem `sudo`:

```sh
scripts/install-local.sh
scripts/install-local.sh --uninstall   # remove o programa e mantém as notas
```

Abra o À Margem e ative a extensão na apresentação inicial ou em **Configurações > Área de trabalho**. No Wayland, o GNOME só reconhece uma extensão nova depois de sair da sessão e entrar de novo; o próprio aplicativo oferece esse passo.

Sem a extensão, as notas abrem em janelas comuns.

Fechar a central mantém as notas ativas. Para sair de vez, use **Encerrar o aplicativo** no indicador da barra superior; as notas voltam na próxima abertura.

## Atualizar

Em **Configurações > Sobre**, use **Procurar atualização**. O À Margem nunca procura sozinho: pergunta antes de consultar as versões publicadas no GitHub, mostra o que mudou e só baixa se você confirmar. O pacote é conferido antes de o sistema pedir sua senha para instalar; se faltar alguma dependência, o `apt` pode baixá-la. Depois, o aplicativo salva tudo e reabre. Pré-releases vêm com aviso e precisam de uma confirmação a mais.

A instalação pelo próprio aplicativo vale para o pacote `.deb`. Na instalação local, atualize o repositório e rode `scripts/install-local.sh` de novo.

## Editar uma nota pelo mural

Clicar em uma nota no mural abre a edição ali mesmo, no próprio cartão, que cresce com o texto até um limite; depois disso, o conteúdo rola. O que você escreve aparece na nota da área de trabalho, e o que muda lá aparece no cartão. **Esc**, o botão de concluir ou um clique fora encerram a edição; o texto é salvo enquanto você digita.

As notas da área de trabalho ficam sempre atrás das janelas. Para escrever nelas, clique direto na nota. Se a nota rápida (Ctrl+Alt+N) nascer atrás de uma janela, a escrita continua no mural.

Funciona também com as notas ocultas e sem a extensão. Notas na lixeira ou arquivadas precisam ser restauradas antes.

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
| F9 | Abrir ou fechar a barra lateral |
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

Quando uma nota pedir mais espaço, a seta no canto a leva ao [Entrelinhas](https://github.com/Davi-Mascarenhas/entrelinhas), e a nota continua aqui. Também dá para usar a mesma aparência nos dois. Tudo é opcional, fica em **Configurações > Entrelinhas** e está descrito em [docs/integracao-entrelinhas.md](docs/integracao-entrelinhas.md).

## Desenvolvimento

```sh
python3 -m unittest discover -s tests -v
```

Arquitetura e convenções em [docs/desenvolvimento.md](docs/desenvolvimento.md). Próximos passos em [ROADMAP.md](ROADMAP.md).

## Licença

[MIT](LICENSE)
