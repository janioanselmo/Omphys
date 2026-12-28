---
description: Retomar o Omphys numa sessão nova: onde paramos, o que está aberto e o próximo passo
---

Retomar o trabalho no Omphys. Argumentos do autor, se houver: $ARGUMENTS
Regras da fila e dos tickets: `governance/README.md`.

1. Ler o `CLAUDE.md` inteiro, com atenção ao bloco **COMECE AQUI** (data e ORDEM).
2. Medir na fonte, não no resumo: `git fetch`, depois `uv run python scripts/session.py resume`
   (git e distância à `main`, PRs abertos com os checks, tickets abertos com o **Falta**, as ações
   do autor, a ORDEM e o portão da fila). O número escrito no `CLAUDE.md` envelhece; vale a medida.
3. Conferir a fila antes de perguntar: decisão já dada pelo autor está na célula do ticket. Ler a
   célula inteira em `governance/FILA.md`, até o último bloco datado e o **Falta:**.
   `AGUARDA-AUTOR` é feito ou pronto e à espera dele, nunca "não começou".
4. Conferir que o código está são: `uv run ruff check .`, `uv run mypy`, `uv run lint-imports`,
   `uv run pytest -q -m "not integration"` (os de integração precisam do motor, no WSL ou na CI).
5. Entregar ao autor, curto e em português: onde paramos (branch, PR, CI); o que está aberto, em
   tabela (ticket, estado, o que falta); o próximo passo proposto pela ORDEM; e as ações dele
   (`AGUARDA-AUTOR`), cada uma com a sugestão. Nada se edita antes de o autor dizer para seguir.

Tickets (gestor de sessões): depois do "pode seguir", rodar
`python "F:/Meus Programas/AgenteNucleo/agente_nucleo/gestor.py" pegar ID --projeto "F:/Meus Programas/Omphys"`
em cada ticket que vai ser feito. Se sair OCUPADO, não começar: avisar o Jânio ou falar com a outra sessão (SendMessage).
