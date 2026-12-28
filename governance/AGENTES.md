<!-- doc: registro -->

# Agentes: o que todo briefing cita em vez de repetir

Criado em 11/12/2026 (ticket `SESSION_TOOLS`, Jânio: economizar tokens; reusável em outros
projetos). O briefing de um agente diz **o objetivo, o que já foi descartado, onde ler e o
escopo**; o resto está aqui: "Siga `governance/AGENTES.md`".

## 1. Antes de começar

- Ler o `CLAUDE.md` da raiz (regras invioláveis: camadas, núcleo sem física concreta, formas
  fracas só em `modules/<nome>/.../infrastructure/fenicsx/`, unidades explícitas, MMS + analítica,
  Ruff 99 colunas, docstrings NumPy, código em inglês).
- Branch a partir da `main`, num worktree em `.claude/worktrees/` (nada fora da pasta do Omphys).
- **Não editar** `CLAUDE.md` nem `governance/`: só a sessão principal. O agente relata; a sessão
  principal registra na fila.
- **Arquivos compartilhados (Jânio, 13/12/2026: *"só rodamos atividades em paralelo desde que não tenha
  conflito com as atividades concorrentes"*):** agente em paralelo **não edita** `CHANGELOG.md` nem as
  tabelas de requisitos do `docs/explanation/architecture.md`; manda no relatório o texto pronto (seção
  e linha) e a sessão principal aplica no merge. Antes de lançar uma leva, a sessão principal confere que
  nenhum arquivo (índices de docs e de ADRs incluídos) é tocado por dois agentes.
- **Rascunho:** scripts e temporários só numa subpasta própria do scratchpad, com o nome do worktree
  (em 13/12/2026 dois `wt.sh` colidiram e rodadas caíram no worktree errado).
- Mudança estrutural: ADR nova em `docs/adr/` (número livre combinado no briefing). Até a v1.0
  vale a pré-aprovação do Jânio (09/12/2026): ADR com Status "Accepted (pre-approved,
  2026-12-09)" e perguntas abertas no fim.
- O Omphys é genérico: casos do Jânio (tese, Petri) são benchmarks; nada específico deles no
  núcleo nem nos módulos. **A tese nunca é alterada** (Jânio, 11/12/2026): código de referência só em cópias;
  achado que pareça erro vai para o relatório, com a prova.
- Dados privados (tese, código de referência, testes à mão): só em `.claude/local/<data>-<tema>/`, fora do git;
  valores só em arquivos `*.local.yaml` (ignorados).

## 2. Ambiente

- **Windows:** `uv run ...` com `UV_SYSTEM_CERTS=1` (sem ela, `invalid peer certificate: UnknownIssuer`).
- **FEniCSx no WSL2:** `wsl -d Ubuntu-26.04 -- bash -lc '~/.local/bin/micromamba run -n omphys <cmd>'`.
  O ambiente tem o checkout principal instalado em modo editável: num worktree, pôr no
  `PYTHONPATH` o `core/src` e todos os `modules/*/src` **do worktree**.
- **Laços de espera (Jânio, 12/12/2026):** todo laço em segundo plano (esperar CI, log, arquivo)
  tem prazo (`timeout 2h bash -c '...'` ou contagem de voltas), termina sozinho quando a condição
  não pode mais acontecer (PR fechado, processo morto) e é encerrado por quem o criou antes de
  entregar o relatório. Conferir com `scripts/session.py procs` (quando existir).
- **MPI (WSL compartilhado):** no máximo 2 processos (`mpirun -n 2`), o script ou o pytest como
  argumento do `mpirun`, sempre sob `timeout`; `UCX_TLS=self,sm,tcp`. Nunca `pkill` de nome
  genérico (mata a rodada de outro agente); parar só os próprios processos, pelo PID.
- **Código de referência comercial** (licença do Jânio), só interno e só em cópias; o nome do produto
  nunca vai para nada público (código, docs, commits, PRs); como usar: `.claude/local/2026-12-12-referencia-interna/`; a segurança padrão proíbe
  `getenv` e escrita de arquivo pelo Java (avaliar e gravar pelo Python); **sem gráficos**
  (desligar plots e sondas que abrem janelas); fechar cliente e servidor ao terminar.

## 3. Antes do PR

```bash
uv run ruff check . --fix && uv run ruff format .
uv run mypy
uv run lint-imports
uv run pytest -q -m "not integration"
# e os testes de integração tocados, em série e com mpirun -n 2 (no WSL)
```

- Conventional Commits; cada commit termina com
  `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- PR com `gh pr create`; o corpo termina com
  `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. **Não fazer o merge.**
- Conflito no `CHANGELOG.md`: manter as duas entradas.
- Push forçado é bloqueado: depois de rebase, publicar com nome novo e abrir PR.

## 4. Relatório final (curto, em português)

1. PR (número) e estado do CI.
2. O que mudou, em até 5 linhas.
3. Números da verificação (taxas, erros, margens) ou da comparação.
4. O que não foi feito e por quê.
5. Perguntas ao Jânio e peças genéricas que faltam (viram ticket pela sessão principal).

Sem repetir o briefing nem colar saídas longas; arquivos citados pelo caminho completo.