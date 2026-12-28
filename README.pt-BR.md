# Omphys

<img src="gui/src/omphys_gui/icons/omphys.svg" alt="Ícone do Omphys: um O cortado por uma onda" width="96" align="right">

**Simulação multifísica aberta e modular para STEM.**

[Read in English](README.md)

O Omphys permite que estudantes e pesquisadores de qualquer área STEM montem,
rodem e verifiquem simulações multifísicas **descrevendo o problema em um
arquivo YAML**, sem escrever formas fracas, com resultados reprodutíveis e
rastreáveis.

Ele se apoia em ferramentas abertas consolidadas
([FEniCSx](https://fenicsproject.org/), [Gmsh](https://gmsh.info/),
[FreeCAD](https://www.freecad.org/), PETSc) e cresce **módulo a módulo**: cada
área entra como um pacote que se conecta a um núcleo que não conhece nenhuma
física específica.

> **Situação: em beta, com versões estáveis desde a 1.0.0 (13 de dezembro de 2026).** Núcleo, arquivo
> de modelo (`schema_version: 1`), adaptadores do Gmsh e do FEniCSx e todos os módulos abaixo
> rodam de ponta a ponta, estão verificados (soluções manufaturadas e analíticas) e
> concordam com uma solução de referência independente nos casos de validação. A partir da 1.0, o arquivo de modelo e a API
> pública só mudam de forma compatível dentro da série 1.x (versionamento semântico). O
> artigo está publicado como [preprint](https://doi.org/10.5281/zenodo.25166745). Ainda por vir: pacotes no conda-forge e a submissão ao JOSS.

## Por que o Omphys: o que ele acrescenta

O Omphys é **simulação multifísica baseada em equações, verificada e reprodutível, em
código aberto**. Na abordagem, fica mais perto das suítes multifísicas comerciais (físicas escolhidas numa descrição
do modelo, equações que o próprio usuário escreve, acoplamentos entre elas) do que de um
conjunto fixo de solvers; na licença e na transparência, é código aberto sobre o FEniCSx.
O que ele acrescenta:

- **Sua própria EDP no arquivo de modelo.** A física `pde` recebe uma equação escalar em
  *forma de coeficientes* ou *forma geral* (fluxo, fonte, armazenamento), escrita como
  expressões com unidades, conferidas contra o campo e traduzidas para UFL pelo módulo. Uma
  forma fraca restrita está planejada ([ADR 0026](docs/adr/0026-generic-pde.md)), ainda não
  disponível. Veja a [referência da `pde`](docs/reference/pde.md).
- **Biotransferência de calor** (`omphys-bio`): equação de Pennes com dano térmico de
  Arrhenius, volume da lesão (volume danificado) informado em cada execução e SAR como
  fonte, dada ou derivada do aquecimento Joule ([teoria](docs/theory/bioheat.md)).
- **Transporte de espécies com reações:** várias espécies diluídas, cinéticas de primeira
  ordem, lei de potência e Michaelis–Menten com fator de Arrhenius, estabilização SUPG
  ([teoria](docs/theory/species-transport.md)).
- **Verificação embutida.** Toda física traz taxas de convergência pelo método das soluções
  manufaturadas e casos analíticos, rodados no CI e documentados nas
  [páginas de teoria](docs/theory/index.md); `omphys verify` faz o mesmo estudo de
  convergência numa equação escrita pelo usuário
  ([guia](docs/how-to/verify-your-own-equation.md)); casos de transferência de calor são
  comparados com uma solução de referência independente em [`benchmarks/validation`](benchmarks/validation/README.md).
- **Execuções reprodutíveis.** Cada `omphys run` grava um `manifest.json` com o SHA-256 do
  modelo (e do arquivo CAD), as versões do Omphys, do Python e da plataforma, a malha
  (células, vértices), o grau dos elementos e os parâmetros de cada física em unidades SI
  (e, na `pde`, a equação), e os resumos dos campos com suas unidades.
- **Unidades explícitas, conferidas cedo.** Todo valor tem unidade; `omphys validate`
  confere dimensões (também dentro de expressões) sem o motor FEM, também no Windows, e
  aponta cada problema com arquivo, linha, campo e coluna.
- **Independente de interface gráfica.** Linha de comando (`validate`, `run`, `sweep`,
  `verify`, `mesh`), API Python, varreduras de parâmetros, MPI
  (`mpirun -n 4 omphys run ...`), elementos de Lagrange de ordem alta (até grau 3 onde a
  física oferece) e passo de tempo adaptativo. O FreeCAD é opcional: uma bancada
  (workbench) complementar usa o Omphys a partir do FreeCAD, mas nada no núcleo depende dele.
- **Física nova como pacote.** Cada física ou acoplamento é um pacote Python instalável à
  parte, encontrado por entry points, sob as mesmas regras de verificação
  ([criar um módulo](docs/how-to/create-a-module.md)).

Onde o Omphys se sobrepõe ao que já existe, ele diz. Transferência de calor, mecânica dos
sólidos, campos elétricos e acoplamentos termomecânicos também existem na bancada FEM do
FreeCAD, pelo Elmer e pelo CalculiX, que são maduros e mais amplos em vários aspectos.
Nesses problemas, a contribuição do Omphys é a verificação, o manifesto da execução e o uso
por scripts, pela linha de comando ou pelo Python, sem interface gráfica.

| | Omphys | FreeCAD FEM + Elmer / CalculiX |
| --- | --- | --- |
| Licença | Código aberto (BSD-3-Clause) | Código aberto (LGPL / GPL) |
| Problema descrito em | Um arquivo de texto YAML, rodado pela linha de comando ou pela API Python | Um documento do FreeCAD, montado na interface ou por script Python |
| Transferência de calor, mecânica dos sólidos, acoplamento termomecânico | Sim | Sim |
| Equações escritas pelo usuário | Forma de coeficientes e forma geral; forma fraca planejada | Não (equações prontas) |

## Arquitetura em resumo

| Nível | O que é | Exemplos |
| --- | --- | --- |
| **Núcleo** (`core/`) | Geometria, malha, materiais, estudos, solvers, resultados, verificação, registro de módulos. Não conhece nenhuma física. | `omphys` |
| **Módulos de física** | Uma equação de campo genérica, com suas condições de contorno | calor, elétrica, sólidos, espécies, PDE em forma de coeficientes |
| **Módulos de acoplamento** | Termos que ligam físicas | aquecimento Joule, expansão térmica |
| **Módulos de aplicação** | Físicas, materiais e exemplos de uma área | biomédico, eletrônica, geociências |

DDD (Domain-Driven Design) com arquitetura hexagonal; as regras de dependência
entre camadas são **verificadas no CI** pelo import-linter. Projeto completo em
[`docs/explanation/architecture.md`](docs/explanation/architecture.md) e nos
[ADRs](docs/adr/).

## Primeiros passos (desenvolvimento)

Requisitos: Python ≥ 3.12 e [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/janioanselmo/Omphys.git
cd Omphys
uv sync                       # núcleo + módulos oficiais + ferramentas
uv run omphys --version
uv run omphys modules         # lista e verifica os módulos instalados
uv run pytest                 # testes unitários (não precisam do motor FEM)
```

O motor FEM (dolfinx, PETSc, MPI, Gmsh) vem do conda-forge ou do Docker:

```bash
conda env create -f environment.yml && conda activate omphys
# ou
docker run --rm -it -v "$PWD":/work ghcr.io/janioanselmo/omphys omphys modules   # (ou construa: docker build -f docker/Dockerfile -t omphys .)
```

No Windows, use WSL2 ou Docker.

## Roteiro

| Fase | Escopo | Portão de qualidade |
| --- | --- | --- |
| 0 | Repositório, CI, regras de arquitetura, ADRs | CI verde e regras de camada aplicadas ✅ |
| 1 | Domínio do núcleo, YAML, Gmsh, módulo de calor, CLI, XDMF | MMS + solução analítica + igual a um caso de referência independente |
| 2 | Módulos elétrico, mecânico e multifísico; MPI; leitura de `.FCStd` | Um caso de validação publicado reproduzido |
| 3 | Módulo biomédico, transporte de espécies, PDE genérica, varreduras | Simulações reais da tese rodando no omphys |
| 4 | v1.0: documentação completa, workbench do FreeCAD, DOI, artigo | 1.0.0 lançada em 13/12/2026 com DOI ✅; preprint no Zenodo ✅; pacotes no conda-forge em revisão (submissão ao JOSS por volta de junho de 2027, depois de seis meses de histórico público) |
| 5 | Interface gráfica sobre a mesma API | — |

## Contribuindo, citação e licença

Veja [CONTRIBUTING.md](CONTRIBUTING.md), [CITATION.cff](CITATION.cff) e
[LICENSE](LICENSE) (BSD-3-Clause). O código do omphys é BSD-3-Clause; um pacote
distribuído que inclua o Gmsh (como a imagem Docker) fica sob GPL como um todo.
Veja o [ADR 0007](docs/adr/0007-license.md). Cada versão fica no Zenodo com DOI: todas as
versões em [10.5281/zenodo.25076339](https://doi.org/10.5281/zenodo.25076339); a 0.1.0 em
[10.5281/zenodo.25076340](https://doi.org/10.5281/zenodo.25076340); a 1.0.0 em
[10.5281/zenodo.25162688](https://doi.org/10.5281/zenodo.25162688); os das
outras versões estão no [README em inglês](README.md#citing).
