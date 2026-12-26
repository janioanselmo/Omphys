---
description: Fechar a sessão do Omphys: fila e retomada atualizadas, verificar, salvar (commit e push da branch)
---

Fechar a sessão sem perder nada, só depois da ÚLTIMA edição (edição depois de verificar vence a
verificação). Argumentos do autor, se houver: $ARGUMENTS
Regras da fila e dos tickets: `governance/README.md`.

1. **Fila** (`governance/FILA.md`): ticket terminado na sessão vai para `### Fechados em
   DD/MM/AAAA` com a prova (se já não foi no commit da mudança); ticket em andamento ganha bloco
   **Feito (DD/MM/AAAA):** e o **Falta:** atualizado; trabalho novo ou pendência achada vira ticket
   (com origem). Decisão do autor vai para a célula, com data e as palavras dele.
2. **Retomada** (`CLAUDE.md`): bloco **COMECE AQUI** com a data de hoje e a ORDEM, cada item
   citando o ticket; fato permanente novo (ambiente, regra do autor) nas seções do `CLAUDE.md`;
   relato longo, se preciso, em `governance/HISTORICO.md`.
3. `uv run ruff check . --fix` e `uv run ruff format .`, depois `uv run python scripts/session.py
   close` (portão da fila + ruff, formato, mypy, lint-imports, pytest, idade do COMECE AQUI). Achado
   se corrige agora; o que não der vira ticket.
   Depois, `uv run python scripts/session.py procs`: não terminar com laço em segundo plano vivo
   que não seja o próprio (`próprio`). PARADO (idade acima de `--max-age`, PR já MERGED/CLOSED ou
   log parado há mais de 1 h) se encerra com `--kill-stale` (pela árvore do PID raiz, nunca por
   nome); laço `vivo` de outra sessão ou agente: esperar ou encerrar, e dizer qual ao autor.
4. Memória do projeto, se houve fato novo que não está no repositório.
5. Fora da `main`: commit (Conventional Commits; `wip:` se pela metade) e push da branch. Nunca
   merge sem o autor pedir. Agentes em paralelo: integrar, ou registrar na fila onde ficaram.
6. Entregar ao autor em tabela o que cada etapa deu e terminar dizendo, literalmente: digite
   **1) `/clear`** e depois **2) `/retomar`**.

Por último, soltar os tickets desta sessão: `python "F:/Meus Programas/AgenteNucleo/agente_nucleo/gestor.py" soltar`.
