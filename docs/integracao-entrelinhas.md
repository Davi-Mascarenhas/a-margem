# Integração com o Entrelinhas

Os dois aplicativos funcionam sozinhos. Quando o Entrelinhas está instalado, o À Margem oferece sincronizar a aparência e levar notas para lá; quando não está, essas opções não aparecem.

Este documento é o contrato entre os dois. O lado do À Margem está pronto desde a 0.2.0. O Entrelinhas passa a ler `sync.json` e a enviar textos na 2.4.12; com uma versão anterior, a interface do À Margem avisa que ele "ainda não acompanha".

## Detecção

`amargem/entrelinhas.py` procura um executável real, nesta ordem:

1. `~/.local/share/entrelinhas/bin/entrelinhas`, da instalação local.
2. `entrelinhas` no `PATH`.
3. O comando de `entrelinhas.desktop` nos diretórios XDG.

Um atalho sem executável não conta como instalação.

## Aparência sincronizada

As preferências em comum ficam em `$XDG_CONFIG_HOME/entrelinhas-amargem/sync.json` (por padrão, `~/.config/entrelinhas-amargem/sync.json`). Os dois aplicativos leem, escrevem e observam esse arquivo. Nenhum escreve no banco do outro.

```json
{
  "version": 1,
  "syncEnabled": true,
  "theme": "sepia",
  "fontFamily": "serif",
  "fontSize": 19,
  "cursor": "block",
  "apps": {
    "io.github.bitdevy.amargem": { "version": "0.2.0", "protocol": 1 }
  }
}
```

| Campo | Valores | No À Margem |
| --- | --- | --- |
| `version` | inteiro, hoje `1` | Versão do formato |
| `syncEnabled` | booleano | Liga e desliga nos dois aplicativos |
| `theme` | `light`, `dark`, `sepia`, `carmine`, `pride`, `tide` | Atmosfera |
| `fontFamily` | `serif`, `sans`, `mono` | Fonte das notas novas |
| `fontSize` | número de 12 a 40, no corpo do Entrelinhas | Tamanho das notas novas |
| `cursor` | `block`, `thin`, `hidden` | Cursor; `hidden` é ignorado |
| `apps` | objeto por identificador de aplicativo | Quem conhece o contrato |

- O corpo do editor é maior que o das notas: nota = `floor(fontSize × 0,75 + 0,5)`, e o inverso é `floor(nota ÷ 0,75 + 0,5)`, limitado a 12–40.
- "Acompanhar o sistema" só existe no À Margem, que grava `light` ou `dark` conforme o GNOME.
- Ao abrir com a sincronização ligada, cada aplicativo se registra em `apps`. É por `apps["io.github.bitdevy.entrelinhas"]` que o À Margem sabe que o outro lado acompanha.

### Leitura

- Arquivo ausente: sincronização desligada.
- JSON inválido, `version` ausente ou menor que 1, ou mais de 64 KB: mantém o estado que está na memória e não escreve por cima. Só uma ação explícita de ligar ou desligar substitui o arquivo, guardando o anterior em `sync.json.invalido`.
- `version` maior que a conhecida: não aplica nem escreve.
- Campo ausente ou com valor desconhecido: ignora só esse campo.
- Ao iniciar, se o arquivo diferir das preferências locais, o arquivo prevalece.
- `XDG_CONFIG_HOME` relativo é ignorado, como manda a especificação.

### Escrita

1. Obter `flock` exclusivo em `sync.lock`, na mesma pasta, tentando por até 0,4 s.
2. Reler `sync.json`.
3. Alterar só os campos que a pessoa mudou neste aplicativo, mais o próprio registro em `apps`. Campos desconhecidos continuam onde estão, inclusive dentro de `apps`.
4. Gravar em um arquivo temporário na mesma pasta, com `fsync`, e trocar por `rename`.
5. Soltar a trava. O arquivo `sync.lock` nunca é apagado.

A pasta usa a permissão `0700` e o arquivo, `0600`. As mudanças esperam 150 ms para se juntar em uma gravação; se a trava estiver ocupada, há nova tentativa em 1 s.

### Sem eco

- O que chega pelo arquivo é aplicado sem ser publicado de volta.
- Um valor recebido só é aplicado se for diferente do equivalente local. Isso também evita que o arredondamento do tamanho fique oscilando.
- Se o conteúdo resultante for igual ao que está no disco, nada é gravado.
- A pasta é observada, e não o arquivo, porque cada gravação troca o arquivo por outro.

### Primeira importação

Na primeira abertura, ou depois de atualizar da 0.1, o À Margem oferece **Importar e sincronizar**, **Apenas importar aparência agora** ou **Começar separado**. A importação lê a linha `settings` da tabela `preferences` do Entrelinhas, com o banco aberto em modo somente leitura. A escolha pode mudar em **Configurações > Entrelinhas**.

Desligar interrompe o acompanhamento nos dois lados e mantém a aparência atual de cada um.

## Do À Margem para o Entrelinhas

Com a sincronização ligada e o Entrelinhas instalado, cada nota mostra uma seta. Ela grava o conteúdo atual em um documento Markdown, em `~/.local/share/a-margem/documentos`, e abre esse arquivo pelo executável do Entrelinhas. Não há limite de tamanho, e a nota continua no À Margem.

**Aberta no Entrelinhas** só aparece quando o documento passa a constar na tabela `documents` de lá, consultada em modo somente leitura. Se o Entrelinhas abriu, mas não confirmou a leitura (com a apresentação inicial pendente, por exemplo), o aviso é outro. Enviar de novo uma nota sem mudanças reabre o mesmo documento.

**Continuar no Entrelinhas**, no menu da nota, vai além: vincula a nota de texto, Markdown ou código ao arquivo. O que for salvo em um lado aparece no outro. Se o arquivo mudar fora durante uma edição na nota, o vínculo é desfeito e nada é sobrescrito.

## Do Entrelinhas para o À Margem

O limite é de **1.200 caracteres**. O Entrelinhas deve conferir antes de enviar; o À Margem confere de novo ao receber e recusa o que passar, sem cortar.

### Como contar

1. Remover os caracteres NUL (`U+0000`).
2. Trocar CRLF e CR por LF.
3. Remover os LF do começo e do fim. Espaços continuam.
4. Contar pontos de código Unicode, e não bytes, unidades UTF-16 ou grafemas.

```js
const count = [...text.replace(/\0/g, "").replace(/\r\n?/g, "\n").replace(/^\n+|\n+$/g, "")].length;
```

Em Python, o último passo é `len(texto)`. Um "é" composto conta 1; decomposto, 2. Uma família de emojis conta cada parte e cada ligação. O texto contado é exatamente o enviado, incluindo as marcas de Markdown; o título fica de fora.

### Linha de comando

```sh
printf '%s' "$TEXTO" | a-margem --from-entrelinhas - --format md --title 'Capítulo dois'
```

O `-` lê UTF-8 da entrada padrão e não expõe o texto na lista de processos. `--format` aceita `txt` (padrão) ou `md`. O título é opcional e guarda até 200 caracteres. A nota recebe a etiqueta `Entrelinhas`, e o À Margem inicia se estiver fechado.

| Código | Significado |
| --- | --- |
| 0 | Nota criada e salva |
| 1 | O À Margem não conseguiu iniciar ou salvar |
| 2 | Texto vazio, fora de UTF-8 ou formato desconhecido |
| 3 | Mais de 1.200 caracteres |

Nos erros, a explicação sai em `stderr` e nenhuma nota é criada. `--import-stdin` é a importação geral, sem esse limite.

### D-Bus

| Campo | Valor |
| --- | --- |
| Nome | `io.github.bitdevy.AMargem` |
| Caminho | `/io/github/bitdevy/AMargem` |
| Interface | `io.github.bitdevy.AMargem` |
| Método | `CreateNoteFromExternal(s texto, s título, s origem) → s id` |

A origem vira uma etiqueta, e o texto entra sem formatação. Vale o mesmo limite; acima dele, o erro é `io.github.bitdevy.AMargem.Error.TooLong`; com texto vazio, `…Error.Invalid`. Com o pacote instalado, a chamada inicia o À Margem se ele estiver fechado.

`SendToEntrelinhas(s id) → s resultado` atende a seta das notas na área de trabalho e devolve `opened`, `unconfirmed` ou `failed`.

Nenhum arquivo do Entrelinhas foi alterado por este projeto.
