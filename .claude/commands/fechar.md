---
description: Fechar a sessão do Omphys: verificar, registrar onde paramos, salvar (commit e push da branch)
---

Fechar a sessão sem perder nada. Argumentos do autor, se houver: $ARGUMENTS

1. Rodar `uv run ruff check . --fix`, `uv run ruff format .`, `uv run mypy`, `uv run lint-imports`
   e `uv run pytest -q`. Se algo falhar e não der para corrigir agora, registrar no CLAUDE.md.
2. Atualizar o `CLAUDE.md` ("Onde paramos" e "Para recomeçar"): o que foi feito, com datas
   absolutas (DD/MM/AAAA), decisões do autor com data, e a lista do que falta, na ordem, com os
   arquivos envolvidos, para que uma sessão nova continue só lendo o arquivo.
3. Atualizar a memória do projeto, se houve fato novo que não está no repositório.
4. Fora da `main`: commit (Conventional Commits; `wip:` se o trabalho estiver pela metade) e push
   da branch. Nunca fazer merge sem o autor pedir.
5. Terminar dizendo ao autor, literalmente: digite **1) `/clear`** e depois **2) `/retomar`**.
