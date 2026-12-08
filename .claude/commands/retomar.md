---
description: Retomar o Omphys numa sessão nova: onde paramos, o que está aberto e o próximo passo
---

Retomar o trabalho no Omphys. Argumentos do autor, se houver: $ARGUMENTS

1. Ler o `CLAUDE.md` inteiro, com atenção a "Onde paramos" e "Para recomeçar".
2. Medir na fonte, não no resumo: `git status`, `git branch --show-current`, `git log --oneline -5`,
   `gh pr list --state open` e, se houver PR aberto, `gh pr checks <n>`.
3. Conferir que o código está são: `uv run ruff check .`, `uv run mypy`, `uv run lint-imports`,
   `uv run pytest -q` (no Windows, com `UV_NATIVE_TLS=1` se o uv precisar baixar algo).
4. Entregar ao autor, curto e em português: onde paramos (branch, PR, CI), o que já está feito,
   a lista do que falta com o próximo passo proposto, e as decisões pendentes que são dele.
   Nada se edita antes de o autor dizer para seguir.
