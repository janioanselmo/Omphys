# Documento de arquitetura (v0.1)

*Simulador multifísico open source para STEM. Autor: Jânio Anselmo. Versão de 6 dez. 2026;
atualizado em 09/12/2026 com a situação do repositório.*
*Documento vivo: mudanças estruturais entram como ADR em `docs/adr/`.*

## Resumo

O projeto é um simulador multifísico open source para qualquer área STEM: um
núcleo genérico sobre um motor de elementos finitos existente (FEniCSx), ao qual
se acrescentam módulos de física, de acoplamento e de aplicação para cobrir
áreas diversas (térmica, elétrica, mecânica, química, biomédica e outras). É
organizado em DDD com arquitetura hexagonal, código Python seguindo a PEP 8 e
documentação no formato Diátaxis.

Requisitos completos não se fecham de uma vez em software científico; eles
amadurecem com os primeiros casos reais. Por isso este documento é vivo e cada
decisão estrutural vira um ADR.

**Nome:** "OpenSim" já é um software consagrado de biomecânica (Stanford) e
"MPhys" já é uma biblioteca multifísica do ecossistema OpenMDAO. O nome definitivo é
**Omphys** (ADR 0011, 08/12/2026); os pacotes Python continuam `omphys`.

## Visão e escopo

Permitir que estudantes e pesquisadores de qualquer área STEM montem, rodem e
validem simulações multifísicas descrevendo o problema em um arquivo de
configuração, sem escrever formas fracas, com resultados reprodutíveis e
rastreáveis. A cobertura cresce por módulos: cada nova área entra como um
pacote que se registra no núcleo, sem alterá-lo.

**Público-alvo**

- Estudantes e pesquisadores de engenharias (elétrica, mecânica, química, civil,
  biomédica), física, geociências e áreas afins que hoje dependem de licença comercial.
- Desenvolvedores de métodos numéricos e grupos de pesquisa que querem publicar
  um módulo da sua área sobre uma base comum.
- Professores que precisam de casos didáticos reprodutíveis.

**Níveis de pacote**

| Nível | O que é | Exemplos |
| --- | --- | --- |
| Núcleo | Geometria, malha, materiais, estudos, solvers, resultados, verificação, registro de módulos. Não conhece nenhuma física específica | `omphys` |
| Módulos de física | Uma equação de campo genérica, com suas condições de contorno | Transferência de calor, correntes elétricas, mecânica dos sólidos, transporte de espécies, PDE em forma de coeficientes |
| Módulos de acoplamento | Termos que ligam físicas | Aquecimento Joule, expansão térmica, dano térmico |
| Módulos de aplicação | Físicas, acoplamentos, materiais e exemplos de uma área | Biomédico (biocalor, eletroporação), eletrônica (aquecimento de PCB, piezeletricidade), geociências (meio poroso) |

**Cobertura da v1.0**

- Física: transferência de calor, correntes elétricas e eletrostática, mecânica
  dos sólidos (elástica linear e hiperelástica), transporte de espécies e PDE em
  forma de coeficientes.
- Acoplamentos: aquecimento Joule, expansão térmica, propriedades dependentes de temperatura ou campo.
- Primeiro módulo de aplicação: biomédico, onde já existem casos reais e dados de comparação.

**Depois da v1.0** (conforme demanda e colaboradores): escoamento laminar,
magnetostática e correntes parasitas, acústica, piezeletricidade, eletroquímica
e meios porosos.

**Fora do escopo**

- Igualar as suítes multifísicas comerciais em abrangência: a cobertura cresce módulo a módulo, cada um com verificação própria.
- CAD paramétrico próprio: a geometria vem do Gmsh, de arquivos CAD ou do FreeCAD.
- CFD turbulento e de alto desempenho: quem precisar acopla com OpenFOAM via preCICE.
- Interface gráfica própria antes da v1.0 (o workbench do FreeCAD cumpre esse papel antes).
- Suporte nativo a Windows: o caminho oficial é WSL2 ou Docker.

## Requisitos funcionais

Prioridade: M = obrigatório, S = desejável, C = se der tempo.

Estado: Done (feito, com teste), Partial (em parte; o que falta está na célula) ou Missing
(ausente), conferido no código e nos testes da `main` em 13/12/2026; percentuais em "Estado
medido", no fim dos requisitos não funcionais.

| ID | Contexto | Requisito | Prior. | Fase | Estado | Prova (conferida no código em 13/12/2026) |
| --- | --- | --- | --- | --- | --- | --- |
| RF-01 | Geometria | Gerar geometrias primitivas (caixa, cilindro, esfera, união e subtração) via Gmsh, em 1D, 2D, 2D axissimétrico e 3D | M | 1 | Done | PRs #12, #56, #244 (ADR 0046); `core/tests/unit/infrastructure/test_gmsh_primitives.py`, `core/tests/integration/test_gmsh_csg.py`, `modules/heat/tests/integration/test_heat_axisymmetric.py`; `docs/how-to/build-a-geometry-from-shapes.md` |
| RF-02 | Geometria | Importar malhas (.msh, .xdmf) e geometrias CAD em STEP, IGES, BREP e STL (OpenCASCADE, pelo Gmsh) | M | 1 | Done | .msh (#14), .xdmf (#454), STEP/IGES/BREP (#11, #43), STL (#45): `core/tests/unit/infrastructure/test_gmsh_meshfile.py`, `test_xdmf_mesh.py`, `test_gmsh_cad.py`, `test_gmsh_stl.py`, `core/tests/integration/test_xdmf_meshes.py`; `docs/reference/model-file.md` (Geometry source) |
| RF-03 | Geometria | Nomear regiões e contornos por tags físicas, usados em todo o modelo | M | 1 | Done | PR #14, ADR 0014; `core/tests/unit/domain/test_geometry.py`, `core/tests/unit/domain/test_model.py`; `docs/reference/model-file.md` |
| RF-04 | Geometria | Relatório de qualidade de malha | S | 2 | Done | `infrastructure/gmsh/quality.py` (SICN e gamma, por região, piores células, limiar 0,1 em `MESH_QUALITY_WARNING`) no manifesto (`mesh.quality`), no aviso do `omphys run` e no `omphys mesh --quality`, PR #332; `core/tests/integration/test_gmsh_mesh_quality.py`, `core/tests/unit/application/test_mesh_quality.py`, `test_heat_end_to_end.py::test_manifest_records_the_mesh_quality`; `mesh.optimize` melhora as piores células em 3D #570 (`core/tests/integration/test_gmsh_optimize.py`) |
| RF-05 | Geometria | Refinamento local por região ou distância a uma entidade | S | 2 | Done | `mesh.refinements` por região, contorno, distância e caixa #346, #355 (`core/tests/integration/test_gmsh_refinement.py`, `modules/heat/tests/integration/test_heat_mesh_refinement.py`; `docs/reference/model-file.md`); refinamento adaptativo pelo erro estimado #399 (ADR 0062) |
| RF-06 | Geometria | Importar malhas geradas a partir de imagens (tomografia, ressonância, micro-CT) por ferramenta externa | C | 4 | Done | Malhas `.inp`, `.bdf`, `.nas`, `.vtk`, `.vtu` e `.xdmf` de outros programas, com regiões por conjunto ou por dado de célula (#375, #379, #454; ADR 0060); contornos por plano, linha ou caixa (#460); condutividade efetiva de quatro imagens segmentadas a até 0,31 % dos valores publicados (DaRUS-5120; `benchmarks/validation/microstructure_conductivity`, #482); guia da imagem ao resultado, com o 3D Slicer e o Cleaver testados por script numa imagem sintética (`docs/how-to/solve-on-a-segmented-image.md`). Tomografia real em 3D não testada |
| RF-07 | Materiais | Biblioteca de materiais versionada e organizada por área, cada propriedade com unidade e referência | M | 1 | Done | PR #152; 16 materiais em `data/materials/` (5 áreas); `core/tests/unit/infrastructure/test_material_data.py`, `test_material_library.py`; `docs/reference/materials.md` |
| RF-08 | Materiais | Propriedades constantes, tabeladas, anisotrópicas ou dependentes de variáveis (T, \|E\|, deformação) | M | 2 | Done | Tabelas #15, #54; expressões em campos #243 (ADR 0045, \|E\| por `norm(grad(V))`); tensores #259 (ADR 0048); deformação pelas leis hiperelásticas #153; `core/tests/unit/domain/test_materials_tensor.py`, `modules/electric/tests/integration/test_electric_material_expressions.py`; `docs/how-to/model-an-anisotropic-material.md` |
| RF-09 | Materiais | Atribuir materiais a regiões e sobrescrever propriedades no modelo | M | 1 | Done | PR #10; `core/tests/unit/application/test_validate_model.py` (`test_library_material_with_overrides_and_default_reference`); `docs/reference/model-file.md` |
| RF-10 | Módulos | Registrar módulos como plugins (entry points) | M | 1 | Done | Fase 0, ADR 0008 e 0012; `core/tests/unit/infrastructure/test_entry_points.py`, `core/tests/unit/domain/test_registry.py`; `docs/how-to/create-a-module.md` |
| RF-11 | Módulos | Cada módulo declara variáveis, parâmetros, condições de contorno, acoplamentos e benchmarks | M | 1 | Done | ADR 0012, benchmarks por módulo #242 (ADR 0047); `modules/*/tests/test_*_manifest.py`, `core/tests/unit/domain/test_benchmarks.py`; `docs/how-to/create-a-module.md` |
| RF-12 | Módulos | `omphys modules` lista módulos instalados, versões e problemas | S | 2 (feito na fase 0) | Done | `core/tests/unit/application/test_list_modules.py`; passo `omphys modules` no CI; `docs/reference/cli.md` |
| RF-13 | Física | Transferência de calor (condução, convecção, radiação de superfície, fontes) | M | 1 | Done | PRs #10, #11, #72, #91, #100, #116, #119 (radiação entre superfícies, ADR 0022), #207 (advecção); `modules/heat/tests/integration/test_heat_mms.py`, `test_heat_radiation.py`, `test_heat_transient.py`; `docs/theory/heat-transfer.md` |
| RF-14 | Física | Correntes elétricas e eletrostática | M | 2 | Done | PRs #73, #239 (ADR 0044), #256 (ADR 0049); `modules/electric/tests/integration/test_electric_mms.py`, `test_electrostatics_mms.py`, `test_electric_eqs_mms.py`; `docs/theory/electric-currents.md`, `docs/theory/electrostatics.md` |
| RF-15 | Física | Mecânica dos sólidos: elástica linear e hiperelástica | M | 2 | Done | PRs #82, #153, #176, #209; `modules/solid/tests/integration/test_solid_mms.py`, `test_solid_hyperelastic.py`; `docs/theory/solid-mechanics.md` |
| RF-16 | Física | Transporte de espécies (difusão, convecção, reação) | M | 3 | Done | PRs #83, #115, #118, #162; `modules/species/tests/integration/test_species_mms.py`, `test_species_kinetics.py`; `docs/theory/species-transport.md`; contornos que leem campos e partição entre materiais (#479, #483; ADR 0070) |
| RF-17 | Física | PDE em forma de coeficientes definida no YAML | M | 3 | Done | PRs #113, #191, #203 (ADR 0026); `modules/pde/tests/integration/test_pde_mms.py`, `test_pde_general_form.py`; `docs/reference/pde.md`, `docs/theory/pde.md` |
| RF-18 | Física | Condições de contorno: Dirichlet, Neumann, Robin, periódica, contato entre regiões | M | 1 | Done | Dirichlet, Neumann, Robin em todas as físicas; contato #68, #81, #161 (ADR 0020, `modules/heat/tests/integration/test_heat_contact.py`); periódica estacionária #302, #307 (ADR 0052, `modules/heat/tests/integration/test_heat_periodic.py`, `core/tests/unit/infrastructure/test_periodic_constraints.py`; `docs/reference/model-file.md`, Periodic conditions). Periódica transiente e vetorial #323; rotação e antiperiódico #348 (`modules/heat/tests/integration/test_heat_rotation_antiperiodic.py`). Autovalores e flambagem #383 (`modules/solid/tests/integration/test_solid_periodic_modes.py`); valor prescrito que um nó periódico segue #358. Periódica em acoplados segregados #462 (`modules/multiphysics/tests/integration/test_periodic_segregated.py`); no monolítico é recusada, por decisão da ADR 0052; escoamento periódico em grupo com calor ou espécies #569 (`modules/flow/tests/integration/test_flow_periodic_coupled.py`); total de força, potência ou corrente numa face (ADR 0092, #838, `modules/*/tests/integration/test_*_total_*.py`) |
| RF-19 | Acoplamento | Aquecimento Joule, expansão térmica, propriedades dependentes de outro campo | M | 2 | Done | PRs #89, #111, #115 (ADR 0018); `modules/multiphysics/tests/integration/test_joule_mms.py`, `test_thermal_expansion.py`, `test_field_of_another_physics.py`; `docs/theory/multiphysics.md` |
| RF-20 | Aplicação | Módulo biomédico: biocalor de Pennes, dano de Arrhenius, eletroporação, tecidos | M | 3 | Done | Pennes e tecidos #175, dano #180, SAR #181, estase #215 (ADR 0032); `modules/bio/tests/integration/test_bioheat_mms.py`, `test_bioheat_damage.py`; `docs/theory/bioheat.md`, `docs/tutorials/rf-ablation.md`. Eletroporação (ADR 0068): `maximum` #456, leis da condutividade #458, exemplo, guia e teoria #461; `modules/bio/tests/integration/test_electroporation_laws.py`, `test_bio_electroporation_needles_example.py`; `docs/theory/electroporation.md` |
| RF-21 | Estudo | Estacionário, transiente (passo fixo e adaptativo) e autovalores | M | 1 | Done | PRs #10, #11, #51 (ADR 0023), #108, #114 (ADR 0028), #304, #392, #397 (ADR 0051); `modules/heat/tests/integration/test_heat_transient.py`, `test_heat_adaptive.py`, `test_heat_eigenvalue.py`, `modules/solid/tests/integration/test_solid_modes.py`; `docs/reference/model-file.md` (Time stepping, Eigenvalue steps) |
| RF-22 | Estudo | Varredura paramétrica | S | 3 | Done | PR #144 (ADR 0031); `core/tests/unit/application/test_sweep_model.py`, `modules/heat/tests/integration/test_heat_sweep.py`; `docs/how-to/run-a-parameter-sweep.md` |
| RF-23 | Estudo | Acoplamento monolítico e segregado | M | 2 | Done | PRs #89, #101, #166 (ADR 0018); `modules/multiphysics/tests/integration/test_joule_monolithic.py`, `test_joule_fieldsplit.py`; `docs/how-to/choose-a-coupling-strategy.md` |
| RF-24 | Execução | Serial e paralelo (MPI) com o mesmo arquivo | M | 2 | Done | Job de integração do CI roda cada pasta de testes também com `mpirun -n 2` (#247, `.github/workflows/ci.yml`); `modules/solid/tests/integration/test_solid_mixed_bc_mpi.py`; `docs/how-to/run-a-model.md` |
| RF-25 | Resultados | Exportar campos em XDMF/VTX para o ParaView | M | 1 | Done | XDMF #10, VTX #28, VTK #58; `modules/heat/tests/integration/test_heat_output.py`, `test_heat_vtk_output.py`; `docs/reference/model-file.md` (Output) |
| RF-26 | Resultados | Sondas e grandezas derivadas (integrais, máximos, fluxos, energias) | M | 2 | Done | PRs #19, #34, #38 (ADR 0019), #207 (ADR 0040), #230 (ADR 0041); `modules/heat/tests/integration/test_heat_probes.py`, `modules/multiphysics/tests/integration/test_region_series.py`, `test_joule_energy.py`; `docs/how-to/sample-fields-with-probes.md`; integrais, médias e extremos em contornos (ADR 0093, #843, `modules/heat/tests/integration/test_heat_boundary_integrals.py`) |
| RF-27 | Resultados | Gráficos e relatório automático por execução | S | 3 | Done | PR #242 (ADR 0047): `omphys report` em Markdown ou HTML, gráficos PNG com matplotlib (opcional); `core/tests/unit/application/test_report_run.py`, `core/tests/unit/infrastructure/test_report_and_benchmark_files.py`; `docs/how-to/write-a-report-and-run-benchmarks.md` |
| RF-28 | Interfaces | CLI: `validate`, `run`, `report`, `bench` | M | 1 | Done | PRs #10, #242; `core/tests/unit/interfaces/test_cli.py`, `test_report_bench_commands.py`; `docs/reference/cli.md` |
| RF-29 | Interfaces | API Python pública e estável | M | 1 | Done | `omphys.interfaces.api`, compatível para trás desde a 1.0.0 (#277, `README.md`); `core/tests/unit/interfaces/test_validate_text.py`, `test_preview.py`; `docs/reference/index.md` (autodoc da API), `docs/how-to/run-the-engine-from-python.md` |
| RF-30 | Interfaces | Interface gráfica sobre a mesma API | C | 5 | Done | `gui/` (ADR 0036): M0 a M2 (#305, #345, #352, #357, #362, #374), no PyPI desde a 1.1.0; vídeo e progresso no FreeCAD #465 (`gui/tests/qt/test_video.py`, `integrations/freecad_workbench/tests/test_progress.py`); `gui/tests/`, jobs *GUI* no CI; `docs/how-to/use-the-gui.md`; modelo inteiro com cliques, tutorial, instalador para Windows e acessibilidade por teste (#484, #486, #487, #497).; conferência à mão pelo autor em 27/12/2026; vistas com nome, refeitas a cada rodada (ADR 0076, #699), linhas de corrente e linhas ou superfícies de mesmo valor (#701; `gui/tests/qt/test_saved_views.py`, `gui/tests/qt/test_results_lines.py`); desenho do contorno com o mouse (ADR 0066, #708; `gui/tests/qt/test_drawing.py`); malha em níveis (ADR 0075, #704, #705; `gui/tests/qt/test_mesh_bar.py`) e relatório num clique (#706; `gui/tests/qt/test_report.py`) |
| RF-31 | Geometria | Preservar nomes de sólidos e faces do CAD como regiões e contornos, com relatório do mapeamento | M | 2 | Done | PR #11, ADR 0014; `core/tests/unit/infrastructure/test_gmsh_cad.py`, `modules/heat/tests/integration/test_heat_cad.py`; `docs/reference/model-file.md` (CAD file) |
| RF-32 | Geometria | Adaptador FreeCAD opcional: ler `.FCStd` com rótulos e grupos | S | 2 | Done | `geometry.source.freecad` lê o documento sem o FreeCAD: rótulos, grupos e `SubShapeBinder`, em 3D, com arquivos do FreeCAD 1.1.4 (#457; ADR 0067); `core/tests/integration/test_freecad_documents.py`, `modules/heat/tests/integration/test_heat_freecad_document.py`; `docs/how-to/use-a-freecad-document.md`. Dentro do FreeCAD, o complemento traduz a análise (#57, #66, #163; ADR 0021) |
| RF-33 | Geometria | Parâmetros da planilha do FreeCAD como parâmetros de varredura | C | 3 | Done | `geometry.source.cells` (ADR 0067) #467; `core/tests/unit/infrastructure/test_freecad_cells.py`, `core/tests/integration/test_freecad_cells.py`, `modules/heat/tests/integration/test_heat_freecad_cells.py`; `docs/how-to/use-a-freecad-document.md` |
| RF-34 | Interfaces | Workbench do FreeCAD: selecionar faces, atribuir materiais e condições, exportar YAML e rodar | S | 4 | Done | Como solver do FEM (ADR 0021, opção C; ADR 0039): #57, #66, #163, #183; `integrations/freecad_workbench/tests/test_analytic_cases.py`, `freecad_smoke.py` no workflow `FreeCAD`; `docs/how-to/use-omphys-in-freecad.md` |

## Requisitos não funcionais

| ID | Atributo | Requisito verificável | Estado | Prova (conferida no código em 13/12/2026) |
| --- | --- | --- | --- | --- |
| RNF-01 | Correção | Toda física tem teste MMS com taxa de convergência verificada no CI | Done | MMS de cada física no job de integração: `modules/heat/tests/integration/test_heat_mms.py`, `modules/electric/tests/integration/test_electric_mms.py`, `test_electric_eqs_mms.py`, `test_electrostatics_mms.py`, `modules/solid/tests/integration/test_solid_mms.py`, `modules/species/tests/integration/test_species_mms.py`, `modules/pde/tests/integration/test_pde_mms.py`, `modules/bio/tests/integration/test_bioheat_mms.py`, `modules/multiphysics/tests/integration/test_joule_mms.py`, `test_thermal_expansion.py` (MMS acoplado) |
| RNF-02 | Reprodutibilidade | Cada execução grava um manifesto: hash do modelo, versões, commit, malha, data, nº de processos MPI | Done | `run_model.py` grava `model.sha256`, `omphys_version`, Python, plataforma, dolfinx, PETSc, `mesh`, `started`/`finished`, `engine.processes` e `provenance` (versão do núcleo e dos módulos usados, commit e `dirty` quando vem de checkout ou de git), PR #327; `core/tests/unit/infrastructure/test_provenance.py`, `core/tests/unit/application/test_run_model.py`, `modules/heat/tests/integration/test_heat_end_to_end.py::test_manifest_records_the_versions_and_commits_used`; `docs/how-to/run-a-model.md` |
| RNF-03 | Unidades | Toda grandeza entra com unidade explícita (pint); conversão para SI na fronteira do domínio | Done | ADR 0005 e 0010; `core/tests/unit/domain/test_quantity.py`, `test_units.py`; contrato do import-linter "Only the shared kernel imports pint" |
| RNF-04 | Rastreabilidade | Toda propriedade de material tem fonte e faixa de validade | Done | `convert.py` recusa propriedade da biblioteca sem `reference` ou sem `valid_for`; `core/tests/unit/infrastructure/test_material_library.py` (`test_rnf04_is_enforced`), `test_material_data.py`; `docs/reference/materials.md` |
| RNF-05 | Extensibilidade | Novo módulo entra como plugin em pacote próprio; o núcleo não importa nenhum módulo | Done | Contrato "Core never imports modules" (`pyproject.toml`, `lint-imports` no CI); sete módulos em pacotes próprios (`modules/*`) |
| RNF-06 | Isolamento do domínio | `domain/` não importa motor, malhador, CAD ou I/O; checado pelo import-linter | Done | Contrato "Domain is pure" em `pyproject.toml`, passo `lint-imports` do job de lint |
| RNF-07 | Desempenho | Série de desempenho medida e publicada, reproduzível: tempo de parede por fase (malha, montagem, solve, saída) e memória de pico × graus de liberdade, em 2D e 3D, P1 e P2, até algumas centenas de milhares de células, com 1, 2 e 4 processos MPI, numa máquina de referência descrita no resultado; custo do Omphys sobre o FEniCSx puro no mesmo problema. Reformulado em 13/12/2026 (Jânio): a meta inicial (caso termo-elétrico com ~1 milhão de elementos em < 10 min com 8 processos) passa a ser meta para quando houver uma máquina com 8 ou mais núcleos físicos; a máquina de referência atual tem 4. | Done | 6.048 medições, 0 falhas (25 e 26/12/2026; ADR 0055): [Performance](performance.md), `benchmarks/performance/results/2026-12-24-i7-8565U/` |
| RNF-08 | Portabilidade | Instaladores próprios para Linux, macOS e Windows (motor no WSL2); imagem Docker oficial | Done | Imagem no GHCR (#135, `.github/workflows/image.yml`), WSL2 (`scripts/setup-wsl.sh`, `docs/how-to/use-on-windows.md`), instaladores Linux (#199) e macOS com Apple silicon (#480, instalado e testado na CI); interface nativa no Windows (#487). **Requisito mudado (Jânio, 28/12/2026):** pedia "Linux e macOS via conda-forge", o que depende da aprovação de terceiros; os instaladores próprios já cobrem os três sistemas. O conda-forge continua como extra: receitas em `packaging/conda-forge/`, em revisão no staged-recipes |
| RNF-09 | Qualidade | Ruff sem avisos, mypy estrito, cobertura ≥ 85% em domain e application | Done | Ruff e mypy estrito no job de lint; cobertura medida em 13/12/2026 nos testes unitários: `domain` + `application` do núcleo 98,0 % das instruções (97,5 % com ramos); ver "Estado medido" abaixo |
| RNF-10 | Estabilidade | SemVer; `schema_version` no YAML com migração automática | Done | SemVer (1.0.0 e 1.0.1, #277, #291); `schema_version: 2` obrigatório (`schema.py`); ADR 0056 e registro de migradores (`application/dto/migration.py`, #329); leitura com aviso, `omphys run --strict` e `omphys migrate` (#453; `core/tests/unit/interfaces/test_cli_migrate.py`); versão 2 com a 2.0: sólido de grau 2 e todo ângulo com unidade (ADR 0091, #823; `core/tests/unit/interfaces/test_schema_2.py`) |
| RNF-11 | Erros úteis | Erro de configuração aponta arquivo, linha, campo e sugestão | Done | Arquivo, linha e campo (#13; `core/tests/unit/interfaces/test_validate_text.py`); nomes desconhecidos listam os válidos (regiões, condições, materiais); chave mal escrita em qualquer nível e nomes de parâmetros, opções, campos e seções com "did you mean" via difflib, lista das chaves válidas em bloco pequeno (#328; `core/tests/unit/interfaces/test_unknown_key_suggestion.py`, `core/tests/unit/domain/test_suggest.py`) |
| RNF-12 | Licença e citação | Licença permissiva, `CITATION.cff`, DOI por release | Done | BSD-3-Clause (ADR 0007, `LICENSE`), `CITATION.cff`, DOIs do Zenodo por release (#190, #297) |

### Estado medido (13/12/2026; RF-04, RNF-02 e RNF-11 em 14/12/2026; RF-05 em 23/12/2026; RNF-07, RF-06, RF-18, RF-20, RF-32 e RF-33 em 26/12/2026; RNF-08 e contagem em 28/12/2026)

Contagem sobre as tabelas acima, em duas contas: **só Done** (Done = 1, Partial e Missing = 0)
e **com Partial pela metade** (Done = 1, Partial = ½, Missing = 0).

| Grupo | Itens | Done | Partial | Missing | Atendido, só Done | Atendido, Partial = ½ |
| --- | --- | --- | --- | --- | --- | --- |
| RF, prioridade M | 24 | 24 | 0 | 0 | 100,0 % | 100,0 % |
| RF, prioridade S | 7 | 7 | 0 | 0 | 100,0 % | 100,0 % |
| RF, prioridade C | 3 | 3 | 0 | 0 | 100,0 % | 100,0 % |
| RF, total | 34 | 34 | 0 | 0 | 100,0 % | 100,0 % |
| RNF | 12 | 12 | 0 | 0 | 100,0 % | 100,0 % |
| Todos | 46 | 46 | 0 | 0 | 100,0 % | 100,0 % |

Cobertura dos testes unitários, medida com o mesmo comando do CI
(`uv run pytest -p no:pytest-qt -m "not integration and not mpi and not qt" --cov`, Windows,
Python 3.14; 2811 passaram, 20 pulados): total 62,8 % das instruções (61,6 % com ramos);
núcleo `domain` 97,7 %, `application` 98,5 %, `interfaces` 92,1 %, `infrastructure` 38,2 %.
A `infrastructure` e as formas fracas dos módulos rodam só nos testes de integração (motor
FEM no WSL ou no Docker), que esta medida não inclui.

## Decisões de arquitetura

Resumo; detalhes em `docs/adr/`.

| ADR | Decisão |
| --- | --- |
| 0001 | Python ≥ 3.11 (≥ 3.12 desde a ADR 0016); C++ só se um gargalo medido exigir |
| 0002 | Motor FEM: FEniCSx, atrás da porta `SolverBackend` |
| 0003 | Malha e geometria: Gmsh |
| 0004 | Modelo em YAML validado por Pydantic v2 |
| 0005 | Unidades com pint, SI na fronteira |
| 0006 | DDD + arquitetura hexagonal |
| 0007 | Licença BSD-3-Clause (aceita pelo autor em 08/12/2026) |
| 0008 | Núcleo genérico + módulos como plugins com verificação obrigatória |
| 0009 | Porta `GeometrySource` com adaptadores Gmsh, arquivos CAD e FreeCAD; workbench do FreeCAD como primeira GUI |
| 0010 | pint permitido no domínio, só no núcleo compartilhado (`domain/shared`) |
| 0011 | Nome do projeto: Omphys (pacotes `omphys`) |
| 0012 | Módulos publicam interfaces de física pelos entry points `omphys.physics` |
| 0013 | Módulos publicam formulações FEniCSx por `omphys.fenicsx`, montadas a partir de um `FenicsxContext` |
| 0014 | Fontes CAD mapeiam sólidos pelo nome e faces pela posição, com relatório do mapeamento |
| 0015 | Valores que variam no espaço e no tempo são expressões e tabelas com unidades checadas, interpretadas no domínio e traduzidas para UFL |
| 0016 | Política de dependências, ferramentas, segurança e releases |
| 0017 | O arquivo do modelo escolhe o grau do elemento finito por física (`discretization`) |
| 0018 | Físicas acopladas por campos compartilhados e termos de acoplamento, resolvidas de forma segregada ou monolítica pelo núcleo |
| 0019 | Sondas declaradas no nível de cima do modelo e amostradas em todo campo resolvido |
| 0020 | Condições em faces internas declaradas como interfaces orientadas entre duas regiões |
| 0021 | Integração com o FreeCAD: primeiro um solver na bancada FEM, workbench próprio depois (emenda a 0009) |
| 0022 | Radiação superfície a superfície pelo método da radiação líquida em grupos de facetas |
| 0023 | Passo de tempo adaptativo por duplicação de passo, com o intervalo como grade de saída |
| 0024 | Densidade e calor específico tabelados em temperatura entram no esquema θ na forma de entalpia |
| 0025 | Uma física pode valer em parte das regiões, resolvida numa submalha |
| 0026 | PDE escrita pelo usuário (`omphys-pde`) em forma de coeficientes ou geral, com unidades checadas |
| 0027 | Pontos de extensão da interface de física |
| 0028 | Passos de segunda ordem no tempo (α generalizado) e estudos de autovalores (SLEPc, shift-and-invert) |
| 0029 | O método de Newton não tem tolerância absoluta por padrão |
| 0030 | Instalação em um passo para a v1.0 (distribuição WSL no Windows, instalador conda no Linux e no macOS) |
| 0031 | Varreduras paramétricas: parâmetros do modelo como `$nome`, bloco `sweep`, uma execução por ponto |
| 0032 | Módulo biomédico (`omphys-bio`): física `bioheat` = calor + termos de Pennes (proposta) |
| 0033 | Módulo de escoamento (`omphys-flow`): Stokes e Navier–Stokes incompressíveis laminares, Taylor–Hood (proposta) |

As ADRs 0012–0033 entraram nesta tabela em 09/12/2026; a lista completa, com a situação de
cada uma, está no [índice das ADRs](../adr/index.md).

**Tensão entre DDD e FEM:** uma forma fraca é escrita na linguagem do motor
(UFL) e não pode morar no domínio puro. O domínio descreve a física de forma
declarativa (equação, coeficientes, contornos, unidades) e cada módulo traz,
para cada motor suportado, a formulação que traduz essa descrição em formas
fracas. Trocar de motor significa reescrever as formulações, não o modelo.

## Modelo de domínio (DDD)

O agregado raiz é o `SimulationModel`: reúne geometria, atribuição de
materiais, físicas, acoplamentos e estudos, e só é válido se todas as
referências entre eles fecharem.

### Contextos delimitados

Nomes como estão no código em 09/12/2026.

| Contexto | Responsabilidade | Entidades e agregados | Objetos de valor |
| --- | --- | --- | --- |
| Geometry | Forma, regiões e contornos nomeados | `Geometry`, `Region`, `Boundary`, `MeshSpec` | `RegionTag`, `BoundaryTag`, `MeshSize` |
| Materials | Materiais de qualquer área e suas propriedades | `Material`, `MaterialLibrary` | `Property`, `PropertyModel`, `Reference` |
| Physics | Abstrações de equações de campo | `PhysicsInterface` (descrição declarativa publicada pelos módulos), `PhysicsSetup` (a física configurada no modelo) | `BoundaryCondition`, `Source`, `FieldVariable`, `InitialCondition`, `ParameterSpec`, `Parameters` |
| Coupling | Abstrações de acoplamento | `CouplingInterface` (publicada pelos módulos `COUPLING`), `CouplingSetup` (o acoplamento configurado no modelo) | `CouplingRole`, `RoleField` |
| Expressions | Valores que variam no espaço, no tempo ou com um campo resolvido (ADR 0015) | `Expression`, `Table` | `Checked`, `Scope`, `Dependence` |
| Study | O que resolver e como avançar no tempo | `Study`, `Step` (`Stationary`, `Transient`, `Eigenvalue`, `Eigenfrequency`) | `TimeSpan`, `TimeScheme`, `AdaptiveStepping`, `SolverSettings`, `CouplingStrategy`, `CouplingSettings` |
| Sweep | Parâmetros do modelo e varreduras paramétricas (RF-22, ADR 0031) | `Sweep` | `ModelParameter`, `SweepAxis`, `SweepPoint`, `Combination` |
| Results | O que medir e exportar | `PointProbe`, `LineProbe` | `OutputSettings`, `OutputFormat` |
| Verification | Provar que o código está certo | `ManufacturedSolution` | `ConvergenceLevel` |
| Modules | Descobrir, registrar e checar módulos | `ModuleRegistry` | `ModuleManifest`, `ModuleKind` |

O contexto compartilhado (`shared/`) guarda `Quantity`, identificadores, erros e eventos.

### Camadas

As dependências apontam para dentro; a infraestrutura implementa as portas da aplicação.

```mermaid
flowchart LR
    subgraph interfaces["interfaces/"]
        CLI["CLI (Typer)"]
        API["API Python"]
    end
    subgraph application["application/"]
        UC["casos de uso"]
        P["portas: GeometryMesher, SolverBackend, EigenSolver,<br/>DocumentReader, PhysicsCatalog, CouplingCatalog,<br/>MaterialRepository, ManifestWriter"]
    end
    subgraph domain["domain/ (Python puro)"]
        D["SimulationModel + contextos"]
    end
    subgraph infrastructure["infrastructure/"]
        FX["FEniCSx + PETSc"]
        GM["Gmsh / arquivos CAD"]
        FC["FreeCAD (opcional)"]
        IO["YAML / XDMF / VTK"]
    end
    interfaces --> application --> domain
    interfaces --> infrastructure
    infrastructure -. implementa .-> P
```

- **domain/**: entidades, objetos de valor, invariantes e eventos. Sem I/O, sem motor.
- **application/**: casos de uso e portas (`typing.Protocol`).
- **infrastructure/**: adaptadores; bibliotecas pesadas importadas tardiamente.
- **interfaces/**: CLI e API pública; raiz de composição.

### Módulos (plugins)

Cada módulo é um pacote próprio (`omphys-heat`, `omphys-solid`, `omphys-bio`, …)
com as mesmas camadas, registrado por entry point no grupo `omphys.modules`. Um
módulo só entra no repositório oficial se trouxer:

1. manifesto: nome, versão, tipo, compatibilidade com o núcleo e o que oferece;
2. descrição declarativa de cada física (domínio) e formulação para ao menos um motor;
3. benchmarks de verificação (MMS e ao menos uma solução analítica) no CI;
4. página de teoria, tutorial e exemplos.

Regra de dependência entre tipos: física não depende de módulo nenhum;
acoplamento depende só de física; aplicação depende de física ou acoplamento. O
módulo biomédico reaproveita `HeatTransfer` em vez de reimplementar a equação do calor.

## Estrutura de pastas

```text
omphys/
├── pyproject.toml            # workspace uv + Ruff, mypy, pytest, import-linter
├── environment.yml           # conda-forge com dolfinx, gmsh, petsc, mpi
├── CLAUDE.md                 # guia para o Claude Code
├── core/                     # pacote omphys (núcleo)
│   ├── src/omphys/{domain,application,infrastructure,interfaces}
│   └── tests/{unit,integration,regression}
├── modules/
│   ├── heat/                 # omphys-heat (referência)
│   ├── electric/  solid/  species/  pde/
│   ├── multiphysics/         # acoplamentos entre físicas
│   └── bio/                  # aplicação biomédica
├── integrations/freecad_workbench/
├── data/materials/
├── examples/
├── benchmarks/{verification,validation}
├── docs/{tutorials,how-to,reference,explanation,theory,adr}
├── docker/                # imagem do motor (conda-lock.yml + wheels) e distribuição WSL (ADR 0030)
└── .github/{workflows,ISSUE_TEMPLATE}
```

### Exemplo de modelo YAML (`schema_version: 2`)

O formato está em [Model file](../reference/model-file.md) e é validado por
`omphys validate`. Exemplo pretendido para a fase 3, com os módulos `heat`,
`electric`, `multiphysics` e `bio`. Em 09/12/2026 já existem a física `electric_currents` e o
acoplamento `joule_heating` (escritos abaixo na sintaxe atual); `bioheat` e `thermal_damage`
(módulo `bio`, ADR 0032 proposta) e as saídas derivadas, como o volume da lesão, ainda são
planejados:

```yaml
schema_version: 2
name: ablacao-rf-figado
geometry:
  space: 3d
  source: {cad: geometria/eletrodo_figado.step}
  regions: [tissue, electrode]
  boundaries: [active_tip, ground_plate]
materials:
  figado: {library: bio/liver, regions: tissue}
  eletrodo: {library: metals/stainless_steel_304, regions: electrode}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: active_tip, electric_potential: 20 V}
      - {type: ground, boundaries: ground_plate}
  heat:
    type: bioheat                  # planejado (módulo bio)
    initial: {temperature: 37 degC}
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: heat}
  dano:                            # planejado (módulo bio)
    type: thermal_damage
    physics: {heat: heat}
    model: arrhenius
studies:
  main:
    coupling_strategy: segregated
    steps:
      - {type: transient, span: {end: 600 s, step: 1 s}}
outputs:                         # planejado: grandezas derivadas
  fields: [temperature, electric_potential, damage]
  derived: [lesion_volume, max_temperature]
```

## Padrões de código

| Tema | Padrão | Ferramenta |
| --- | --- | --- |
| Estilo | PEP 8, 99 colunas | Ruff |
| Docstrings | PEP 257, estilo NumPy, com unidades | Ruff (D) |
| Tipagem | Type hints em todo código público; strict | mypy |
| Arquitetura | Regras de camada e de módulos | import-linter |
| Testes | pytest; unitários sem motor FEM; `-m integration` para o resto | pytest, pytest-cov |
| Commits | Conventional Commits | pre-commit |
| Versões | SemVer, CHANGELOG | Keep a Changelog |
| Dependências | Atualização semanal | Dependabot |

Convenções de nomes: `snake_case` para funções e módulos, `PascalCase` para
classes; nomes físicos descritivos (`thermal_conductivity`, nunca `k`) e
símbolos curtos só nas formulações; casos de uso como verbos (`run_study`),
portas como papéis (`SolverBackend`), adaptadores com o nome da tecnologia
(`FenicsxSolverBackend`); objetos de valor imutáveis.

## Documentação

Sphinx + MyST, publicada pelo GitHub Pages (workflow `docs.yml`), organizada em
Diátaxis: tutoriais, guias práticos, referência e explicação, mais o manual de
teoria (equação forte, forma fraca, hipóteses, limites e referências de cada física).

## Verificação e validação

| Nível | Pergunta | Método | Onde roda |
| --- | --- | --- | --- |
| Verificação de código | Converge na taxa teórica? | MMS: erro L2 e H1 em 3 a 4 malhas, taxas p+1 e p | CI a cada PR |
| Verificação de solução | Bate com soluções analíticas? | Condução 1D, viga de Euler-Bernoulli, cilindros coaxiais, Pennes 1D (bio) | CI a cada PR |
| Comparação cruzada | Bate com outro software? | Mesmo caso numa solução de referência independente e no omphys; o repositório publica só as diferenças relativas | A cada release |
| Validação | Representa o experimento? | Casos publicados, com fonte citada | Workflow semanal |

## Roteiro

```mermaid
flowchart TB
    F0["Fase 0 · Fundação<br/>repositório, CI, regras de camada, ADRs"] -->|"CI verde e regras aplicadas ✅"| F1
    F1["Fase 1 · Núcleo + módulo de calor<br/>domínio, YAML, Gmsh, calor, CLI, XDMF"] -->|"MMS + analítica + caso de referência ✅"| F2
    F2["Fase 2 · Elétrico, mecânico, multifísico<br/>MPI, sondas, leitura de .FCStd"] -->|"caso de validação publicado"| F3
    F3["Fase 3 · Biomédico, transporte, PDE genérica<br/>varreduras, relatórios"] -->|"simulações da tese rodando"| F4
    F4["Fase 4 · v1.0<br/>docs, workbench FreeCAD, DOI, artigo"] -->|"artigo submetido"| F5
    F5["Fase 5 · Interface gráfica"]
```

### Situação em 09/12/2026

As fases se sobrepõem: partes das fases 2 e 3 ficaram prontas antes do portão da fase 2.
Detalhes no [CHANGELOG](https://github.com/janioanselmo/Omphys/blob/main/CHANGELOG.md).

| Fase | Situação | Já no repositório | Ainda não |
| --- | --- | --- | --- |
| 0 | Concluída | Monorepo, CI, Ruff, mypy estrito, import-linter, pre-commit, docs Sphinx, sistema de módulos e `omphys modules` | — |
| 1 | Concluída (08/12/2026) | Domínio, YAML (`schema_version: 1`), primitivas do Gmsh e importação CAD, `omphys-heat` (estacionário, transiente, radiação) com MMS e soluções analíticas, `omphys run`, XDMF e manifesto da execução; comparação com uma solução de referência independente em `benchmarks/validation/heat_plate_reference` | — |
| 2 | Em andamento | `omphys-electric` (`electric_currents`), `omphys-solid` (elástica linear, estado plano de tensão), `omphys-multiphysics` (`joule_heating`, `thermal_expansion`; segregado e monolítico, ADR 0018), MPI (testes em série e com `mpirun -n 2`), sondas (ADR 0019), mapeamento de nomes do CAD (RF-31), propriedades tabeladas em temperatura, física em parte das regiões (ADR 0025) | Hiperelasticidade (RF-15), eletrostática (RF-14), ~~relatório de qualidade de malha (RF-04)~~ (feito, #332), refinamento local (RF-05), leitura de `.FCStd` (RF-32; baixa prioridade desde a ADR 0021) |
| 3 | Em andamento | `omphys-species` (RF-16), `omphys-pde` em forma de coeficientes e geral (RF-17, ADR 0026) com `omphys verify`, varreduras paramétricas (RF-22, ADR 0031), passos de autovalores e de segunda ordem no tempo (ADR 0028) | Módulo biomédico `omphys-bio` (RF-20, completo: ADRs 0032 e 0068), gráficos e relatórios (RF-27), parâmetros da planilha do FreeCAD (RF-33, feito) |
| 4 | Em andamento | 0.1.0 publicada (10/12/2026, DOI conceito 10.5281/zenodo.25076339); 1.0.0, primeira versão estável, em 13/12/2026 (conda-forge e preprint depois, ADR 0030 resposta 4 emendada); workflow de release, metadados do Zenodo, receitas conda-forge, solver do Omphys na bancada FEM do FreeCAD em desenvolvimento (ADR 0021, `integrations/freecad_workbench`), instalador em um passo (ADR 0030; script do Windows), rascunho do artigo em `paper/` | Release publicada com DOI, artigo submetido |
| 5 | Não iniciada | — | Interface gráfica |

A CLI da RF-28 tem, em 11/12/2026, `validate`, `run`, `sweep`, `verify`, `report`, `bench`,
`cad`, `mesh`, `schema`, `modules` e `engine-file` ([referência da linha de
comando](../reference/cli.md)); `report` e `bench` vieram com a ADR 0047 (relatório a partir do
manifesto; benchmarks declarados por módulo, RF-11).

## Decisões pendentes

| Decisão | Recomendação | Situação em 09/12/2026 |
| --- | --- | --- |
| Conta do repositório | Organização no GitHub desde o início | O repositório é público, na conta do autor: `janioanselmo/Omphys` |
| Idioma da documentação | Inglês nas docs públicas; tutoriais em português depois | Decidido (Jânio, 09/12/2026, ticket `DOCS_LANGUAGE`): inglês nas docs públicas; este documento, `CLAUDE.md` e `governance/` ficam em português |
| Malha a partir de imagens | Ferramenta externa (3D Slicer, ITK) com importador | Em aberto |
| Repositório dos módulos | Monorepo até a v1.0 | Adotado: todos os módulos em `modules/` |
| Integração com FreeCAD | Em degraus: STEP com nomes (fase 1), `.FCStd` (fase 2), workbench (fase 4) | Emendada pela ADR 0021 (Jânio, 08/12/2026): primeiro um solver na bancada FEM do FreeCAD, workbench próprio depois e só se precisar; a leitura de `.FCStd` passa a baixa prioridade |
