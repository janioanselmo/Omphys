<!-- doc: estado -->

# Ações do Jânio (Omphys)

Preparado em 09/12/2026 pela sessão principal; nada foi enviado ou criado em nome do Jânio.

Este documento é só um roteiro. Nenhuma conta foi criada, nenhum termo foi aceito e nenhum
formulário foi enviado. O que não pôde ser confirmado na web ou no repositório está marcado
**(conferir)**. Os números de linha do artigo valem para a `origin/main` de 09/12/2026 (o
checkout local ainda não tinha o merge do PR #139).

---

## 1. PyPI e Zenodo (ticket `FIRST_RELEASE_SETUP`)

**Estado medido em 09/12/2026:** o ambiente `pypi` **já existe** no GitHub, com o Jânio como
revisor obrigatório e só as tags `v*.*.*` liberadas (`gh api repos/janioanselmo/Omphys/environments`).
Não precisa criar de novo; o passo 1.4 é só para conferir.

### 1.1 Conta PyPI e 2FA

| # | Onde | O que fazer | Fonte |
| --- | --- | --- | --- |
| 1 | <https://pypi.org/account/register/> | Criar a conta (se ainda não tiver), confirmar o e-mail pelo link recebido. | <https://pypi.org/help/#account-recovery> (conferir) |
| 2 | Canto superior direito → *Account settings* → *Two factor authentication* | Ativar 2FA: *Add 2FA with authentication application* (TOTP, ex.: Microsoft/Google Authenticator) ou chave de segurança. O PyPI exige 2FA para publicar. | <https://pypi.org/help/#twofa> |
| 3 | Mesma página → *Recovery codes* | Gerar e guardar os códigos de recuperação fora do computador. | <https://pypi.org/help/#recoverycodes> (conferir) |

### 1.2 Um "pending trusted publisher" por pacote (7 linhas)

Caminho: menu da **conta** (não de projeto) → *Your account* → **Publishing**
(<https://pypi.org/manage/account/publishing/>) → aba **GitHub** → preencher → **Add**.
Fonte: <https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/> e
`docs/how-to/make-a-release.md` ("One-time setup", item 1). Os nomes vêm de `PACKAGES` em
`scripts/release.py` (linhas 36–44) e do `name` de cada `pyproject.toml`.

| # | PyPI Project Name | Owner | Repository name | Workflow name | Environment name | Feito? |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `omphys` | `janioanselmo` | `Omphys` | `release.yml` | `pypi` | |
| 2 | `omphys-heat` | `janioanselmo` | `Omphys` | `release.yml` | `pypi` | |
| 3 | `omphys-electric` | `janioanselmo` | `Omphys` | `release.yml` | `pypi` | |
| 4 | `omphys-solid` | `janioanselmo` | `Omphys` | `release.yml` | `pypi` | |
| 5 | `omphys-species` | `janioanselmo` | `Omphys` | `release.yml` | `pypi` | |
| 6 | `omphys-pde` | `janioanselmo` | `Omphys` | `release.yml` | `pypi` | |
| 7 | `omphys-multiphysics` | `janioanselmo` | `Omphys` | `release.yml` | `pypi` | |

Atenção:

- Escrever exatamente assim: `Omphys` com O maiúsculo (nome do repositório), `release.yml` só o
  nome do arquivo (sem `.github/workflows/`), `pypi` em minúsculas.
- O pending publisher **não reserva o nome**: se alguém registrar o nome antes do primeiro envio,
  ele fica inválido (fonte acima). Por isso a tag `v0.1.0` deve sair logo depois.

### 1.3 Zenodo

| # | Onde | O que fazer | Fonte |
| --- | --- | --- | --- |
| 1 | <https://zenodo.org/login> | **Log in with GitHub** e autorizar o aplicativo Zenodo na conta `janioanselmo`. | <https://help.zenodo.org/docs/github/enable-repository/> (página não abriu pela ferramenta; conferir) |
| 2 | Menu do usuário (canto superior direito) → **GitHub** (<https://zenodo.org/account/settings/github/>) | Clicar em **Sync now** para listar os repositórios. | idem (conferir rótulos) |
| 3 | Lista de repositórios | Ligar a chave de `janioanselmo/Omphys` (fica verde/"On"). | idem |
| 4 | — | Nada mais: só as **releases publicadas depois** de ligar a chave são arquivadas e ganham DOI. Os metadados vêm do `.zenodo.json` da raiz (título, autor, licença `bsd-3-clause`, palavras-chave). | <https://help.zenodo.org/docs/github/enable-repository/> (conferir) |
| 5 (opcional) | `.zenodo.json` e `CITATION.cff` | Hoje o autor no `.zenodo.json` só tem o nome (`"Anselmo, Jânio"`). Se quiser ORCID e afiliação no DOI, mandar os dados à sessão principal **antes** da tag (formato: `"orcid": "0000-0000-0000-0000"`, `"affiliation": "..."`). | `.zenodo.json` do repositório |

### 1.4 Ambiente `pypi` no GitHub (só conferir)

| # | Onde | O que deve estar | Estado em 09/12/2026 |
| --- | --- | --- | --- |
| 1 | <https://github.com/janioanselmo/Omphys/settings/environments> | Ambiente `pypi` existe | Sim |
| 2 | `pypi` → *Deployment protection rules* | *Required reviewers*: `janioanselmo` | Sim |
| 3 | `pypi` → *Deployment branches and tags* | Só a regra de tag `v*.*.*` | Sim |

### 1.5 Como conferir

| Site | O que deve aparecer |
| --- | --- |
| PyPI, *Your account → Publishing* | Seção **Pending publishers** com 7 linhas, uma por nome da tabela 1.2, cada uma com `janioanselmo/Omphys`, `release.yml`, ambiente `pypi`. |
| PyPI, *Account settings* | 2FA ativo (aparece o método cadastrado). |
| Zenodo, *GitHub* | `janioanselmo/Omphys` na lista de repositórios ativados ("enabled"/chave ligada). |
| GitHub, *Settings → Integrations → Applications → Authorized OAuth Apps* | "Zenodo" autorizado (conferir nome exato). |

### 1.6 Depois que a tag existir (feito pela sessão principal)

A tag `v0.1.0` dispara o `release.yml`: build → imagem testada → **espera a sua aprovação** no
ambiente `pypi` (aba *Actions*, botão *Review deployments* → *Approve and deploy*) → PyPI →
release no GitHub (o Zenodo gera o DOI) → imagem no GHCR → `.wsl` e inventário anexados.
Depois do primeiro envio ao GHCR, o Jânio precisa tornar o pacote público
(`docs/how-to/make-a-release.md`, item 4): *perfil → Packages → omphys → Package settings →
Change visibility → Public*, e conferir em *Manage Actions access* que o repositório `Omphys`
tem *Write*.

**Avisar a sessão principal:** "PyPI: 7 pending publishers criados e conferidos; 2FA ativo;
Zenodo ligado em janioanselmo/Omphys; pode criar a tag v0.1.0." (e, se quiser, ORCID/afiliação
para o `.zenodo.json`).

---

## 2. SignPath (ticket `SIGNPATH_APPLICATION`)

### 2.1 Requisitos da SignPath Foundation × situação do Omphys

Fonte das condições: <https://signpath.org/terms>. Formulário: <https://signpath.org/apply>
(a página é gerada por script e não abriu pela ferramenta; os campos abaixo vêm de um relato de
terceiro, <https://zenn.dev/shm_7ec/articles/signpath-oss-code-signing?locale=en>, **conferir**).
A SignPath assina scripts PowerShell (`.ps1`) por Authenticode (elemento `<powershell-file>`):
<https://docs.signpath.io/artifact-configuration/reference>.

| # | Requisito (signpath.org/terms) | Omphys em 09/12/2026 | Ação |
| --- | --- | --- | --- |
| 1 | Licença OSI, sem dupla licença comercial | BSD-3-Clause (ADR 0007) | ok |
| 2 | Sem componentes proprietários | ok no código; o código de referência só aparece como referência de validação, fora do git | ok |
| 3 | Mantido ativamente | ok (commits diários) | ok |
| 4 | **Já lançado na forma que será assinada** | **Não cumpre**: não há release; o `Install-Omphys.ps1` está no PR #141, ainda aberto | Inscrever-se **depois** da v0.1.0 com o script anexado à release |
| 5 | Funcionalidade descrita na página de download | `docs/how-to/use-on-windows.md` (PR #141) | ok depois do merge |
| 6 | Só artefatos do próprio código | ok | ok |
| 7 | Mudanças no sistema avisadas | o script avisa antes de instalar o WSL (pede administrador) e antes de substituir a distribuição | ok |
| 8 | Desinstalação | `-Uninstall` | ok |
| 9 | **MFA de todos os membros** no GitHub e na SignPath | 2FA do GitHub do Jânio: não deu para medir pela API (conferir em <https://github.com/settings/security>) | Conferir/ativar |
| 10 | **Papéis definidos**: Authors, Reviewers, Approvers | Não documentado; hoje o Jânio é os três | A sessão principal escreve |
| 11 | **Seção/link "Code signing policy"** na página inicial e na de download, com a frase de atribuição, os papéis e a declaração de privacidade | **Não existe** | A sessão principal cria `docs/code-signing-policy.md` + link no README e no `use-on-windows.md` |
| 12 | Build verificável no CI, aprovação manual de cada assinatura | `release.yml` só por tag `v*.*.*`, `main` protegida, ambiente `pypi` com aprovação | ok; a integração com a SignPath vem depois da aprovação |
| 13 | Evidência de uso (não está nos termos) | O relato da Zenn diz que a inscrição dele foi **recusada por falta de evidência de uso por terceiros** | Risco: anexar o que houver (downloads do PyPI, DOI do Zenodo, artigo JOSS submetido) |

### 2.2 Passos de envio

| # | Passo | Observação |
| --- | --- | --- |
| 1 | Esperar a v0.1.0 publicada com o `Install-Omphys.ps1` anexado (requisito 4) e a página "Code signing policy" no ar (requisito 11). | A sessão principal avisa quando estiver pronto. |
| 2 | Conferir 2FA no GitHub (<https://github.com/settings/security>). | Requisito 9. |
| 3 | Abrir <https://signpath.org/apply> e preencher com o texto da seção 2.3 (repositório, licença, URL de download, descrição). | Campos segundo o relato da Zenn (conferir na página). |
| 4 | Usar um e-mail que você responda; a SignPath pode fazer perguntas. | Tempo de análise: "alguns dias" segundo o relato (conferir). |
| 5 | Se aprovado: criar a conta na SignPath.io com MFA e mandar à sessão principal o *organization ID* e o *project slug*; ela faz a integração no `release.yml`. | Nenhum segredo deve ir para o chat: o token de API vai direto para *Settings → Secrets* do repositório pelo Jânio. |

### 2.3 Texto da inscrição (em inglês, pronto para colar)

> **Project name:** Omphys
>
> **Repository:** https://github.com/janioanselmo/Omphys
>
> **License:** BSD-3-Clause (OSI-approved), for the whole repository; no proprietary
> components and no commercial dual licensing.
>
> **Homepage / documentation:** https://janioanselmo.github.io/Omphys/
>
> **Download page:** https://github.com/janioanselmo/Omphys/releases
>
> **Description:** Omphys is an open-source multiphysics simulator for science and
> engineering. Users describe a problem (geometry, materials, physics, boundary conditions,
> study) in a YAML model file; a physics-agnostic core built on FEniCSx and Gmsh assembles
> and solves the finite element weak forms, and physics modules (heat transfer, electric
> currents, solid mechanics, species transport, generic PDEs and their couplings) plug into
> it as separate packages. Every physics is verified with manufactured solutions and
> analytical cases, and the results were cross-checked against a commercial code. It is used
> from the command line, from Python and as a solver of the FreeCAD FEM workbench. The Python
> packages are published on PyPI (omphys and omphys-* modules) and every release is archived
> on Zenodo with a DOI.
>
> **What we want to sign:** `Install-Omphys.ps1`, a PowerShell script attached to each GitHub
> release that installs the Omphys engine on Windows as a WSL distribution (it checks
> Windows and WSL, downloads the release's `.wsl` file, verifies its SHA-256, imports it and
> writes a small configuration file used by the FreeCAD add-on; it also has an `-Uninstall`
> option). Later, any Windows installer we ship (for example an `.exe` or `.msi`) built by
> the same pipeline. Today the script is published unsigned, with its SHA-256 in the release
> notes, and Windows users have to bypass the execution policy to run it.
>
> **Signing policy:** we will only sign artifacts produced by our GitHub Actions release
> workflow (`.github/workflows/release.yml`) from a version tag `vX.Y.Z` on the protected
> `main` branch. `main` accepts changes only through pull requests with all required checks
> green (lint, strict type checking, architecture rules, unit and FEM integration tests),
> also for administrators, with no force-push. The release job runs in a GitHub environment
> that requires manual approval by the maintainer, and every signing request will also be
> approved manually. Workflows pin third-party actions by commit SHA. All maintainers use
> multi-factor authentication on GitHub and will on SignPath. The project does not collect
> or transmit user data; the installer only downloads the release files from GitHub.
>
> **Team roles:** Author, reviewer and approver: Jânio Anselmo (https://github.com/janioanselmo).
> Code signing policy: https://janioanselmo.github.io/Omphys/code-signing-policy.html
> *(página ainda a criar; conferir o endereço final com a sessão principal)*.

**Avisar a sessão principal:** "SignPath: inscrição enviada em DD/MM/AAAA" (ou "aprovada; org
ID e project slug: …"), para ela registrar no ticket e, se aprovado, integrar no `release.yml`.

---

## 3. Teste do instalador num Windows 11 limpo (VirtualBox)

### 3.1 Aviso importante: o WSL2 provavelmente **não** funciona dentro da VM neste PC

- O PC é Windows 11 Home Single Language: sem Windows Sandbox e sem Hyper-V Manager.
- Este PC **já usa WSL2** (`Ubuntu-26.04` rodando em 09/12/2026). Com o WSL2 ativo, o
  hipervisor do Windows fica ligado e o VirtualBox passa a rodar "por cima" dele (modo NEM, a
  tartaruga verde no canto da janela da VM). Relatos indicam que, com o Hyper-V/hipervisor do
  Windows ativo, a opção **Nested VT-x/AMD-V** do VirtualBox não funciona (fica cinza ou não
  tem efeito), e então o WSL2 **dentro** da VM falha (erro típico `0x80370102`):
  <https://www.thewindowsclub.com/enable-nested-vt-x-amd-v-grayed-out-in-virtualbox>,
  <https://learn.microsoft.com/en-us/answers/a/1961637>,
  <https://forums.docker.com/t/host-win-10-pro-virtualbox-guest-win-11-pro-docker-desktop-not-working-wsl2/144185>.
  O VirtualBox 7.2 corrigiu um defeito de virtualização aninhada em Intel
  (<https://docs.oracle.com/en/virtualization/virtualbox/7.2/relnotes/ChangeLog.html>), mas não
  achei confirmação de WSL2 funcionando num convidado Windows 11 com o hospedeiro usando WSL2.
  **Conclusão: (conferir) na prática, mas a expectativa é que não funcione.**
- Desligar o hipervisor no hospedeiro (`bcdedit /set hypervisorlaunchtype off` + reinício)
  talvez liberasse o VT-x para o VirtualBox, mas **para o WSL2 do próprio PC** (o ambiente
  `omphys` de desenvolvimento) até religar. Não recomendo.

**O que a VM ainda testa bem:** caminho "WSL ausente" até o pedido de reinício (código 4),
política de execução e SmartScreen do script baixado, `-WhatIf`, mensagens. A importação do
`.wsl` e o teste de fumaça provavelmente falham por falta de virtualização.

**Alternativas para o teste completo (em ordem de preferência):**

| # | Alternativa | Cobre | Não cobre |
| --- | --- | --- | --- |
| A | **Outro PC/notebook com Windows 11** (de preferência formatado ou recém-comprado) | tudo, inclusive reinício e tempo real de instalação | — |
| B | **Conta de usuário nova neste PC**, local, com espaço e acento no nome (ex.: `Jânio Teste`) | nome com espaço/acento, importação do `.wsl`, `engine.json` em outro `%APPDATA%`, FreeCAD achando o motor, `-Force`, `-Uninstall`, política de execução | WSL ausente/reinício (o WSL já está instalado na máquina). Observação: a conta atual (`ENSA Tecnologia`) já tem espaço no nome |
| C | **VM VirtualBox** (seção 3.2) | WSL ausente → reinício → reexecução; SmartScreen/política de execução | importação e fumaça (provável falha de virtualização) |

Criar a conta local da alternativa B: *Configurações → Contas → Outros usuários → Adicionar
conta → "Não tenho as informações de entrada dessa pessoa" → "Adicionar um usuário sem uma
conta da Microsoft"* (conferir os rótulos no Windows 11 21H2 desta máquina, build 22000).

### 3.2 Montar a VM (se for fazer a alternativa C)

| # | Item | Valor / passo | Fonte |
| --- | --- | --- | --- |
| 1 | VirtualBox | 7.2.22, "Windows hosts" | <https://www.virtualbox.org/wiki/Downloads> |
| 2 | ISO do Windows 11 | *Download Windows 11 Disk Image (ISO) for x64 devices* → edição → idioma "Português (Brasil)" → *Confirmar* → *64-bit Download*. O link vale 24 h; conferir o SHA-256 listado na página com `Get-FileHash`. | <https://www.microsoft.com/software-download/windows11> |
| 3 | Requisitos mínimos do Windows 11 | 2 núcleos, 4 GB de RAM, 64 GB de disco, UEFI com Secure Boot, TPM 2.0 | <https://www.microsoft.com/en-us/windows/windows-11-specifications> |
| 4 | Nova VM | Tipo *Microsoft Windows*, versão *Windows 11 (64-bit)*; marcar **Skip Unattended Installation** para instalar à mão | <https://pureinfotech.com/install-windows-11-virtualbox/> (conferir rótulos) |
| 5 | Sistema → Placa-mãe | **Enable EFI** ligado; **Enable Secure Boot** ligado; **TPM 2.0** | <https://www.makeuseof.com/virtualbox-7-secure-boot-tpm/> |
| 6 | Sistema → Processador | 4 CPUs; **Enable Nested VT-x/AMD-V** ligado (se estiver cinza: `VBoxManage modifyvm "Win11Teste" --nested-hw-virt on`) | <https://www.thewindowsclub.com/enable-nested-vt-x-amd-v-grayed-out-in-virtualbox> |
| 7 | Memória | 8 GB (o mínimo é 4 GB; o WSL e a importação de ~1 GB pedem folga) | premissa |
| 8 | Disco | VDI dinâmico, 100 GB (a distribuição descompactada tem ~3,3 GB, ADR 0030/PR #135) | premissa |
| 9 | Instalação | Windows 11 Home pede internet e conta Microsoft na primeira configuração (página de requisitos). Para um usuário local com acento, usar a edição Pro sem chave ("Não tenho uma chave de produto") ou criar a conta local depois (3.1, alternativa B) (conferir). | <https://www.microsoft.com/en-us/windows/windows-11-specifications> |
| 10 | Conferir virtualização dentro da VM | Gerenciador de Tarefas → Desempenho → CPU → "Virtualização: Habilitado". Se aparecer "Desabilitado", o WSL2 não vai funcionar (ver 3.1). | (conferir) |

### 3.3 Obter o script e o `.wsl` (no PC principal; copiar para a VM por pasta compartilhada ou pen drive)

O `.wsl` sai do artefato `engine-assets` do workflow "Engine image" e **expira em 7 dias**.
Em 09/12/2026 existiam dois (935 MB, expiram em 16/12/2026): runs `48426845033` e `48422028135`.
O melhor é a sessão principal disparar um run novo na `main` depois do merge do #141 e do #136
(para o `.wsl` ter o `omphys engine-file`).

| # | Comando (PowerShell, no PC principal) | O que faz |
| --- | --- | --- |
| 1 | `gh run list --workflow image.yml -L 5` | Ver o run mais recente com sucesso |
| 2 | `gh run download <id-do-run> -R janioanselmo/Omphys -n engine-assets -D "$HOME\Downloads\engine-assets"` | Baixa `Omphys-<versão>.wsl`, `Omphys-<versão>-SHA256SUMS.txt` e o inventário de licenças |
| 3 | Antes do merge do #141: `git -C "F:\Meus Programas\Omphys" show origin/feat/install-omphys-ps1:installer/windows/Install-Omphys.ps1 > "$HOME\Downloads\Install-Omphys.ps1"` — **atenção**: o `>` do Windows PowerShell 5.1 grava UTF-16; melhor baixar pelo navegador em `https://github.com/janioanselmo/Omphys/blob/feat/install-omphys-ps1/installer/windows/Install-Omphys.ps1` → *Download raw file* (isso também testa a "marca da web") | O script |

### 3.4 Roteiro de teste

Na VM (alternativa C) ou na conta nova (alternativa B). Abrir o PowerShell **normal** (não como
administrador) na pasta onde estão o script e a pasta `engine-assets`.

| # | Passo | Comando | O que conferir | Passou/falhou |
| --- | --- | --- | --- | --- |
| 1 | Política de execução do script baixado pelo navegador | `.\Install-Omphys.ps1 -WhatIf` | Esperado: bloqueado ("execução de scripts foi desabilitada" ou "não está assinado digitalmente"). Anotar a mensagem exata. Referência: <https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_execution_policies> | |
| 2 | Marca da web e SmartScreen | Botão direito no arquivo → Propriedades | Aparece "Este arquivo veio de outro computador… Desbloquear"? Algum aviso do SmartScreen/Defender ao baixar ou abrir? Anotar | |
| 3 | Execução pelo caminho documentado | `powershell -ExecutionPolicy Bypass -File .\Install-Omphys.ps1 -WslFile .\engine-assets\Omphys-<versão>.wsl -WhatIf` | Código de saída 0 (`$LASTEXITCODE`); lista o que faria, nada muda | |
| 4 | **WSL ausente** (só na VM) | `wsl --status` antes; depois `powershell -ExecutionPolicy Bypass -File .\Install-Omphys.ps1 -WslFile .\engine-assets\Omphys-<versão>.wsl` | Pede administrador uma vez (UAC) para `wsl --install --no-distribution`; termina com código **4** e a mensagem "restart Windows and run the same command again"? Anotar o tempo | |
| 5 | **Reinício e reexecução** (só na VM) | Reiniciar o Windows; repetir o comando do passo 4 | Continua sem pedir de novo o WSL; `wsl --version` ≥ 2.4.4. Se falhar com `0x80370102`/virtualização: é o limite da VM (3.1), anotar e parar aqui | |
| 6 | **`--from-file` com `--no-launch`** | (o mesmo comando; o script usa `wsl --install --from-file <arquivo> --name Omphys --no-launch`) | Sem erro de opção desconhecida; `wsl -l -v` mostra `Omphys` versão 2. Anotar tempo de instalação e o tamanho do `ext4.vhdx` (padrão em `%LOCALAPPDATA%\wsl\…`, conferir) | |
| 7 | Teste de fumaça | `wsl -d Omphys --exec omphys --version` | Imprime a versão (ex.: `0.1.0` ou `dev-…`) | |
| 8 | **Usuário com espaço e acento** (conta `Jânio Teste`) | `Get-Content "$env:APPDATA\Omphys\engine.json"` | Arquivo existe, `"mode": "wsl"`, `"wsl_distribution": "Omphys"`; o caminho com espaço e acento não quebrou | |
| 9 | FreeCAD acha o motor | No FreeCAD (se instalado nessa conta): bancada FEM → *Solve → Check Omphys engine* | Relatório mostra `omphys --version` e `omphys modules` sem erro | |
| 10 | **Reexecução sem `-Force`** | repetir o comando do passo 4 | Avisa que a distribuição `Omphys` existe e que arquivos dentro dela se perdem; responder "não" → código 7 (cancelado) | |
| 11 | **Reexecução com `-Force`** | `… -WslFile … -Force` | Substitui sem perguntar; código 0 | |
| 12 | **`-Uninstall`** | `powershell -ExecutionPolicy Bypass -File .\Install-Omphys.ps1 -Uninstall` | Pergunta; depois `wsl -l -v` sem `Omphys` e `engine.json` removido (só se apontava para `Omphys`); código 0 | |
| 13 | Download pela release (só depois da v0.1.0) | `powershell -ExecutionPolicy Bypass -File .\Install-Omphys.ps1` (sem `-WslFile`) | Baixa `.wsl` e SHA256SUMS da última release, confere o SHA-256, instala; anotar tempo de download | |

Códigos de saída do script (cabeçalho do `Install-Omphys.ps1`): 0 ok; 1 erro inesperado; 2 Windows
não suportado; 3 WSL ausente/antigo; 4 reiniciar; 5 release/download; 6 SHA-256; 7 cancelado;
8 importação; 9 fumaça; 10 engine file; 11 `-Uninstall`. Ver o código com `$LASTEXITCODE`.

**Avisar a sessão principal:** a tabela 3.4 preenchida (passou/falhou + mensagens anotadas),
qual alternativa foi usada (A, B ou C), tempo de instalação e tamanho em disco.

---

## 4. Teste do FreeCAD pela interface (ticket `FREECAD_FEM_SOLVER`)

Motor: o ambiente de desenvolvimento no WSL (`Ubuntu-26.04`, distribuição padrão nesta máquina;
modo `wsl` com micromamba, que é o padrão do add-on no Windows). FreeCAD 1.1.4 em
`C:\Program Files\FreeCAD 1.1`. Observação: o `package.xml` pede FreeCAD 26.3, mas copiando a
pasta à mão esse limite não se aplica, e o teste sem interface (`freecad_smoke.py`) já passou no
1.1.4 desta máquina (PR #66). Fonte dos passos: `docs/how-to/use-omphys-in-freecad.md` (seções 2–4)
e o corpo do PR #66 ("For the author").

**Caso analítico (o mesmo do `freecad_smoke.py`):** caixa 100 × 20 × 20 mm, condutividade
50 W/(m·K), **400 K** na face em x = 0 e **fluxo de 5000 W/m² entrando** na face em x = 100 mm.
Esperado: temperatura de **400 K a 410 K** (400 + 5000 × 0,1 / 50 = 410 K, mais quente onde o
calor entra) e fluxo de calor na face de temperatura de **+2 W** saindo do corpo
(5000 × 0,02 × 0,02 = 2 W). Fontes: `integrations/freecad_workbench/tests/freecad_smoke.py`
linhas 15–20 e 124 (400 a 410 K); sinal do fluxo em
`integrations/freecad_workbench/tests/test_analytic_cases.py` linhas 184–204 (fluxo positivo
quando sai do corpo pela face de temperatura).

| # | Passo | Como | O que conferir | Passou/falhou |
| --- | --- | --- | --- | --- |
| 1 | Teste sem interface primeiro | PowerShell na raiz do repositório: `& "C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe" integrations\freecad_workbench\tests\freecad_smoke.py` | Última linha `SMOKE OK` | |
| 2 | Achar a pasta `Mod` | Abrir o FreeCAD → *Exibir → Painéis → Console Python* → `App.getUserAppDataDir()` | Anotar a pasta (no 1.1 pode ser `%APPDATA%\FreeCAD\v1-1\`, conferir); a pasta do add-on é `<essa pasta>\Mod\OmphysFem` | |
| 3 | Ligar o add-on | Fechar o FreeCAD; PowerShell: `New-Item -ItemType Junction -Path "<pasta do passo 2>\Mod\OmphysFem" -Target "F:\Meus Programas\Omphys\integrations\freecad_workbench"` (junção não pede administrador; ou copiar a pasta) | A pasta `OmphysFem` mostra `InitGui.py` | |
| 4 | Conferir o motor | Abrir o FreeCAD → bancada **FEM** → *Solve → Check Omphys engine* | Relatório mostra os comandos `wsl.exe … omphys --version` e `omphys modules` e as saídas, sem erro; aviso de versão só se major/minor diferirem | |
| 5 | Geometria | *Part* → Cubo; propriedades: Length 100 mm, Width 20 mm, Height 20 mm | Caixa de 100 × 20 × 20 mm | |
| 6 | Análise e material | FEM → *Analysis container*; *Material for solid*: condutividade térmica `50 W/m/K` | Material na análise | |
| 7 | Condições | *Constraint temperature* na face x = 0 (Face1), 400 K; *Constraint heat flux* na face x = 100 mm (Face2), tipo fluxo (no 1.1.4 `DFlux`), 5000 W/m² | As duas condições na análise | |
| 8 | Malha | *Gmsh mesh*, tamanho máximo 10 mm (não precisa malhar) | Objeto de malha na análise | |
| 9 | Solver | *Solve → Solver Omphys* (AnalysisType Stationary); duplo clique → **Write**/**Run** (Check → Prepare → Solve → Results) | O log aparece linha a linha no painel | |
| 10 | Resultado | Objeto `SolverOmphys_main_heat` sobre a caixa (em mm); escala de cores | **mín. 400 K, máx. 410 K** (tolerância 1e-6 K no smoke) | |
| 11 | Resumo | Abrir `SolverOmphys_Output` | Faixa 400–410 K; fluxo na face de temperatura ≈ **+2 W**; aviso "`heat_flow` positivo saindo do corpo" | |
| 12 | Segunda rodada | Rodar de novo | Reusa os mesmos objetos (não duplica) | |
| 13 | Abort | Pôr `ElementDegree` = 3 e malha mais fina (ex.: 2 mm) para demorar; *Abort* no meio | Para a execução sem travar o FreeCAD | |
| 14 | Risco conhecido | Observar o console/Report view durante *Results* | Nenhum erro de "thread"/GUI ao criar objetos (risco anotado no PR #66) | |

**Avisar a sessão principal:** a tabela preenchida, a pasta do passo 2 e qualquer mensagem de
erro do Report view (copiar o texto).

---

## 5. `TODO(author)` do artigo JOSS (ticket `JOSS_PAPER`)

Arquivos na `origin/main` (merge do PR #139). Formatos: ORCID em <https://orcid.org> (16 dígitos,
`0000-0000-0000-0000`, conferir no seu perfil); ROR da instituição em <https://ror.org> (busca
pelo nome; formato `https://ror.org/0xxxxxx`); regras do JOSS em
<https://joss.readthedocs.io/en/latest/paper.html> (conferir a seção sobre IA e impacto).

| Arquivo:linha | O que pede | Sugestão de texto ou decisão | Por quê |
| --- | --- | --- | --- |
| `paper/paper.md:12` | ORCID real | Copiar do perfil em orcid.org (`orcid: 0000-…`); se não tiver, criar a conta (grátis) | O JOSS pede ORCID dos autores; não inventar |
| `paper/paper.md:15` | Afiliação, cidade, país | Decidir: universidade do mestrado/doutorado (UFSC?) ou a empresa (`ENSA Tecnologia, Palhoça, Brazil`), ou as duas (índices 1 e 2). Formato: `Nome da instituição, Cidade, Country` | Depende de qual vínculo você quer no artigo (e se a universidade deve aparecer) |
| `paper/paper.md:17` | ROR (opcional) | Buscar em ror.org; se a afiliação for a ENSA, provavelmente não há ROR: apagar a linha | Opcional no JOSS |
| `paper/paper.md:18` | Data da submissão | Trocar no dia do envio (formato `9 December 2026`, em inglês) | O JOSS usa a data do cabeçalho |
| `paper/paper.md:164` | *Research impact statement* com evidência real | Listar só o que existir no envio: downloads do PyPI (<https://pypistats.org/packages/omphys>), DOI do Zenodo, disciplinas/orientações que usaram, contribuições externas, uso em projetos (sem nome de cliente sem autorização). **Não enviar com o texto provisório** | O JOSS avalia impacto/uso; frase genérica atrasa a revisão |
| `paper/paper.md:169` | Versão e DOI do Zenodo | Depois da v0.1.0 (seção 1): `version 0.1.0, archived on Zenodo (doi:10.5281/zenodo.NNNNNNN)`; no envio, usar a versão mais recente | O DOI só existe depois da release |
| `paper/paper.md:170` | Uso em pesquisa e ensino | Uma ou duas frases verdadeiras: em que disciplina, laboratório ou trabalho o Omphys é usado | Só você sabe |
| `paper/paper.md:177` | Revisar o *AI usage disclosure* | O texto atual (linhas 179–187) descreve o uso real (Claude Code, sob sua direção, com CI). Sugestão: manter, conferindo se "reviewed the changes" é exato; se a revisão foi por amostragem, dizer isso | O JOSS exige declaração exata |
| `paper/paper.md:190` | Financiamento e agradecimentos | Se não houve: `This work received no specific funding.` Se houve bolsa (CAPES, CNPq, FAPESC…), nome da agência e número do processo, do termo de outorga | Exigência comum; não inventar agência |
| `paper/paper.bib:4` | Aviso geral dos itens a conferir | Nada a escrever; some quando os itens abaixo forem resolvidos | — |
| `paper/paper.bib:130` | Citação do Elmer | Decidir: manter como software pelo site (como está) ou citar o livro/capítulo usual do Elmer (Malinen e Råback, 2013) se você tiver a referência completa | A referência usual não foi confirmada na web |
| `paper/paper.bib:139` | Versões do código de referência e do outro código comercial | código de referência: `6.4` está certo (é a versão usada no benchmark, `benchmarks/validation/heat_plate_reference`). outro código comercial: não foi usado em nenhuma comparação; sugestão: tirar a versão e citar só como produto (como está), ou tirar a citação se o texto não precisar | Citar versão só do que foi usado |
| `paper/paper.bib:176` | Manter ou tirar Cockburn (2005) | Sugestão: **manter** (é a origem do termo "arquitetura hexagonal", citada em `paper.md:95`) e acrescentar `note = {Accessed …}` com a data | Artigo web sem DOI é aceito como `@misc` com URL |

**Avisar a sessão principal:** os dados (ORCID, afiliação, financiamento) e as decisões por
linha, para ela aplicar no `paper/` (e no `.zenodo.json`/`CITATION.cff`, se quiser).

---

## Depois de cada item, avise a sessão principal com:

1. **PyPI/Zenodo:** "7 pending publishers criados e conferidos, 2FA ativo, Zenodo ligado; pode
   criar a tag v0.1.0" (+ ORCID/afiliação para o `.zenodo.json`, se quiser). Na release, aprovar
   o *Review deployments* do ambiente `pypi` e, depois, tornar público o pacote no GHCR.
2. **SignPath:** "inscrição enviada em DD/MM/AAAA" ou "aprovada: org ID … e project slug …"
   (antes, pedir à sessão principal a página "Code signing policy").
3. **Instalador:** a tabela 3.4 preenchida, a alternativa usada (A/B/C), tempo e tamanho em disco.
4. **FreeCAD:** a tabela 4 preenchida e o texto de qualquer erro do Report view.
5. **Artigo:** os dados e decisões da tabela 5, linha por linha.
