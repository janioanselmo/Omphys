<!-- doc: registro -->

# Governança do trabalho: fila, tickets, retomada e fechamento

Adaptado em 08/12/2026 do padrão do projeto dos artigos (`Governance/PADRAO_DE_FILA_E_TICKET.md`
e `nucleo/procedimentos/` do Agente IA), a pedido do Jânio. Fica só o que serve a um repositório
de código; cada regra existe porque a falta dela já custou tempo lá.

## 1. Os arquivos e o que cada um declara

A 1ª linha de todo `.md` desta pasta diz o que ele é:

| arquivo | marcador | declara |
| :--- | :--- | :--- |
| [`FILA.md`](FILA.md) | `<!-- doc: fila -->` | **trabalho aberto**, e é o único que declara |
| [`HISTORICO.md`](HISTORICO.md) | `<!-- doc: registro -->` | o que foi feito; nunca prova que algo continua aberto |
| [`AGENTES.md`](AGENTES.md) | `<!-- doc: registro -->` | o que todo briefing de agente cita: ambiente, MPI, PR, relatório |
| `README.md` (este) | `<!-- doc: registro -->` | a forma e as regras |

O `CLAUDE.md` da raiz guarda as instruções permanentes e o bloco **COMECE AQUI**: a data e a
ORDEM do que fazer na próxima sessão. Cada item da ORDEM cita o `id` do ticket que o carrega.
Trabalho sem ticket ganha um ticket antes de entrar na ORDEM.

## 2. O ticket: uma linha, seis campos

```text
| id | origem | item | estado | custo | prova |
```

| campo | regra |
| :--- | :--- |
| `id` | `MAIUSCULAS_COM_SUBLINHADO` entre crases; **permanente**, nunca se renomeia |
| `origem` | obrigatória em ticket aberto: quem pediu e quando (*"Jânio, 08/12/2026: ..."*), ADR, PR ou seção |
| `item` | o problema e toda a qualificação ("bloqueado por", "metade feita"); blocos datados **Feito (DD/MM/AAAA):** e, no aberto, um **Falta:** no fim |
| `estado` | um de três, seco: `` `ABERTO` `` · `` `AGUARDA-AUTOR` `` · `` `FECHADO` `` |
| `custo` | o tamanho da mudança, e se mexe em algo público (schema, API, número publicado) |
| `prova` | onde está a evidência: arquivo, teste, medida com o valor |

| estado | quer dizer | não quer dizer |
| :--- | :--- | :--- |
| `ABERTO` | dá para fazer agora, nada falta para começar | "importante" |
| `AGUARDA-AUTOR` | falta decisão, dado ou acesso que só o Jânio tem | "difícil" |
| `FECHADO` | feito **e conferido**, com a prova na célula | "aplicado sem conferir" |

Não existe "parcial": é `ABERTO` com o que falta escrito no **Falta:**. O contador lê a célula de
estado exata; uma célula qualificada some da contagem.

## 3. Fechar um ticket

- **No mesmo commit da mudança** que o resolve: estado `FECHADO`, prova escrita. Ticket resolvido
  que continua aberto gera falso alarme na próxima sessão.
- A linha **sai** da tabela de abertos e **entra no corpo** da tabela de `### Fechados em
  DD/MM/AAAA` (a seção do dia; criar se não houver), nunca solta no fim do arquivo.
- **Nunca linha vazia no meio de uma tabela:** o Markdown encerra a tabela ali e as linhas de baixo
  viram parágrafo, escondendo tickets abertos.
- A prova aponta para algo **versionado** (teste, arquivo do repositório, PR, valor medido), não
  para a pasta temporária da sessão.

## 4. Retomar e fechar a sessão

- **`/retomar`** (`.claude/commands/retomar.md`): ler o `CLAUDE.md`; medir com `uv run python
  scripts/session.py resume` (git, PRs com checks, tickets abertos com o **Falta**, ações do
  Jânio, ORDEM × fila); conferir o código; entregar e esperar o "pode seguir". A decisão que o
  Jânio já deu está na célula do ticket: ler a célula inteira antes de perguntar de novo.
- **`/fechar`** (`.claude/commands/fechar.md`): só depois da última edição; fila e bloco COMECE
  AQUI atualizados; `uv run python scripts/session.py close` (portão da fila + ruff, formato, mypy,
  lint-imports, pytest); commit e push da branch.
- **Fechamento contínuo:** ticket que termina fecha na hora (§3), não no fim da sessão.

## 5. O portão: `scripts/session.py check`

Roda no CI (job `quality`) e no `close`. Reprova: arquivo de `governance/` sem marcador na
1ª linha; estado fora dos três; ticket aberto sem `origem` ou sem **Falta:**; `FECHADO` sem prova;
`FECHADO` fora de uma seção de fechados, ou aberto dentro dela; `id` mal formado ou repetido; linha
com número de células diferente do cabeçalho; linha de tabela solta (tabela quebrada); ORDEM do
`CLAUDE.md` ausente, com item sem ticket, com ticket inexistente ou já fechado.

O portão **recusa medir se o próprio autoteste falhar**. O autoteste tem iscas (cada defeito acima
tem de ser achado) e casos válidos (que não podem ser acusados): isca só de defeito prova que a
sonda acha, não que ela não inventa.
