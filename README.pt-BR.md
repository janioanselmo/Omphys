# Omphys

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

> **Situação: pré-alfa (fase 0).** Arquitetura, ferramentas e sistema de
> módulos estão prontos; a primeira física (transferência de calor) está em
> implementação. Ainda não serve para uso em pesquisa.

## Por quê

Suítes multifísicas comerciais são poderosas, mas caras, fechadas e difíceis de
reproduzir. Bibliotecas FEM abertas são excelentes, mas exigem que cada usuário
escreva formas fracas. O omphys fica no meio: um arquivo de modelo declarativo
sobre um motor FEM moderno, com **verificação obrigatória para todo módulo**.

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
docker run --rm -it -v "$PWD":/work ghcr.io/janioanselmo/omphys omphys modules   # a partir da 0.1.0 (ou construa: docker build -f docker/Dockerfile -t omphys .)
```

No Windows, use WSL2 ou Docker.

## Roteiro

| Fase | Escopo | Portão de qualidade |
| --- | --- | --- |
| 0 | Repositório, CI, regras de arquitetura, ADRs | CI verde e regras de camada aplicadas ✅ |
| 1 | Domínio do núcleo, YAML, Gmsh, módulo de calor, CLI, XDMF | MMS + solução analítica + igual a um caso COMSOL de referência |
| 2 | Módulos elétrico, mecânico e multifísico; MPI; leitura de `.FCStd` | Um caso de validação publicado reproduzido |
| 3 | Módulo biomédico, transporte de espécies, PDE genérica, varreduras | Simulações reais da tese rodando no omphys |
| 4 | v1.0: documentação completa, workbench do FreeCAD, DOI, artigo | Artigo submetido |
| 5 | Interface gráfica sobre a mesma API | — |

## Contribuindo, citação e licença

Veja [CONTRIBUTING.md](CONTRIBUTING.md), [CITATION.cff](CITATION.cff) e
[LICENSE](LICENSE) (BSD-3-Clause). O código do omphys é BSD-3-Clause; um pacote
distribuído que inclua o Gmsh (como a imagem Docker) fica sob GPL como um todo.
Veja o [ADR 0007](docs/adr/0007-license.md). Cada versão fica no Zenodo com DOI: todas as
versões em [10.5281/zenodo.25076339](https://doi.org/10.5281/zenodo.25076339); a 0.1.0 em
[10.5281/zenodo.25076340](https://doi.org/10.5281/zenodo.25076340).
