# Integração com o Entrelinhas

Os dois aplicativos funcionam sozinhos. Quando o Entrelinhas está instalado, o À Margem oferece mais opções; quando não está, elas não aparecem.

## Detecção

`amargem/entrelinhas.py` procura um executável real, nesta ordem:

1. `~/.local/share/entrelinhas/bin/entrelinhas`, da instalação local.
2. `entrelinhas` no `PATH`.
3. O comando de `entrelinhas.desktop` nos diretórios XDG.

Um atalho sem executável não conta como instalação.

## Do À Margem para o Entrelinhas

**Continuar no Entrelinhas**, no menu da nota, faz três coisas:

1. Cria um documento Markdown em `~/.local/share/a-margem/documentos`.
2. Vincula a nota de texto, Markdown ou código a esse arquivo.
3. Abre o arquivo no Entrelinhas.

O que for salvo em um lado aparece no outro. Se o arquivo mudar fora durante uma edição na nota, o vínculo é desfeito e nada é sobrescrito. Listas, links, contagens e imagens geram apenas uma cópia do conteúdo.

**Importar aparência**, em Configurações > Integrações, lê tema, fonte e tamanho depois de uma confirmação. A leitura é feita em modo somente leitura, e documentos e projetos não são consultados.

## Do Entrelinhas para o À Margem

A parte do À Margem está pronta. O Entrelinhas ainda precisa de um comando, como **Enviar para o À Margem**, que use um destes caminhos.

### Linha de comando

```sh
printf '%s' "$TRECHO" | a-margem --import-stdin --title 'Capítulo dois'
a-margem --from-entrelinhas 'Um trecho curto' --title 'Capítulo dois'
```

Prefira a entrada padrão: ela aceita textos longos e não expõe o conteúdo na lista de processos. A segunda forma acrescenta a etiqueta `Entrelinhas`.

### D-Bus

| Campo | Valor |
| --- | --- |
| Nome | `io.github.bitdevy.AMargem` |
| Caminho | `/io/github/bitdevy/AMargem` |
| Interface | `io.github.bitdevy.AMargem` |
| Método | `CreateNoteFromExternal(s texto, s título, s origem) → s id` |

A origem vira uma etiqueta. Com o pacote instalado, a chamada inicia o À Margem se ele estiver fechado.

```sh
gdbus call --session --dest io.github.bitdevy.AMargem \
  --object-path /io/github/bitdevy/AMargem \
  --method io.github.bitdevy.AMargem.CreateNoteFromExternal \
  'Um trecho' 'Capítulo dois' 'Entrelinhas'
```

### Sugestão para o Entrelinhas

- Item no menu de seleção, visível só quando `a-margem` existir no `PATH`.
- Executar `a-margem --import-stdin` pelo lado nativo do aplicativo, com o trecho na entrada padrão.
- Em caso de falha, manter a seleção e avisar.

Nenhum arquivo do Entrelinhas foi alterado por este projeto.
