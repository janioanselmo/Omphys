# CLAUDE.md

Guia para o Claude Code trabalhar neste repositório. Leia antes de qualquer mudança.

## O que é o projeto

Omphys é um simulador multifísico open source para qualquer área STEM: um
**núcleo genérico** (`core/`, pacote `omphys`) sobre FEniCSx, ao qual se
acrescentam **módulos** (`modules/<nome>/`, pacotes `omphys-<nome>`) de física,
de acoplamento e de aplicação. O usuário descreve o problema em YAML; o projeto
monta e resolve as formas fracas.

Documento de projeto completo: `docs/explanation/architecture.md`.
Decisões: `docs/adr/` (0001–0056, 0058–0070 aceitas, sem 0057; em 13/12/2026: 0050, ferramentas open source de terceiros por
classe de licença; 0051, extensões do estudo de autovalores; 0052, condições periódicas;
0053, co-simulação com o preCICE; 0054, referências abertas; 0055, estudo de desempenho;
0056, versões do schema e migração; em 23/12/2026: 0058, estudos de sensibilidade; 0059, propriedades de fluidos reais com o CoolProp; 0060, malhas de outros programas; 0061, troca de uma espécie com uma forma imóvel; 0062, refinamento adaptativo da malha; em 24/12/2026: 0063, calor e espécies levados pelo escoamento; 0064, mecanismos de reação do Cantera; 0065, células de bateria com o PyBaMM; 0066, construtor de geometria na GUI; em 26/12/2026: 0067, documentos do FreeCAD; 0068, eletroporação de tecidos; 0069, eletrodos ligados e desligados durante a rodada; 0070, salto de solubilidade entre materiais).
**Pré-aprovação (Jânio, 09/12/2026; mantida depois da v1.0 em 13/12/2026: *"pode mesclar os PRs com CI verde"*, *"Libero a edição do CLAUDE.md"*):** *"até chegar a primeira versão, fica TUDO pré-aprovado!"*:
aceitar as sugestões, merge com CI verde e seguir em paralelo sem parar para perguntar.

## Situação atual

- **Fase 0 concluída:** monorepo, CI, Ruff, mypy strict, import-linter,
  pre-commit, docs Sphinx e sistema de módulos (manifest, registry, entry points,
  `omphys modules`).
- **Fase 1 concluída (08/12/2026):** tarefas 1–11; a 11, comparação com uma solução de referência independente, nos PRs #36 e #40.

### Onde paramos

**COMECE AQUI (26/12/2026), ORDEM:** (0) **1.2.0 publicada em 25/12/2026** (`INSTALLER_DISTRIBUTION`; 11 pacotes no PyPI; DOI 10.5281/zenodo.25628430); `[Unreleased]` já tem o construtor de geometria (etapas 1 a 3, #434, #436, #442 e #445), as recusas do escoamento no `validate`, o módulo `omphys-battery` (#437, #443, #444 e #448) e as simulações do `omphys-chemistry` (#438); **`CLOSED_FLOW_PIVOT`, antes de tudo:** a etiqueta `v1.3.0` existe, mas **nada foi publicado**; achado um erro raro e sem aviso no escoamento fechado; refazer a etiqueta com a correção (Jânio, 27/12/2026: *"pode refazer a etiqueta v1.3.0 com a correção"*); o lançamento parado foi cancelado; (1) **os requisitos que faltam, TODOS (Jânio, 26/12/2026)**; **marco (Jânio, 26/12/2026: *"pode seguir com esse marco dos 46 requisitos"*): versão com os 46 requisitos completos e `omphys-battery`, `omphys-chemistry` e `omphys-cosim` no PyPI; RF-06 feito (#482); os três módulos prontos para o lançamento (#494); faltam RF-30 (`OWN_GUI`: só a conferência à mão do Jânio; botões, instalador do Windows e acessibilidade feitos) e RNF-08 (`INSTALLER_DISTRIBUTION`: só o conda-forge); a versão sai sem esperar o conda-forge, com o RNF-08 parcial (Jânio, 26/12/2026: *"pode lançar a versão sem esperar o conda-forge"*); **a 1.3.0 sai depois que o Jânio conferir a interface e avisar (Jânio, 27/12/2026: *"pode lançar a 1.3.0 depois que eu conferir a interface"*)**; estes passam na frente dos outros tickets;** **sequência liberada pelo Jânio em 26/12/2026, cada PR revisado e mesclado com a CI verde, até 3 agentes juntos:** feitos as malhas a partir de imagens (RF-06; #460 e #482) e `PERIODIC_MPC` PR 5 (#462, fecha o RF-18), `BIO_MODULE` PR 3 (#461, fecha o RF-20), a escala dos BREP (#466) e as formas no `validate` (#468); `OWN_GUI` com vídeo e progresso no FreeCAD (#465; falta o Jânio conferir à mão); células da planilha do FreeCAD (#467, fecha o RF-33); em andamento com agentes (Jânio, 26/12/2026: *"Faça o máximo que puder, por favor de tickets"*): `FLOW_MODULE` (pivô nulo na cavidade fechada, ramo `fix/closed-flow-pivot`), `SOLID_MECHANICS_MODULE` (borracha com dilatação térmica feita, #555), `CONTACT_VECTOR_FIELDS`, `DYNAMICS_STUDIES` (trabalho das reações, ramo `feat/reaction-work`); feitos os três módulos no lançamento (#494), a camada dielétrica fina (#498), o contato mecânico (interface elástica, #495), o acoplamento `reactions` da química (#485) e as taxas que dependem da pressão (#504), os botões da GUI (#486) e o instalador dela para Windows (#487), e a acessibilidade (#497), a solubilidade na interface (#479 e #483, ADR 0070), `FLOW_MODULE` (recusas no `validate`, #475; acoplado ao calor, #526, #531 e #534; cubo 3D, #543) e a troca de eletrodos (ADR 0069, #477); feito em `PERIODIC_MPC`: formas, CAD e células curvas (#532 e #536); `ADAPTIVE_MESH_EXTRAS` (ramo `feat/adaptive-transient`); à noite, o Jânio faz o CHKDSK do C: e o teste de memória (tela azul de 26/12/2026); `BATTERY_PYBAMM`: causa do excesso de temperatura publicada (#470), mínimo do núcleo no `bump` (#471), pronto para o lançamento (#494); fora da sequência, `INSTALLER_DISTRIBUTION` (RNF-08, conda-forge e macOS); RF-32 (`.FCStd` sem o FreeCAD, #457; `FCSTD_READER` segue com a interface), RNF-07, RF-02 (malha `.xdmf`, #454) e RNF-10 (`omphys migrate`, #453) fechados em 26/12/2026; (2) `GUI_GEOMETRY_BUILDER`: etapas 1 a 3 feitas, falta o Jânio usar e conferir à mão; (3) `COSIM_PRECICE` continua na fila com o que falta (`omphys-cosim` pronto para o lançamento, #494); (4) `OWN_GUI`: roteiro feito pelo Jânio e prévia no PyPI; o que falta no ticket; (5) `INSTALLER_DISTRIBUTION`: receitas já com os sha256 da 1.2.0; (6) depois: o que falta em `FLOW_MODULE`, `ADAPTIVE_MESH_EXTRAS`, `EIGEN_SLEPC`, `SPECIES_PARTITION_TRAPS`, `ELECTROSTATICS_EXTRAS`, `CONTACT_VECTOR_FIELDS`, `SOLID_MECHANICS_MODULE`, `PERIODIC_MPC` (acoplados), `GEOMETRIC_ORDER_2_EXTRAS`; requisitos em 26/12/2026: 95,7 % só Done, 97,8 % com Partial = ½; (7) `ANTIVIRUS_FALSE_POSITIVES`: o que falta no ticket; (8) `THESIS_PEF_BENCHMARK`: comparar a 2b com a E4, log Nt e Vw máximo; (9) `INSTALLER_DISTRIBUTION`: `staged-recipes#36094`, `omphys-bio` e `omphys-runner` depois da aprovação; macOS; (10) `JOSS_PAPER`: por volta de 06/2027; `OPEN_REFERENCE_SOLVERS`, `SESSION_TOOLS`, `BIO_MODULE` e `PDE_MODULE`: o que falta em cada ticket. Resultados privados: `.claude/local/2026-12-11-noite/`, `.claude/local/2026-12-11-e3/`, `.claude/local/2026-12-12-ep/`, `.claude/local/2026-12-13-open-reference/`, `.claude/local/2026-12-13-pef/` e `.claude/local/2026-12-23-levas/` (fora do git). Worktrees só em `.claude/worktrees/` (Jânio, 09/12/2026: nada fora da pasta do Omphys).

- **Trabalho aberto mora só em [`governance/FILA.md`](governance/FILA.md)** (tickets com `id`, origem,
  **Falta:**, estado `ABERTO` / `AGUARDA-AUTOR` / `FECHADO`). Regras: `governance/README.md`. O
  histórico das sessões até 08/12/2026 está em `governance/HISTORICO.md` (registro, não fila).
- Medir em vez de confiar neste texto: `uv run python scripts/session.py resume`.
- Cada item da ORDEM acima cita o ticket que o carrega; trabalho sem ticket ganha ticket antes. O
  portão (`scripts/session.py check`, também no CI) reprova ORDEM sem ticket ou com ticket fechado.

### Para recomeçar

Sessão nova: `/retomar`. Para trocar de sessão no meio do dia, com tudo na `main`: só `/clear` e
`/retomar`. No fim do dia (ou com trabalho fora da `main`): `/fechar`, depois `/clear` e `/retomar`.

- **Fechamento contínuo:** ticket que termina fecha no mesmo commit da mudança, com a prova
  (`governance/README.md` §3).
- **Regra de sessão (Jânio, 08/12/2026):** quando a conversa ficar muito grande (já resumida uma
  vez, ~3 PRs ou paralelos concluídos), registrar, encerrar e abrir chat novo.
- **Encerramento por último (Jânio, 08/12/2026):** o `/fechar` completo demora; no meio do
  dia, se cada PR já levou fila e ORDEM (fechamento contínuo) e nada está fora da `main`, basta
  `scripts/session.py check` e `/clear` + `/retomar`. O `/fechar` (verificação completa, memória,
  limpeza de worktrees) fica para o fim do dia. Ele não envia nada ao Overleaf (isso é dos artigos).
- **Paralelo (Jânio, 08/12/2026):** o que puder ser feito em paralelo, fazer com agentes em
  worktrees, sem tarefas concorrentes (arquivos distintos); `CLAUDE.md` e `governance/` só a
  sessão principal edita.

### Fatos do ambiente

- Repositório **público**: https://github.com/janioanselmo/Omphys; docs:
  https://janioanselmo.github.io/Omphys/ (o Pages diferencia maiúsculas; `/omphys/` dá 404).
- **`main` protegida:** só por PR com os checks verdes (lint, unit 3.12/3.13/3.14, integração),
  também para administradores; sem force-push. Ao mudar a matriz do Python, atualizar os checks
  exigidos (Settings → Branches).
- **FEniCSx no WSL2** (Ubuntu 26.04): micromamba em `~/.local/bin`, ambiente `omphys` em
  `~/micromamba` (dolfinx 0.11.0, MPICH, Gmsh, PyVista). Recriar: `bash scripts/setup-wsl.sh`.
  Rodar: `~/.local/bin/micromamba run -n omphys <comando>`. O ambiente tem o `core` e todos os
  módulos instalados em modo editável a partir deste checkout (09/12/2026): num worktree, usar
  `PYTHONPATH` apontando para o `core/src` e os `modules/*/src` dele.
- **MPI no CI:** `UCX_TLS=self,sm,tcp` (o UCX do MPICH tentava a placa RDMA de runners da Azure).
- **Threads:** o backend resolve dentro de `single_threaded()` (MUMPS com OpenMP/BLAS ficava ~50×
  mais lento), salvo se o usuário definir `OMP_NUM_THREADS` e afins.
- **uv no Windows:** usar `UV_SYSTEM_CERTS=1`; sem ela, baixar do PyPI dá `invalid peer
  certificate: UnknownIssuer` (medido em 24/12/2026, uv 0.13.13). Substitui `UV_NATIVE_TLS`, obsoleta.
- **Código de referência comercial** instalado nesta máquina (licença do Jânio), só para validação
  interna; detalhes de uso em `.claude/local/2026-12-12-referencia-interna/` (fora do git).
- **Manutenção (ADR 0016):** Python ≥ 3.12; Actions fixadas por SHA; Dependabot; pilha FEM
  travada em `environment.yml` + `conda-lock.yml`; `lock-refresh.yml` mensal; `release.yml` (tag
  `vX.Y.Z` → PyPI + GitHub/Zenodo). Passo a passo: `docs/how-to/maintain-and-update.md`.

## Comandos

```bash
uv sync                        # instala núcleo, módulos e ferramentas
uv run pytest                  # testes (unitários não precisam do dolfinx)
uv run pytest -m integration   # precisa do motor FEM (conda ou Docker)
uv run ruff check . --fix && uv run ruff format .
uv run mypy
uv run lint-imports            # regras de camada DDD
uv run omphys modules
uv run sphinx-build -W -b html docs docs/_build/html   # requer: uv sync --group docs
```

Rode `ruff`, `mypy`, `lint-imports` e `pytest` antes de considerar qualquer tarefa pronta.

## Regras invioláveis

1. **Camadas (hexagonal):** `interfaces → infrastructure → application → domain`.
   - `domain/` é Python puro: sem I/O e sem importar dolfinx, ufl, basix,
     petsc4py, mpi4py, gmsh, FreeCAD, yaml, pydantic ou typer.
   - `application/` define portas (`typing.Protocol`) e casos de uso; não importa infraestrutura.
   - `infrastructure/` implementa as portas; importa bibliotecas pesadas **dentro
     das funções** (import tardio), para o pacote instalar sem elas.
   - `interfaces/` é a raiz de composição (CLI, API); única camada que liga adaptadores a casos de uso.
   - Essas regras estão em `pyproject.toml` (`[tool.importlinter]`). Não as afrouxe para fazer um teste passar.
2. **Núcleo não conhece física concreta.** `core/` nunca importa `omphys_<módulo>`.
   Física nova = módulo novo.
3. **Tipos de módulo:** `PHYSICS` não depende de nenhum módulo; `COUPLING` depende
   só de `PHYSICS`; `APPLICATION` depende de `PHYSICS` ou `COUPLING`.
4. **Formas fracas** ficam em `modules/<nome>/src/omphys_<nome>/infrastructure/fenicsx/`,
   nunca no domínio.
5. **Unidades explícitas** em toda grandeza física (pint), convertidas para SI na
   fronteira do domínio (ADR 0005). Docstrings informam a unidade.
6. **Verificação obrigatória:** toda física tem teste MMS (taxa de convergência)
   e pelo menos uma solução analítica.
7. **Estilo:** PEP 8 via Ruff (99 colunas), docstrings NumPy, código e nomes em
   inglês, objetos de valor `@dataclass(frozen=True, slots=True)`.
8. **Commits:** Conventional Commits. Mudança estrutural → novo ADR em `docs/adr/`.
9. **Referências comerciais só internas (Jânio, 12/12/2026):** códigos comerciais podem ser usados
   para validar, em cópias, com os resultados em `.claude/local/` e `*.local.yaml`; o nome do
   produto nunca aparece em nada público (código, docs, `CLAUDE.md`, `governance/`, commits, PRs,
   releases). No público: "an independent reference solution", só diferenças relativas.

## Estrutura

```text
core/src/omphys/
  domain/          shared, geometry, materials, physics, coupling, study, results, verification, modules
  application/     ports/, use_cases/, dto/
  infrastructure/  plugins/ (pronto), fenicsx/, gmsh/, freecad/, io/, material_db/
  interfaces/      cli/, api.py
modules/heat/      módulo de referência (manifest pronto, física a implementar)
modules/<outros>/  apenas README com o plano
integrations/freecad_workbench/   fase 4
data/materials/    um YAML por material, com unidade e referência
docs/              Sphinx + MyST, Diátaxis, ADRs
```

## Próximas tarefas (fase 1)

Faça em pequenos PRs, nesta ordem, cada um com testes:

1. ✅ `domain/shared`: `Quantity` (valor + unidade via pint, conversão para SI) e identificadores.
   Adicionar `pint` às dependências do núcleo. Decidir em ADR se pint pode ser
   importado no domínio (recomendado: sim, é uma biblioteca pura) e ajustar o import-linter.
2. ✅ `domain/geometry`: `Region`, `Boundary`, `Geometry`, `MeshSpec`.
3. ✅ `domain/materials`: `Property`, `PropertyModel` (constante, tabelado), `Reference`, `Material`.
4. ✅ `domain/physics`: abstrações `PhysicsInterface`, `BoundaryCondition`, `Source`, `FieldVariable`.
5. ✅ `domain/study` + `domain/model.py`: `Study`, `Stationary`, `Transient`, `SimulationModel`
   (agregado raiz que valida as referências cruzadas).
6. ✅ `application/dto`: schema Pydantic v2 do YAML (`schema_version: 1`) e conversão para o domínio;
   `use_cases/validate_model.py`; comando `omphys validate`.
7. ✅ `application/ports`: `GeometryMesher`, `SolverBackend`, `ManifestWriter` (caminho de ponta a ponta).
8. ✅ `infrastructure/gmsh`: primitivas e CAD (STEP/IGES/BREP; regiões por nome, contornos por
   plano/caixa, relatório RF-31; ADR 0014 proposta). STL e `.FCStd` ficam para a fase 2.
9. ✅ `modules/heat`: `HeatTransfer` no domínio + formulação FEniCSx (estacionária e transiente) + teste MMS
   (P1 → 2,09, P2 → 3,10) + analíticas 1D/2D/3D. Job `integration` no CI. Transiente: MMS no tempo (Euler 1,01; CN 2,00), Fourier e limite estacionário.
   Radiação (Newton): MMS P1 2,09 / P2 3,10, parede 1D e resfriamento concentrado.
10. ✅ `infrastructure/fenicsx` + `infrastructure/io`: `omphys run` de ponta a ponta, saída XDMF e manifesto da execução.
11. ✅ Benchmark de comparação cruzada com o código de referência (`benchmarks/validation/heat_plate_reference`,
    PRs #36 e #40): dentro da dispersão do próprio código de referência em temperaturas, pontos, linha e fluxos.

## Decisões pendentes (confirmar com o autor antes de fixar)

Estão na fila, com estado `AGUARDA-AUTOR` (`governance/FILA.md`; `scripts/session.py resume` lista).

## Decisões tomadas

- Nome: **Omphys** (Jânio, 08/12/2026; ADR 0011). Nome de exibição "Omphys"; pacotes, imports,
  CLI e grupo de entry points em minúsculas (`omphys`, `omphys-<módulo>`, `omphys_<módulo>`).
- Licença: **BSD-3-Clause** (Jânio, 08/12/2026; ADR 0007), aceita sem consultar a universidade.
  Se a universidade pedir mudança, registrar em uma nova ADR que substitui a 0007.
