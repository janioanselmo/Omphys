<!-- doc: registro -->

# Histórico das sessões (registro)

> **Registro, não fila.** Conta o que foi feito e decidido; nunca prova que algo continua aberto.
> Trabalho aberto mora só em [`FILA.md`](FILA.md). As notas abaixo foram movidas do `CLAUDE.md` em
> 08/12/2026, sem reescrita, quando o projeto adotou a fila de tickets (ticket `SESSION_QUEUE_SYSTEM`):
> são uma fotografia daquela data, e cada "falta" ou "próximo" citado nelas foi levado para a fila.

## Onde paramos (08/12/2026)

- Repositório **público**: https://github.com/janioanselmo/Omphys (renomeado de `omphys` em
  08/12/2026, decisão do Jânio). Docs: https://janioanselmo.github.io/Omphys/ (o Pages diferencia
  maiúsculas; `/omphys/` dá 404).
- **Tarefa 1 da fase 1 concluída** (PR #1, merge em 08/12/2026): `Quantity`, `Identifier` e
  `UnitError` em `domain/shared`; ADR 0010. O PR também corrigiu o `.gitignore`, que escondia
  `domain/results`.
- Decisões do Jânio em 08/12/2026: nome definitivo **Omphys** (ADR 0011; pacotes seguem
  `omphys`); licença **BSD-3-Clause aceita** sem consultar a universidade (ADR 0007); ADRs 0005
  e 0010 aceitas; depois, também as ADRs 0001–0004, 0006, 0008 e 0009 (todas aceitas).
- **Tarefa 2 da fase 1 concluída** (PR #4, merge em 08/12/2026): `Space`, `Region`, `Boundary`,
  `RegionTag`, `BoundaryTag`, `Geometry`, `MeshSize`, `MeshSpec`, `CellShape` em `domain/geometry`.
- **Tarefa 3 da fase 1 concluída** (PR #5, merge em 08/12/2026): `Reference`, `ValidityRange`,
  `ConstantModel`, `TabulatedModel`, `Property`, `MaterialId`, `Material`, `MaterialLibrary`.
  `UnknownEntityError` passou para `domain/shared`. Faixa de validade é opcional no domínio;
  a exigência da RNF-04 fica para a validação da biblioteca de materiais (YAML, tarefa 6).
- **Tarefa 4 da fase 1 concluída** (PR #6, merge em 08/12/2026): física declarativa. O módulo
  publica uma `PhysicsInterface` (variáveis, tipos de condição de contorno e de fonte com
  `ParameterSpec` de unidade e limites, propriedades de material exigidas); o modelo usa um
  `PhysicsSetup`, validado contra ela (parâmetros, condição essencial exclusiva por contorno,
  fontes dentro das regiões da física, uma condição inicial por variável). Periódica e contato
  ficam para quando uma física precisar.
- **Tarefa 5 da fase 1 concluída** (PR #7, merge em 08/12/2026): `domain/study` (`TimeSpan`,
  `Stationary`, `Transient`, `Study`, `SolverSettings`, esquemas e estratégias) e
  `domain/model.py` (`SimulationModel`, `MaterialAssignment`, `ModelValidationError` com todos os
  problemas de uma vez). Regra: passo transiente exige condição inicial, salvo se um passo
  anterior do mesmo estudo resolve a física.
- **Tarefa 6 da fase 1 concluída** (PR #8, merge em 08/12/2026): schema YAML v1 (Pydantic, em
  `application/dto`), conversão com problemas localizados (arquivo, linha, campo), `omphys
  validate` e `omphys schema`, leitor YAML seguro, biblioteca de materiais (RNF-04), catálogo de
  físicas por entry point `omphys.physics` (ADR 0012), `HEAT_TRANSFER` declarativo no módulo heat,
  exemplo `examples/thermal/copper_slab`. Chave das condições é `boundaries` (YAML 1.1 lê `on`
  como `true`). Limitação: erros de referência cruzada só aparecem depois que as partes são
  válidas (desde 08/12/2026 com linha e campo: `ModelValidationError.paths`).
- **Ambiente FEniCSx pronto no WSL2** (08/12/2026): Ubuntu 26.04, micromamba 2.10 em
  `~/.local/bin`, ambiente `omphys` em `~/micromamba` (dolfinx 0.11.0, MPICH, Gmsh, PyVista).
  Teste de fumaça: condução 1D com fonte bate com a analítica (erro ~1e-12 K) e Gmsh → dolfinx
  funciona, também com `mpirun -n 2`. No WSL o TLS funciona sem ajuste. Recriar: `bash
  scripts/setup-wsl.sh`. Rodar: `~/.local/bin/micromamba run -n omphys <comando>`.
- Nesta máquina Windows, desde o uv 0.13.13 (08/12/2026) o `uv` baixa pacotes sem
  `UV_NATIVE_TLS=1`; se voltar o erro `invalid peer certificate: UnknownIssuer`, usar a variável.

## Para recomeçar

Sessão nova: digite `/retomar`. Para encerrar uma sessão: `/fechar`, depois `/clear` e `/retomar`.

- **`main` protegida (08/12/2026, Jânio aceitou):** só entra por PR com os checks verdes
  (lint, unit 3.12/3.13/3.14, integração), também para administradores; sem force-push. Ao
  mudar a matriz do Python, atualizar os checks exigidos (Settings → Branches).
- **Manutenção (ADR 0016, aceita pelo Jânio em 08/12/2026, PRs #20, #22, #24):** levantamento
  das versões em 08/12/2026 (fontes oficiais): pilha FEniCSx em dia (dolfinx 0.11.0; PETSc 3.26
  e UFL 2026.2 bloqueados pelo dolfinx 0.11, esperar o 0.12); ações do CI atrasadas.
  - Python **≥ 3.12**, CI em 3.12, 3.13 e 3.14 (emenda a ADR 0001).
  - Actions fixadas por SHA (`setup-uv` v10.4.2, `setup-micromamba` v3.2.1 em Node 24,
    `checkout` v7.0.1), runner `ubuntu-24.04`, `permissions: contents: read`.
  - Dependabot (Actions, uv, pre-commit; agrupado; cooldown 7 dias) — antes não abria PR
    (provável: `@v7` sem tags `@vN` novas). Alertas e atualizações de segurança ligados; CodeQL
    (default setup), zizmor (sem achados) e OpenSSF Scorecard.
  - Pilha FEM travada: `environment.yml` (dolfinx 0.11) + `conda-lock.yml` (301 pacotes); CI e
    `scripts/setup-wsl.sh` usam o lock; `lock-refresh.yml` mensal re-trava, testa e abre issue
    com link do PR (Actions não podem criar/aprovar PR aqui: decisão de segurança).
  - `release.yml`: tag `vX.Y.Z` → PyPI (Trusted Publishing) + release GitHub (Zenodo).
  - Passo a passo: `docs/how-to/maintain-and-update.md`.
  - O dolfinx do conda-forge já tem ADIOS2 (`has_adios2 = True`): saída VTX possível.
  - [ ] Jânio, antes do 1º release: no PyPI, "pending trusted publisher" para `omphys` e
        `omphys-heat` (workflow `release.yml`, environment `pypi`); ligar o repositório no
        Zenodo; (recomendado) revisor obrigatório no environment `pypi`.
- **Fluxo de calor por contorno (PR #19, 08/12/2026):** `heat.heat_flow` (W; W/m em 2D plano;
  positivo saindo) no manifesto e no `omphys run`; gancho opcional `boundary_quantities` da
  formulação; verificado contra analíticas (P1 ordem 1, P2 ordem 2). Com P1 o balanço fecha só
  até o erro de discretização: para o benchmark código de referência usar P2 ou malha refinada (ou, depois,
  fluxo consistente por resíduo).
- **ADR 0015 (expressões e tabelas) aceita pelo Jânio (08/12/2026, "aceito as recomendações"),
  PR #18;** respostas às 8 questões no fim da ADR. **Fase 1 pronta (PR #23):** `domain/expressions`
  (parser sem eval, checagem de dimensão, dependências, aviso `[degC]`, tabelas), `varies_in`,
  `{expression: ...}`/`{table: ...}` no YAML, `omphys validate` com coluna e circunflexo; `omphys
  run` recusa até a fase 2. 629 testes unitários.
- **ADR 0015 inteira implementada no calor (08/12/2026, Jânio: "pode seguir com a fase 2/3"):**
  PR #27 (fase 2: tradutor AST → UFL em `infrastructure/fenicsx/expressions.py`,
  `FenicsxContext.value`; fluxo, convecção, radiação e fontes variáveis; h(T) e h(t) no Newton;
  MMS P1 2,06 / P2 3,08, Euler 0,98 / CN 2,0–2,1; exemplo `heated_plate`) e PR #29 (fase 3:
  `FenicsxContext.dirichlet`/`interpolate`/`update()`, Dirichlet e condição inicial variáveis;
  MMS P1 2,08 / P2 3,09, Euler 0,98 / CN 2,00; exemplo `ramped_wall` a 4,5e-8 K da série).
- **Saída VTX (PR #28):** campo de grau maior que a geometria também vai sem perda para
  `<stem>.bp` (ADIOS2), além do XDMF P1; `infrastructure/fenicsx/output.py`. Verificado lendo o
  `.bp` pela biblioteca C do ADIOS2 (P2 exato a 1e-12). 113 testes de integração, 640 unitários.
- **Grau do elemento no YAML pronto (PR #32, merge 08/12/2026):** `discretization: {degree: N}`
  por física (padrão P1), ADR 0017 aceita; `PhysicsInterface.degrees` (calor: 1, 2, 3);
  `FenicsxContext.degree`; manifesto registra o grau. MMS pelo YAML: P1 2,14 / P2 3,16 / P3 4,14.
  `pipe_insulation` em P2.
- **Fluxo consistente (resíduo) nos contornos pronto (PR #34, merge 08/12/2026):**
  `BoundaryReaction`, `infrastructure/fenicsx/reaction.py`; `heat_flow` fecha o balanço de energia
  no arredondamento; em CN o valor é a média do último passo (`time` = meio do passo); o fluxo pelo
  gradiente ficou em `HeatFenicsxFormulation.gradient_heat_flow`. 129 testes de integração (série
  e `mpirun -n 2`), 667 unitários.
- **ADR 0018 (acoplamento) PROPOSTA, PR #33 (merge 08/12/2026):** opção C (segregado primeiro,
  monolítico depois), efeito Joule como 1º alvo. Perguntas para o Jânio no fim da ADR (padrão
  `coupling_strategy: segregated`; dependência σ(T) sem entrada `couplings`; papéis por campo;
  detalhes do caso Petri).
- **Tarefa 11, benchmark código de referência (Jânio, 08/12/2026: "Faça você mesmo um benchmark no código de referência,
  rode e use como modelo"):** código de referência instalado nesta máquina (licença do Jânio). Branch
  `feat/reference-benchmark` (commit `wip`, com push), pasta `benchmarks/validation/heat_plate_reference/`:
  placa de aço 100×50×10 mm com bloco de cobre 20×20×10 mm no canto, fonte 5e6 W/m³ no cobre,
  face x = 100 mm a 20 °C, topo com convecção 25 W/(m²K), estacionário + transiente 0–300 s.
  - `reference/código de referência/HeatPlate.java` (API Java; `o executável do código de referência` + `o executável do código de referência`, ~3 min):
    4 malhas (Normal a Extra fine), P2, BDF com rtol 1e-6 e `tstepsbdf = strict`; tabelas em
    `reference/código de referência/results/*.csv`. A segurança padrão do código de referência proíbe `getenv` e escrita de
    arquivo pelo Java: grava pelas tabelas do código de referência (`table.save`). O ` (modelo do código de referência)` (15 MB, tem o número
    da licença) fica fora do git (`.gitignore`). Referência: centro do cobre 360,0542 K; fluxos
    15,5809 + 4,4191 = 20,0000 W; a 300 s, centro do cobre 341,6929 K.
  - `make_step.py` → `plate.step` (sólidos `Steel`/`Copper`, conferido com `omphys cad`);
    `model.yaml` (P2, CN com Δt 1 s); `README.md` do caso (falta a seção "Result").
  - 1ª rodada do Omphys (antes do fluxo consistente): T máx 360,685 K (código de referência 360,69); fluxo
    cold 15,580 W, top 4,446 W (soma 20,03 W: fluxo pelo gradiente; o consistente corrige).
  - **Próximo passo:** rebasear `feat/reference-benchmark` na `main` (já tem o #34) e rodar de novo
    o caso (fluxos agora consistentes); implementar **sondas** no YAML (pontos e linhas → CSV por estudo e instante, resumo no
    manifesto), p. ex. `probes: {copper_centre: {point: [10 mm, 10 mm, 5 mm]}, centre_line:
    {line: {from: [...], to: [...], points: 101}}}`, avaliadas com `bb_tree`/colisões do dolfinx e
    reunidas em MPI; depois `compare.py` (Omphys × código de referência nos 4 pontos, linha, extremos, fluxos e
    transiente a cada 30 s; refinar a malha do Omphys também) e preencher "Result" no README.
  - Outros modelos código de referência do Jânio (pasta `F:/Meu Pessoal/UFSC/Simulações/código de referência`):
    Petri Electrode EIS v17 (correntes elétricas + calor) = alvo do eletrotérmico (ADR 0018);
    Morango PEF (STEP) = teste futuro de CAD. Nenhum serve só com calor.
- **Regra de sessão (Jânio, 08/12/2026):** quando a conversa ficar muito grande (já resumida uma
  vez, ~3 PRs ou paralelos concluídos), registrar, encerrar e abrir chat novo (`/fechar`,
  `/clear`, `/retomar`).
- **1ª tarefa da próxima sessão (Jânio, 08/12/2026):** estudar o sistema de fechamento e
  tickets do projeto dos artigos (`F:/Meu Pessoal/UFSC/Agente IA`: `nucleo/procedimentos`,
  `Governance/PADRAO_DE_FILA_E_TICKET.md`, `Scripts/Python/agente.py` e `fechar_sessao.py`;
  usado em `F:/Meu Pessoal/UFSC/Artigos/Em Produção/.claude/commands`) e adotá-lo como padrão
  aqui (`/retomar`, `/fechar`, tickets/fila) e nos outros projetos. E melhorar sempre o que der.
- **Tudo na `main` (08/12/2026, Jânio: "faça você TUDO"):** PR #10 (ponta a ponta) e a pilha
  da noite, um PR por branch, com merge commit e CI verde: #11 transiente + radiação + CAD, #12
  axissimétrico, #13 localização da validação, #14 malha `.msh`, #15 k(T), #16 grupos da malha +
  README. Branches apagadas. Nenhuma branch de trabalho aberta.
- **CI corrigido** (08/12/2026): o job `integration` morria às vezes com código 143 em 1 s.
  Investigado com `strace`: o `MPI_Init` (via `PetscInitialize` no import do petsc4py) abortava
  porque o UCX do MPICH tentava a placa RDMA (Azure MANA, `mana_0`) de alguns runners: "Address
  not valid". Correção: `UCX_TLS=self,sm,tcp` no job (PR #17). O cache do ambiente não era a
  causa (a troca para `cache-downloads` no PR #12 foi desfeita). Os e-mails de falha vinham daí.
  Se um usuário vir o mesmo erro numa VM da Azure, a saída é a mesma variável.
- PR #9 (ambiente WSL2 + job `integration` no CI) **com merge em 08/12/2026**.
- **Caminho mínimo de ponta a ponta pronto** (decisão do Jânio, 08/12/2026: "monte o caminho
  mínimo de ponta a ponta"; absorve as tarefas 7–10), branch `feat/end-to-end-heat`, **PR
  #10 com merge em 08/12/2026**. Rodado no WSL em série e com `mpirun -n 2`.
  - `omphys run MODEL [-o DIR] [-m DIR]` e `api.run`: valida → malha (primitivas Gmsh com lados
    nomeados em `geometry.source`) → calor **estacionário linear** (temperatura, fluxo,
    convecção, fonte) → XDMF + `.h5` + `manifest.json` em `results/<name do modelo>` (saída
    padrão autorizada pelo Jânio, 08/12/2026). Só o rank 0 imprime e grava o manifesto.
  - Sem motor FEM (Windows), `infrastructure/engine.py` dá mensagem dizendo como instalar.
  - Formulações publicadas no grupo `omphys.fenicsx` e montadas com `FenicsxContext`
    (ADR 0013, aceita pelo Jânio em 08/12/2026).
  - Verificação do calor: MMS 2D com convecção, taxas L2 **P1 2,09; P2 3,10**; analíticas em
    1D, 2D e 3D (`modules/heat/tests/integration/`). Exemplo `examples/thermal/steel_wall`
    bate com a analítica (T(L) = 427,924 K) em 12 algarismos.
  - Bugs achados ao rodar no WSL e corrigidos: lados do Gmsh pelo centro de massa (bounding
    box do OCC tem folga ~1e-7); corrida do `manifest.json` em MPI; CLI imprimia em cada
    processo.
  - Limitações conhecidas: XDMF exige P1 (saída de P2 vai precisar de interpolação ou VTX);
    `mesh.max_size` acima do padrão do Gmsh (~1/10 do domínio) não engrossa a malha; um só
    material constante por região; física no domínio todo.
  - [ ] Jânio: abrir `examples/thermal/steel_wall/results/steel_wall/steady_heat.xdmf` no
        ParaView (gerado em 08/12/2026, ignorado pelo git).
  - [x] Merge do PR #10 (08/12/2026).
- **Estudo transiente do calor pronto** (decisão do Jânio, 08/12/2026: "pode seguir para o
  transiente"), branch `feat/transient-heat`, empilhada no PR #10 (depois do merge, rebase em
  `main` e abrir o PR). Commits `457e42e` (código) e `563c273` (docs), com push. Verificado no
  WSL em série e com `mpirun -n 2` (15 testes de integração); Windows: 341 testes.
  - `FenicsxFormulation.mass()`; esquema θ genérico em `infrastructure/fenicsx/transient.py`
    (`ThetaStepper`, `integrate`): Euler implícito e Crank-Nicolson, matriz fatorada uma vez
    (só o último passo, se mais curto, remonta). `FenicsxContext.time` (constante dolfinx) para
    dados dependentes do tempo; o θ avalia `L` em tₙ e tₙ₊₁ via `ufl.replace`. Nota na ADR 0013.
  - Cada passo parte do resultado do passo anterior (interpolado) ou do `initial`. Arquivos
    `<estudo>_step<n>_<física>` quando o estudo tem mais de um passo. XDMF em série temporal
    (t₀, a cada `output_every` e no fim); `FieldSummary.time`, `time` no manifesto,
    `engine.time_steps`; a CLI imprime "at t = … s". `TimeSpan.times` no domínio.
  - Verificação: MMS no tempo (P2, malha fina): Euler **1,01**, CN **2,00**; série de Fourier da
    placa 1D (erro 0,046 K com dt = 0,02 s, linear em dt); longo prazo → estacionário (rel 1e-9);
    estacionário → transiente permanece estacionário; falta de `density` vira problema claro.
  - `copper_slab` roda (120 passos, 11 instantes no XDMF; ΔT entre faces ≈ 0,05 K, coerente).
  - Limitações: dados de contorno constantes no tempo (expressões dependem da ADR pendente);
    passo fixo; CN não amortece condição inicial incompatível com Dirichlet (erro ~ igual ao de
    Euler no teste de Fourier; documentado no how-to; futuro: partida com passos de Euler);
    falta de `density`/`heat_capacity` só aparece no `run`, não no `validate`.
  - [ ] Jânio: abrir `examples/thermal/copper_slab/results/copper_slab/warm_up_heat.xdmf` no
        ParaView (série temporal; gerado em 08/12/2026, ignorado pelo git).
- **Radiação (não linear, Newton) pronta** (decisão do Jânio, 08/12/2026: "pode seguir para a
  radiação"), mesma branch `feat/transient-heat`, commits `726dad4` (código) e `aed1889` (docs).
  - Protocolo: `nonlinear(context, setup, u) -> NonlinearTerms | None` (forma `N(u; v)` + valor
    inicial do Newton); nota na ADR 0013. Backend: resíduo `a(u) - L + N(u)` com SNES
    (`infrastructure/fenicsx/nonlinear.py`: `NewtonSolver`, `newton_options`; Jacobiano pelo
    UFL), também no transiente (`NewtonThetaStepper`; θ aplicado a `N`). Física linear segue no
    caminho linear (fatoração única). Newton parte do passo anterior > `initial` > palpite da
    física (calor: maior temperatura das condições). Manifesto: `newton_iterations`.
  - Calor: `eps*sigma*(T^4 - T_amb^4)` (σ = 5,670374419e-8). Verificação: MMS 2D com radiação
    **P1 2,09; P2 3,10**; parede 1D com radiação + convecção (rel 1e-9); resfriamento radiativo
    concentrado (CN: erro 0,012 K; Euler dt 0,1 s: 0,084 K, linear em dt).
  - **Achado de desempenho:** threads OpenMP/BLAS do MUMPS deixavam cada fatoração ~50× mais
    lenta. Backend resolve dentro de `single_threaded()` (`infrastructure/engine.py`, usa
    `threadpoolctl`, adicionado ao `environment.yml` e instalado no WSL), salvo se o usuário
    definir `OMP_NUM_THREADS`/`OPENBLAS_NUM_THREADS`/`MKL_NUM_THREADS`. Variável de ambiente não
    serve: o OpenBLAS carrega com o numpy, antes do `run`. Suíte de integração: 150 s → 13 s
    (série), 460 s → 55 s (`mpirun -n 2`); 20 testes de integração, 344 unitários.
  - Limitações: Newton sem continuação (palpite ruim pode divergir; mensagem sugere passo
    menor); radiação só para o ambiente (sem troca entre superfícies/fatores de forma).
- **Importação STEP/IGES/BREP pronta** (decisão do Jânio, 08/12/2026: "pode seguir com a
  importação STEP"), mesma branch, commit `f92e76a`. **ADR 0014 proposta, falta o Jânio aceitar.**
  - `geometry.source.cad`: Gmsh/OCC em metros (`Geometry.OCCTargetUnit = "M"`; BREP exige
    `unit`). Regiões = sólidos por nome CAD (nome do produto STEP, última parte do rótulo) ou
    `box`; contornos = faces externas por `plane`/`box` (Gmsh não importa nomes de face do STEP,
    e CADs quase nunca exportam). Sólidos encostados fragmentados (malha conforme); sobreposição,
    sólido sem região, seleção vazia/duplicada e face interna viram erro, em todos os ranks
    (`on_root` faz bcast). Relatório no manifesto (`geometry`) e na saída do `run`; `omphys cad
    FILE` lista sólidos e faces. `GmshMesher` despacha primitiva × CAD; `gmsh/common.py`.
  - Só 3D por enquanto. Exemplo `examples/thermal/layered_plate` (STEP gerado por
    `make_step.py`, que renomeia os produtos no texto) bate com a analítica (413,154 K), também
    com `mpirun -n 2`.
  - Achado: a unidade do OCC persiste no processo entre sessões do Gmsh (até para gravar);
    sempre definir antes de importar/gravar.
- **Trabalho em paralelo com agentes** (pedido do Jânio, 08/12/2026: "o que puder fazer em
  paralelo, faça, sem tarefas concorrentes"); integrado por cherry-pick, worktrees removidas:
  - `5a39001` validação: `ParameterSpec.needed_by_transient`; `omphys validate` acusa material
    sem `density`/`heat_capacity` em passo transiente.
  - `21666c3` saída P2: campo de grau ≠ geometria é interpolado para P1 no XDMF; min/max do
    manifesto vêm da solução completa.
  - `9271100` docs: página de teoria do calor e tutorial "first heat simulation".
  - `68cb543` Crank-Nicolson com partida de Rannacher (2 passos viram 4 meios-passos de Euler):
    erro na placa de Fourier com dt 0,02 s caiu de 0,047 K para 0,00016 K; taxa CN segue 2,00.
  - `f7703ef` achado da revisão dos docs: `2d_axisymmetric` era resolvido como 2D plano (sem
    peso r); agora o backend recusa com mensagem. Corrigidos textos do `copper_slab` (entra em
    regime no 1º passo de 5 s), caminho `\wsl$` e onde ficam as páginas de teoria dos módulos.
  - `28a66af` anotação do pint compatível com Python 3.11 (pint 0.25 é genérico; 0.26 não).
  - Tudo integrado: WSL 35 testes de integração (série 16 s; `mpirun -n 2` 63 s); Windows
    377 unitários; ruff, mypy, lint-imports e Sphinx `-W` limpos (08/12/2026).
- **Axissimétrico pronto** (decisão do Jânio, 08/12/2026: "pode seguir com o axissimétrico"),
  branch `feat/axisymmetric` (empilhada na `feat/transient-heat`), commit `44945a8`, com push.
  - `FenicsxContext.dx`/`ds` levam o peso 2πr em `2d_axisymmetric` (`WeightedMeasure`; x = r);
    `axisymmetric`, `radius`. Formulação declara `supports_axisymmetric = True` (calor declara);
    senão o backend recusa. Retângulo precisa estar em r ≥ 0. Nota na ADR 0013.
  - Verificação: MMS cilíndrico P1 2,09 / P2 3,06; cilindro maciço com fonte (P2 exato);
    parede de tubo (log): 9e-7 (P1) e 3e-9 (P2); cilindro aquecido pela lateral, transiente
    (subida 2qt/(ρcR), rel 1e-9). Exemplo `examples/thermal/pipe_insulation` (P1, malha 5 mm:
    305,633 K × 305,650 K exato). WSL 41 testes de integração (série e `mpirun -n 2`).
- **Trabalho autônomo da noite de 08/12/2026** (Jânio foi dormir e pediu "o máximo sem mim" e
  desligar o PC no fim). Pilha de branches (**todas com merge em 08/12/2026, PRs #11–#16**), cada uma
  sobre a anterior: `feat/transient-heat` → `feat/axisymmetric` → `fix/validation-line` →
  `feat/mesh-file` → `feat/tabulated-properties` → `feat/mesh-groups-listing` (topo; inclui o
  README atualizado e as correções da revisão). Não precisou de rebase: com merge commit no #10,
  a pilha já estava sobre a `main`.
  - Revisão independente por agente (só leitura) achou 3 problemas, corrigidos no topo: LaTeX
    `
ho` quebrado na teoria; unidade dos pontos de tabela não conferida (agora `omphys
    validate` acusa, p. ex. números sem unidade em temperatura); tamanho negativo de primitiva
    (podia pôr seção axissimétrica em r < 0). Sem erro de física, MPI ou camadas.
  - Estado final: 57 testes de integração (série e `mpirun -n 2`), 401 unitários, ruff, mypy,
    lint-imports e Sphinx `-W` limpos.
- **Localização dos erros de validação** (autônomo, 08/12/2026), branch `fix/validation-line`
  (empilhada na `feat/axisymmetric`), com push: parâmetro errado aponta a linha do próprio
  parâmetro (`...boundary_conditions[1].heat_transfer_coefficient`); erros de referência cruzada
  ganham linha e campo (`ProblemPath` no domínio, `ModelValidationError.paths`).
- **Malha Gmsh pronta (`.msh`)** (autônomo, 08/12/2026), branch `feat/mesh-file` (empilhada na
  `fix/validation-line`), com push: `geometry.source.mesh` lê `.msh` (formato 2 ou 4); grupos
  físicos viram regiões/contornos por nome (padrão: o nome da região; vários grupos por região),
  `unit` opcional; recusa célula sem região, contorno entre células (checado na malha dolfinx,
  `exterior_facet_indices`), elemento de 2ª ordem ou não simplex e r < 0 no axissimétrico.
  Nota na ADR 0014. 9 testes de integração (série e `mpirun -n 2`).
- `omphys cad FILE.msh` / `api.mesh_groups` listam os grupos físicos (branch
  `feat/mesh-groups-listing`, empilhada na `feat/tabulated-properties`, com push).
- **k(T) tabelado pronto** (autônomo, 08/12/2026), branch `feat/tabulated-properties`
  (empilhada na `feat/mesh-file`), com push: `material_tables`/`material_expression` no contexto
  (interpolação linear em UFL, constante fora da tabela); calor põe a condução em `nonlinear`
  quando k é tabelado. Kirchhoff (parede 1D) rel 3e-13 em 4 iterações; MMS P1 2,09 / P2 2,91;
  transiente → estacionário. ρ e c_p tabelados recusados (massa bilinear); `extrapolation: error`
  recusado. Nota na ADR 0013. Suíte completa: 56 testes de integração (série e `mpirun -n 2`),
  395 unitários.
- Pendências conhecidas (não feitas): condições e fluxos em faces internas (integrais `dS`);
  sondas (em andamento, ver tarefa 11).
- Próximo: tarefa 11 (benchmark código de referência; caso montado, faltam sondas e `compare.py`).
- [ ] Ainda a decidir com o Jânio (crítica de 08/12/2026): ADRs de expressões (espaço/tempo) e de
      composição de formas no acoplamento; avaliar ser solver dentro do FreeCAD FEM em vez de
      workbench próprio.
- [ ] No primeiro release: reservar `omphys` no PyPI e no conda-forge (livres em 08/12/2026).

