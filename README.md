# À Margem

**Pequenas anotações para grandes ideias.**

Notas adesivas para a área de trabalho do GNOME. Ficam sobre o papel de parede, atrás das janelas, e esperam você voltar.

[**Baixar a versão mais recente**](https://github.com/Davi-Mascarenhas/a-margem/releases/latest) · [Novidades](CHANGELOG.md)

![Notas sobre a área de trabalho](docs/imagens/area-de-trabalho.png)

## O que faz

- Texto, listas de tarefas, lembretes, imagens, links, código, contagem regressiva e Markdown.
- Um mural com todas as notas, em cartões que crescem com o texto e podem ser editados ali mesmo.
- Pesquisa, filtros, etiquetas, arquivo e lixeira na barra lateral, que só aparece quando você chama.
- Seis atmosferas para o aplicativo inteiro: Claro, Escuro, Sépia Noturno, Carmim, Pride e Maré.
- Cinco estilos de nota: Papel, Atmosfera, Vidro, Livre e Terminal, com cor, fonte, tamanho e opacidade próprios.
- Três lugares: na área de trabalho, em janela ou sempre visível.
- Histórico, modelos, backup, importação e exportação em TXT, Markdown e JSON.
- Tudo salvo no próprio computador. Sem conta e sem telemetria.

![Mural de notas](docs/imagens/central.png)

![Barra lateral aberta, em Sépia Noturno](docs/imagens/central-escura.png)

## Instalar

Requisitos: Python 3.12, GTK 4.16, Libadwaita 1.7 e PyGObject. A extensão foi validada no GNOME Shell 51.

Baixe o arquivo `.deb` da [versão mais recente](https://github.com/Davi-Mascarenhas/a-margem/releases/latest) e, na pasta dele, execute:

```sh
sudo apt install ./a-margem_0.2.7_all.deb
```

Ou, a partir do repositório, instale só para o seu usuário, sem `sudo`:

```sh
scripts/install-local.sh
scripts/install-local.sh --uninstall   # remove o programa e mantém as notas
```

Abra o À Margem e ative a extensão na apresentação inicial ou em **Configurações > Área de trabalho**. No Wayland, o GNOME só reconhece uma extensão nova depois de sair da sessão e entrar de novo; o próprio aplicativo oferece esse passo.

Sem a extensão, as notas abrem em janelas comuns.

Fechar a central mantém as notas ativas. Para sair de vez, use **Encerrar o aplicativo** no indicador da barra superior; as notas voltam na próxima abertura.

## Criar e editar

Crie uma nota pelo botão **+** do mural, pelo indicador da barra superior ou com Ctrl+Alt+N, em qualquer lugar. A primeira é amarela; as seguintes recebem uma cor da paleta, sempre diferente da anterior. Para mudar uma nota, use o menu dela. Para que todas nasçam com a mesma cor, desligue **Variar as cores** em **Configurações > Notas & Fonte**.

Clicar em uma nota no mural abre a edição no próprio cartão. Ele cresce com o texto até um limite; depois disso, o conteúdo rola. O que você escreve aparece na nota da área de trabalho, e o que muda lá aparece no cartão. **Esc**, o botão de concluir ou um clique fora encerram a edição; o texto é salvo enquanto você digita.

![Nota em edição no mural](docs/imagens/edicao.png)

As notas da área de trabalho ficam sempre atrás das janelas. Para escrever nelas, clique direto na nota. Se uma nota rápida nascer atrás de uma janela, a escrita continua no mural.

A edição no mural funciona também com as notas ocultas e sem a extensão. Notas na lixeira ou arquivadas precisam ser restauradas antes.

## Atualizar

O À Margem nunca procura atualizações sozinho. Em **Configurações > Sobre**, use **Procurar atualização**:

1. Ele pede permissão para consultar as versões publicadas no GitHub.
2. Se houver uma mais nova, mostra o que mudou e só baixa se você confirmar.
3. O pacote é conferido, e o sistema pede sua senha para instalar.
4. O aplicativo salva tudo e reabre. A extensão nova vale a partir do próximo login.

**Esse é o único acesso à internet do aplicativo.** Ao instalar, o `apt` pode baixar alguma dependência que falte. Pré-releases vêm com aviso e precisam de uma confirmação a mais.

A instalação pelo próprio aplicativo vale para o pacote `.deb`. Na instalação local, atualize o repositório e rode `scripts/install-local.sh` de novo.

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

O À Margem é irmão do [Entrelinhas](https://github.com/Davi-Mascarenhas/entrelinhas), um editor de textos. Com os dois instalados, você pode:

- **Levar uma nota para lá.** A seta no canto abre uma cópia no Entrelinhas, e a nota continua aqui.
- **Usar a mesma aparência.** Tema, fonte, tamanho e cursor passam de um para o outro.
- **Trazer um texto para cá.** Trechos de até 1.200 caracteres viram notas; os maiores são recusados com um aviso, nunca cortados.

Levar notas já funciona com o Entrelinhas atual. Trazer textos e acompanhar a aparência nos dois sentidos pede o Entrelinhas 2.4.12 ou mais recente.

Tudo é opcional, acontece no próprio computador e fica em **Configurações > Entrelinhas**. Os detalhes estão em [docs/integracao-entrelinhas.md](docs/integracao-entrelinhas.md).

## Desenvolvimento

```sh
python3 -m unittest discover -s tests -v
```

Arquitetura e convenções em [docs/desenvolvimento.md](docs/desenvolvimento.md). Próximos passos em [ROADMAP.md](ROADMAP.md).

## Licença

[MIT](LICENSE)
