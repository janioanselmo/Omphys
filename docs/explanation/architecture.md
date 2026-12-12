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

| ID | Contexto | Requisito | Prior. | Fase |
| --- | --- | --- | --- | --- |
| RF-01 | Geometria | Gerar geometrias primitivas (caixa, cilindro, esfera, união e subtração) via Gmsh, em 1D, 2D, 2D axissimétrico e 3D | M | 1 |
| RF-02 | Geometria | Importar malhas (.msh, .xdmf) e geometrias CAD em STEP, IGES, BREP e STL (OpenCASCADE, pelo Gmsh) | M | 1 |
| RF-03 | Geometria | Nomear regiões e contornos por tags físicas, usados em todo o modelo | M | 1 |
| RF-04 | Geometria | Relatório de qualidade de malha | S | 2 |
| RF-05 | Geometria | Refinamento local por região ou distância a uma entidade | S | 2 |
| RF-06 | Geometria | Importar malhas geradas a partir de imagens (tomografia, ressonância, micro-CT) por ferramenta externa | C | 4 |
| RF-07 | Materiais | Biblioteca de materiais versionada e organizada por área, cada propriedade com unidade e referência | M | 1 |
| RF-08 | Materiais | Propriedades constantes, tabeladas, anisotrópicas ou dependentes de variáveis (T, \|E\|, deformação) | M | 2 |
| RF-09 | Materiais | Atribuir materiais a regiões e sobrescrever propriedades no modelo | M | 1 |
| RF-10 | Módulos | Registrar módulos como plugins (entry points) | M | 1 |
| RF-11 | Módulos | Cada módulo declara variáveis, parâmetros, condições de contorno, acoplamentos e benchmarks | M | 1 |
| RF-12 | Módulos | `omphys modules` lista módulos instalados, versões e problemas | S | 2 (feito na fase 0) |
| RF-13 | Física | Transferência de calor (condução, convecção, radiação de superfície, fontes) | M | 1 |
| RF-14 | Física | Correntes elétricas e eletrostática | M | 2 |
| RF-15 | Física | Mecânica dos sólidos: elástica linear e hiperelástica | M | 2 |
| RF-16 | Física | Transporte de espécies (difusão, convecção, reação) | M | 3 |
| RF-17 | Física | PDE em forma de coeficientes definida no YAML | M | 3 |
| RF-18 | Física | Condições de contorno: Dirichlet, Neumann, Robin, periódica, contato entre regiões | M | 1 |
| RF-19 | Acoplamento | Aquecimento Joule, expansão térmica, propriedades dependentes de outro campo | M | 2 |
| RF-20 | Aplicação | Módulo biomédico: biocalor de Pennes, dano de Arrhenius, eletroporação, tecidos | M | 3 |
| RF-21 | Estudo | Estacionário, transiente (passo fixo e adaptativo) e autovalores | M | 1 |
| RF-22 | Estudo | Varredura paramétrica | S | 3 |
| RF-23 | Estudo | Acoplamento monolítico e segregado | M | 2 |
| RF-24 | Execução | Serial e paralelo (MPI) com o mesmo arquivo | M | 2 |
| RF-25 | Resultados | Exportar campos em XDMF/VTX para o ParaView | M | 1 |
| RF-26 | Resultados | Sondas e grandezas derivadas (integrais, máximos, fluxos, energias) | M | 2 |
| RF-27 | Resultados | Gráficos e relatório automático por execução | S | 3 |
| RF-28 | Interfaces | CLI: `validate`, `run`, `report`, `bench` | M | 1 |
| RF-29 | Interfaces | API Python pública e estável | M | 1 |
| RF-30 | Interfaces | Interface gráfica sobre a mesma API | C | 5 |
| RF-31 | Geometria | Preservar nomes de sólidos e faces do CAD como regiões e contornos, com relatório do mapeamento | M | 2 |
| RF-32 | Geometria | Adaptador FreeCAD opcional: ler `.FCStd` com rótulos e grupos | S | 2 |
| RF-33 | Geometria | Parâmetros da planilha do FreeCAD como parâmetros de varredura | C | 3 |
| RF-34 | Interfaces | Workbench do FreeCAD: selecionar faces, atribuir materiais e condições, exportar YAML e rodar | S | 4 |

## Requisitos não funcionais

| ID | Atributo | Requisito verificável |
| --- | --- | --- |
| RNF-01 | Correção | Toda física tem teste MMS com taxa de convergência verificada no CI |
| RNF-02 | Reprodutibilidade | Cada execução grava um manifesto: hash do modelo, versões, commit, malha, data, nº de processos MPI |
| RNF-03 | Unidades | Toda grandeza entra com unidade explícita (pint); conversão para SI na fronteira do domínio |
| RNF-04 | Rastreabilidade | Toda propriedade de material tem fonte e faixa de validade |
| RNF-05 | Extensibilidade | Novo módulo entra como plugin em pacote próprio; o núcleo não importa nenhum módulo |
| RNF-06 | Isolamento do domínio | `domain/` não importa motor, malhador, CAD ou I/O; checado pelo import-linter |
| RNF-07 | Desempenho | Caso termo-elétrico com ~1 milhão de elementos em < 10 min com 8 processos (meta inicial) |
| RNF-08 | Portabilidade | Linux e macOS via conda-forge; Windows via WSL2; imagem Docker oficial |
| RNF-09 | Qualidade | Ruff sem avisos, mypy estrito, cobertura ≥ 85% em domain e application |
| RNF-10 | Estabilidade | SemVer; `schema_version` no YAML com migração automática |
| RNF-11 | Erros úteis | Erro de configuração aponta arquivo, linha, campo e sugestão |
| RNF-12 | Licença e citação | Licença permissiva, `CITATION.cff`, DOI por release |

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

### Exemplo de modelo YAML (`schema_version: 1`)

O formato está em [Model file](../reference/model-file.md) e é validado por
`omphys validate`. Exemplo pretendido para a fase 3, com os módulos `heat`,
`electric`, `multiphysics` e `bio`. Em 09/12/2026 já existem a física `electric_currents` e o
acoplamento `joule_heating` (escritos abaixo na sintaxe atual); `bioheat` e `thermal_damage`
(módulo `bio`, ADR 0032 proposta) e as saídas derivadas, como o volume da lesão, ainda são
planejados:

```yaml
schema_version: 1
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
| 2 | Em andamento | `omphys-electric` (`electric_currents`), `omphys-solid` (elástica linear, estado plano de tensão), `omphys-multiphysics` (`joule_heating`, `thermal_expansion`; segregado e monolítico, ADR 0018), MPI (testes em série e com `mpirun -n 2`), sondas (ADR 0019), mapeamento de nomes do CAD (RF-31), propriedades tabeladas em temperatura, física em parte das regiões (ADR 0025) | Hiperelasticidade (RF-15), eletrostática (RF-14), relatório de qualidade de malha (RF-04), refinamento local (RF-05), leitura de `.FCStd` (RF-32; baixa prioridade desde a ADR 0021) |
| 3 | Em andamento | `omphys-species` (RF-16), `omphys-pde` em forma de coeficientes e geral (RF-17, ADR 0026) com `omphys verify`, varreduras paramétricas (RF-22, ADR 0031), passos de autovalores e de segunda ordem no tempo (ADR 0028) | Módulo biomédico `omphys-bio` (RF-20, ADR 0032 aceita: Pennes `bioheat` e tecidos feitos; dano, ω_b(T) e SAR a seguir), gráficos e relatórios (RF-27), parâmetros da planilha do FreeCAD (RF-33) |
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
