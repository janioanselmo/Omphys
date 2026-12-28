# CLAUDE.md

Guia para o Claude Code trabalhar neste repositório. Leia antes de qualquer mudança.

## O que é o projeto

Omphys é um simulador multifísico open source para qualquer área STEM: um
**núcleo genérico** (`core/`, pacote `omphys`) sobre FEniCSx, ao qual se
acrescentam **módulos** (`modules/<nome>/`, pacotes `omphys-<nome>`) de física,
de acoplamento e de aplicação. O usuário descreve o problema em YAML; o projeto
monta e resolve as formas fracas.

Documento de projeto completo: `docs/explanation/architecture.md`.
Decisões: `docs/adr/` (0001–0056, 0058–0074 aceitas, sem 0057; em 13/12/2026: 0050, ferramentas open source de terceiros por
classe de licença; 0051, extensões do estudo de autovalores; 0052, condições periódicas;
0053, co-simulação com o preCICE; 0054, referências abertas; 0055, estudo de desempenho;
0056, versões do schema e migração; em 23/12/2026: 0058, estudos de sensibilidade; 0059, propriedades de fluidos reais com o CoolProp; 0060, malhas de outros programas; 0061, troca de uma espécie com uma forma imóvel; 0062, refinamento adaptativo da malha; em 24/12/2026: 0063, calor e espécies levados pelo escoamento; 0064, mecanismos de reação do Cantera; 0065, células de bateria com o PyBaMM; 0066, construtor de geometria na GUI; em 26/12/2026: 0067, documentos do FreeCAD; 0068, eletroporação de tecidos; 0069, eletrodos ligados e desligados durante a rodada; 0070, salto de solubilidade entre materiais; em 27/12/2026: 0071, malha adaptativa em transiente; 0072, alta frequência; em 28/12/2026: 0073, textos em outras línguas; 0074, atualização do programa instalado).
**Pré-aprovação (Jânio, 09/12/2026; mantida depois da v1.0 em 13/12/2026: *"pode mesclar os PRs com CI verde"*, *"Libero a edição do CLAUDE.md"*):** *"até chegar a primeira versão, fica TUDO pré-aprovado!"*:
aceitar as sugestões, merge com CI verde e seguir em paralelo sem parar para perguntar.

## Situação atual

- **Fase 0 concluída:** monorepo, CI, Ruff, mypy strict, import-linter,
  pre-commit, docs Sphinx e sistema de módulos (manifest, registry, entry points,
  `omphys modules`).
- **Fase 1 concluída (08/12/2026):** tarefas 1–11; a 11, comparação com uma solução de referência independente, nos PRs #36 e #40.

### Onde paramos

<<<<<<< HEAD
**COMECE AQUI (28/12/2026), ORDEM:** (0) **1.4.0 publicada em 28/12/2026** (etiqueta em `55cd575d`, na `main`; 14 pacotes no PyPI; DOI 10.5281/zenodo.25706718; avisos nas notas da 1.0.0 à 1.4.0); requisitos: os 46 completos (28/12/2026; o RNF-08 passou a pedir instaladores próprios, por decisão do Jânio, e o conda-forge ficou como extra, `INSTALLER_DISTRIBUTION`); (1) `GUI_USABILITY`: 1.4.0 instalada no PC do Jânio (interface, motor e atalho; a 1.3.1 foi removida); o atalho do Menu Iniciar sumiu ao remover a antiga, de causa desconhecida (não se repetiu na CI); a partir da próxima versão, um só atalho, `Omphys`, que segue a versão instalada (#675); (2) em 28/12/2026, à noite, um agente: `fix/radiation-rays` (`RADIATION_RAYS_STRAIGHT`, plano em `.claude/local/2026-12-28-raios/`); na mescla automática ou já na `main`, conferir: #662, #663 e #664; seguir por: `GUI_USABILITY` (janela nova e em português na `main`, #624 a #653), `EM_HIGH_FREQUENCY_MODULE` (ADR 0072 completa; propriedades da onda com a temperatura, #671; depois, campo distante), `SOLID_MECHANICS_MODULE` (forma mista em grupo monolítico, #641; pressão errada de corpo preso, já em versões publicadas, corrigida no #658; Jacobiano axissimétrico, #662 e #672), `SPECIES_COUPLINGS` (empuxo pela concentração na `main`, #646; variáveis de estado implícitas com o escoamento, #655; Lewis 100, #659), `EIGEN_SLEPC` (`pde` amortecida com pré-tensão, #663) e `FLOW_MODULE` (componentes de vetores em expressões, #664); (3) `AUTO_UPDATE`: ADR 0074 aceita em 28/12/2026 (sim às cinco perguntas), parte 1 na `main` (#668), parte 3 na `main` (#675), parte 2 na `main` (#674), parte 4 na `main` (#677); parte 5 (botão) na `main` (#680); parte 6 na `main` (#683): atualizador completo; chaves criadas (#687) e imutabilidade das releases ligada em 28/12/2026; sai na próxima versão; respostas do Jânio: o rascunho do artigo (#620, `JOSS_PAPER`) e o que mudaria na janela nova; sem pressa, malha que muda no tempo (`ADAPTIVE_MESH_EXTRAS`, opção B da ADR 0071); e, do Jânio, CHKDSK do C: e teste de memória (tela azul de 26/12/2026), mensagem aos autores do DaRUS (`.claude/local/2026-12-26-darus/`); (4) `INSTALLER_DISTRIBUTION`: receitas com os sha256 da 1.4.0; acompanhar `staged-recipes#36094` e, depois da aprovação, os outros pacotes; (5) depois: `FLOW_MODULE`, `COSIM_PRECICE`, `SOLID_MECHANICS_MODULE`, `CONTACT_VECTOR_FIELDS`, `PERIODIC_MPC`, `EIGEN_SLEPC`, `PDE_MODULE`, `SPECIES_PARTITION_TRAPS`, `RADIATION_RAYS_STRAIGHT` (com o sim do Jânio), `GUI_GEOMETRY_BUILDER`, `BIO_MODULE`, `OPEN_REFERENCE_SOLVERS`; (6) `THESIS_PEF_BENCHMARK`: comparar a 2b com a E4, log Nt e Vw máximo; (7) `JOSS_PAPER`: por volta de 06/2027. Resultados privados: `.claude/local/2026-12-11-noite/`, `.claude/local/2026-12-11-e3/`, `.claude/local/2026-12-12-ep/`, `.claude/local/2026-12-13-open-reference/`, `.claude/local/2026-12-13-pef/` e `.claude/local/2026-12-23-levas/` (fora do git). Worktrees só em `.claude/worktrees/` (Jânio, 09/12/2026: nada fora da pasta do Omphys).
=======
**COMECE AQUI (28/12/2026), ORDEM:** (0) **1.4.0 publicada em 28/12/2026** (etiqueta em `55cd575d`, na `main`; 14 pacotes no PyPI; DOI 10.5281/zenodo.25706718; avisos nas notas da 1.0.0 à 1.4.0); requisitos: os 46 completos (28/12/2026; o RNF-08 passou a pedir instaladores próprios, por decisão do Jânio, e o conda-forge ficou como extra, `INSTALLER_DISTRIBUTION`); (1) `GUI_USABILITY`: 1.4.0 instalada no PC do Jânio (interface, motor e atalho; a 1.3.1 foi removida); o atalho do Menu Iniciar sumiu ao remover a antiga, de causa desconhecida (não se repetiu na CI); a partir da próxima versão, um só atalho, `Omphys`, que segue a versão instalada (#675); (2) nenhum agente em andamento (28/12/2026, à noite, tudo na `main`); na mescla automática ou já na `main`, conferir: #662, #663 e #664; seguir por: `GUI_USABILITY` (janela nova e em português na `main`, #624 a #653), `EM_HIGH_FREQUENCY_MODULE` (ADR 0072 completa; propriedades da onda com a temperatura, #671; depois, campo distante), `SOLID_MECHANICS_MODULE` (forma mista em grupo monolítico, #641; pressão errada de corpo preso, já em versões publicadas, corrigida no #658; Jacobiano axissimétrico, #662 e #672), `SPECIES_COUPLINGS` (empuxo pela concentração na `main`, #646; variáveis de estado implícitas com o escoamento, #655; Lewis 100, #659), `EIGEN_SLEPC` (`pde` amortecida com pré-tensão, #663) e `FLOW_MODULE` (componentes de vetores em expressões, #664); (3) `AUTO_UPDATE`: ADR 0074 aceita em 28/12/2026 (sim às cinco perguntas), parte 1 na `main` (#668), parte 3 na `main` (#675), parte 2 na `main` (#674), parte 4 na `main` (#677); parte 5 (botão) na `main` (#680); parte 6 na `main` (#683): atualizador completo, à espera só das duas chaves do Jânio; respostas do Jânio: o rascunho do artigo (#620, `JOSS_PAPER`) e o que mudaria na janela nova; sem pressa, malha que muda no tempo (`ADAPTIVE_MESH_EXTRAS`, opção B da ADR 0071); e, do Jânio, CHKDSK do C: e teste de memória (tela azul de 26/12/2026), mensagem aos autores do DaRUS (`.claude/local/2026-12-26-darus/`); (4) `INSTALLER_DISTRIBUTION`: receitas com os sha256 da 1.4.0; acompanhar `staged-recipes#36094` e, depois da aprovação, os outros pacotes; (5) depois: `FLOW_MODULE`, `COSIM_PRECICE`, `SOLID_MECHANICS_MODULE`, `CONTACT_VECTOR_FIELDS`, `PERIODIC_MPC`, `EIGEN_SLEPC`, `PDE_MODULE`, `SPECIES_PARTITION_TRAPS`, `RADIATION_RAYS_STRAIGHT` (com o sim do Jânio), `GUI_GEOMETRY_BUILDER`, `BIO_MODULE`, `OPEN_REFERENCE_SOLVERS`; (6) `THESIS_PEF_BENCHMARK`: comparar a 2b com a E4, log Nt e Vw máximo; (7) `JOSS_PAPER`: por volta de 06/2027. Resultados privados: `.claude/local/2026-12-11-noite/`, `.claude/local/2026-12-11-e3/`, `.claude/local/2026-12-12-ep/`, `.claude/local/2026-12-13-open-reference/`, `.claude/local/2026-12-13-pef/` e `.claude/local/2026-12-23-levas/` (fora do git). Worktrees só em `.claude/worktrees/` (Jânio, 09/12/2026: nada fora da pasta do Omphys).
>>>>>>> origin/main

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
