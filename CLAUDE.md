# CLAUDE.md

Guia para o Claude Code trabalhar neste repositório. Leia antes de qualquer mudança.

## O que é o projeto

Omphys é um simulador multifísico open source para qualquer área STEM: um
**núcleo genérico** (`core/`, pacote `omphys`) sobre FEniCSx, ao qual se
acrescentam **módulos** (`modules/<nome>/`, pacotes `omphys-<nome>`) de física,
de acoplamento e de aplicação. O usuário descreve o problema em YAML; o projeto
monta e resolve as formas fracas.

Documento de projeto completo: `docs/explanation/architecture.md`.
Decisões: `docs/adr/` (0001–0012).

## Situação atual

- **Fase 0 concluída:** monorepo, CI, Ruff, mypy strict, import-linter,
  pre-commit, docs Sphinx e sistema de módulos (manifest, registry, entry points,
  `omphys modules`).
- **Próxima: fase 1** (veja "Próximas tarefas" abaixo).

### Onde paramos (08/12/2026)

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
  válidas, e sem número de linha.
- **Ambiente FEniCSx pronto no WSL2** (08/12/2026): Ubuntu 26.04, micromamba 2.10 em
  `~/.local/bin`, ambiente `omphys` em `~/micromamba` (dolfinx 0.11.0, MPICH, Gmsh, PyVista).
  Teste de fumaça: condução 1D com fonte bate com a analítica (erro ~1e-12 K) e Gmsh → dolfinx
  funciona, também com `mpirun -n 2`. No WSL o TLS funciona sem ajuste. Recriar: `bash
  scripts/setup-wsl.sh`. Rodar: `~/.local/bin/micromamba run -n omphys <comando>`.
- Nesta máquina Windows, o `uv` só baixa pacotes com `UV_NATIVE_TLS=1`
  (erro `invalid peer certificate: UnknownIssuer` sem ela).

### Para recomeçar

Sessão nova: digite `/retomar`. Para encerrar uma sessão: `/fechar`, depois `/clear` e `/retomar`.

- PR #9 (ambiente WSL2 + job `integration` no CI) **com merge em 08/12/2026**.
- **Em andamento: caminho mínimo de ponta a ponta** (decisão do Jânio, 08/12/2026: "monte o
  caminho mínimo de ponta a ponta"; absorve as tarefas 7–10), branch `feat/end-to-end-heat`,
  commit WIP. Escopo: primitivas Gmsh (intervalo, retângulo, caixa com lados nomeados) → calor
  **estacionário linear** (temperatura, fluxo, convecção, fonte) → XDMF + `manifest.json` →
  `omphys run`. Transiente, radiação (não linear) e CAD ficam para depois.
  - Feito (passa em ruff, mypy, lint-imports e pytest, **ainda não rodado no WSL**):
    - `application/ports/simulation.py`: `GeometryMesher`, `SolverBackend`, `ManifestWriter`,
      `MeshedGeometry`, `SolveResult`, `FieldSummary`, `SimulationError`;
    - `application/use_cases/run_model.py`: `run_model` (valida → malha → resolve → manifesto,
      com hash SHA-256 do modelo); `ValidationReport` ganhou `document` e `data`;
    - `infrastructure/gmsh/primitives.py`: `GmshPrimitiveMesher`, `parse_source` (formato de
      `geometry.source`: `primitive`, `size`, `origin`, `sides: {nome: xmin|...}`);
    - `infrastructure/fenicsx/context.py` (`FenicsxContext`, `LinearForms`,
      `FenicsxFormulation`) e `backend.py` (`FenicsxSolverBackend`, grupo de entry points
      `omphys.fenicsx`, `load_formulation`, `petsc_options`);
    - `infrastructure/io/manifest.py`: `JsonManifestWriter` (só o rank 0 grava);
    - `modules/heat/.../infrastructure/fenicsx/formulation.py`: `HeatFenicsxFormulation(degree)`
      e `HEAT_FENICSX`, publicado em `omphys.fenicsx` no `pyproject.toml` do módulo;
    - overrides do mypy para dolfinx, ufl, gmsh, numpy e outros (não têm stubs; vêm do conda).
  - Falta, nesta ordem:
    - [x] `interfaces/api.py`: `run(path, output_dir, material_folders)`; CLI `omphys run MODEL
          [-o DIR] [-m DIR]` (saída padrão `results/<name do modelo>` ao lado do arquivo;
          Jânio autorizou em 08/12/2026).
          Sem motor FEM, `infrastructure/engine.py` (`engine_missing`) troca o ImportError por
          uma mensagem que explica como instalar. Testes em `tests/unit/interfaces/test_run.py`
          (08/12/2026);
    - [x] `copper_slab` no formato novo de `geometry.source` (continua transiente; roda quando
          houver transiente) e exemplo estacionário `examples/thermal/steel_wall` (aço AISI 304,
          L = 10 cm, 200 °C × convecção h = 50 W/(m²·K) a 20 °C; analítica q = 6738,69 W/m²,
          T(L) = 154,774 °C, no README do exemplo). `tests/unit/test_examples.py` valida todos
          os exemplos e o `parse_source` de cada um (08/12/2026);
    - [x] testes unitários (sem dolfinx): `run_model` com dublês, `parse_source` (erros),
          `petsc_options`, `load_formulation`, `JsonManifestWriter`, a formulação ser
          importável e publicada (338 testes, 08/12/2026);
    - [x] testes de integração em `modules/heat/tests/integration/` (9 testes, passam em série e
          com `mpirun -n 2` no WSL, 08/12/2026): `omphys run` × analítica (temperatura +
          convecção em 1D, 2D e 3D; fluxo + convecção; fonte entre temperaturas fixas) e MMS 2D
          com convecção, usando as formas da formulação + fonte e dados manufaturados (YAML
          ainda não tem expressões). Taxas L2 medidas: **P1 2,09; P2 3,10**. Bugs achados e
          corrigidos: lados do Gmsh pelo centro de massa (bounding box do OCC tem folga ~1e-7);
          corrida do `manifest.json` em MPI (barreira no gravador); CLI imprimia em cada
          processo (agora só no rank 0); manifesto passou a listar o `.h5`.
          Observação: `mesh.max_size` maior que o padrão do Gmsh (~1/10 do domínio) não muda a
          malha (é só teto).
    - [x] rodado no WSL: `steel_wall` com `mpirun -n 2` bate com a analítica (T(L) =
          427,924 K). Resultado em `examples/thermal/steel_wall/results/steel_wall/`
          (ignorado pelo git). **Falta o Jânio abrir no ParaView** (`steady_heat.xdmf`).
    - [ ] ADR 0013: formulações publicadas por entry point `omphys.fenicsx` e `FenicsxContext`
          (citada no docstring de `infrastructure/fenicsx/__init__.py`);
    - [ ] docs: `docs/reference/model-file.md` (seção `geometry.source`), how-to "run a model",
          CHANGELOG; marcar as tarefas 7–10 aqui; PR.
- [ ] Ainda a decidir com o Jânio (crítica de 08/12/2026): ADRs de expressões (espaço/tempo) e de
      composição de formas no acoplamento; avaliar ser solver dentro do FreeCAD FEM em vez de
      workbench próprio.
- [ ] No primeiro release: reservar `omphys` no PyPI e no conda-forge (livres em 08/12/2026).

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
7. `application/ports`: `GeometrySource`, `MeshGenerator`, `SolverBackend`, `ResultWriter`.
8. `infrastructure/gmsh`: primitivas e importação STEP preservando nomes (RF-31).
9. `modules/heat`: `HeatTransfer` no domínio + formulação FEniCSx + teste MMS (P1 → taxa L2 ≈ 2, P2 → ≈ 3)
   + condução 1D analítica. Habilitar o job `integration` no CI.
10. `infrastructure/fenicsx` + `infrastructure/io`: `omphys run` de ponta a ponta, saída XDMF e manifesto da execução.
11. Benchmark de comparação cruzada com um caso COMSOL fornecido pelo autor.

## Decisões pendentes (confirmar com o autor antes de fixar)

- Idioma da documentação: inglês para docs públicas; `architecture.md` e este arquivo estão em português.

## Decisões tomadas

- Nome: **Omphys** (Jânio, 08/12/2026; ADR 0011). Nome de exibição "Omphys"; pacotes, imports,
  CLI e grupo de entry points em minúsculas (`omphys`, `omphys-<módulo>`, `omphys_<módulo>`).
- Licença: **BSD-3-Clause** (Jânio, 08/12/2026; ADR 0007), aceita sem consultar a universidade.
  Se a universidade pedir mudança, registrar em uma nova ADR que substitui a 0007.
