# Validation plan for version 2.0

What the repository tests today, measured, and what must pass before 2.0.0 is published. The battery runs on a
release candidate (`2.0.0-rc1`); a correction means running again what it touches. The results of the comparisons themselves are
in [Accuracy and limits](../reference/accuracy.md). Measured on 31 December 2026, on `main` at `cfdd3664`.

## What is tested today

### How it was measured

```bash
uv run python scripts/coverage_matrix.py                             # the tables below
uv run python scripts/coverage_matrix.py --list bioheat axisymmetric # the tests behind a cell
uv run pytest --collect-only -q                                      # 8556 tests on a PC without the engine
```

The script reads the source of the 1729 integration test functions of the core and the modules, and runs none. Each cell has the number of tests
that *mention* the combination, then the kinds of proof found among them:

| Letter | Proof |
| --- | --- |
| M | Manufactured solution, with its order of convergence |
| R | Independent reference: another program or published values |
| A | Analytic: solved in closed form or by hand |
| m, r, a | The same, but only the description of the file says so, not that of the test |
| - | None of these words: a comparison between two ways of solving, a refusal, or only that it runs |

**A number is an upper bound, and no proof.** A helper that knows four spaces counts in all four, and the letters are of
the row and column, not of one test. A **0** is the useful sign: no test mentions the combination. A zero may
also be a combination that the program does not offer (marked below).

The three tables below are of the evening of the same day, with the tests that close the gaps then found in `bioheat`, in what a
flow carries and in `reactions` (gaps 5 and 9); every other count is of `cfdd3664`.

### Space

| | 1D | 2D | Axisymmetric | 3D |
| --- | ---: | ---: | ---: | ---: |
| `heat_transfer` | 199 MRA | 448 MRA | 79 MA | 196 MA |
| `electric_currents` | 61 Am | 77 Amr | 22 Amr | 31 RAm |
| `electrostatics` | 46 Am | 39 Amr | 15 Am | 16 Am |
| `solid_mechanics` | **0** | 191 MAr | 51 Am | 103 Am |
| `solid_mechanics_plane_stress` | 2 a | 115 MA | 15 Am | 43 Am |
| `species_transport` | 72 MRA | 79 MAr | 12 MA | 17 MA |
| `laminar_flow` | 1 a | 115 MRA | 10 MA | 21 MA |
| `bioheat` | 34 Am | 12 MA | 2 Mr | 4 Ma |
| `pde` | 100 MA | 38 Am | 12 ma | 4 ma |
| `electromagnetic_waves` | **0** | 1 - | **0** | 52 Am |
| `cavity_modes` | **0** | 2 - | **0** | 14 a |
| `joule_heating` | 32 Am | 42 Am | 10 Amr | 13 Am |
| `thermal_expansion` | **0** | 107 MA | 20 Am | 57 Am |
| `electromagnetic_heating` | **0** | **0** | **0** | 14 a |
| `reactions` | 9 Mr | 1 M | 2 M | 1 M |
| `flow + heat` | 1 a | 66 MAr | 5 M | 12 Ma |
| `flow + species` | **0** | 32 MAr | 2 M | 5 M |

### Study

| | Stationary | Transient, fixed step | Transient, adaptive step | Modes | Buckling | Adaptive mesh |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `heat_transfer` | 598 MRA | 296 MAr | 47 MAr | 20 m | 2 m | 56 Am |
| `electric_currents` | 123 Amr | 75 RAm | 16 ma | 1 - | **0** | 20 A |
| `electrostatics` | 82 Am | 23 Amr | 2 m | **0** | **0** | 7 A |
| `solid_mechanics` | 189 MA | 74 Amr | 10 Amr | 41 Am | 25 ma | 23 A |
| `solid_mechanics_plane_stress` | 80 MA | 52 Am | 8 Am | 27 Am | 15 Am | 2 ma |
| `species_transport` | 103 MRA | 67 MRA | 6 MA | 4 - | **0** | 6 A |
| `laminar_flow` | 111 MRA | 42 Amr | 7 ma | 3 A | **0** | **0** |
| `bioheat` | 28 MA | 32 Amr | 2 A | 1 A | **0** | 7 A |
| `pde` | 64 Am | 80 MA | 14 MA | 29 A | **0** | 6 A |
| `electromagnetic_waves` | 50 Am | 2 a | **0** | **0** | **0** | **0** |
| `cavity_modes` | 2 - | **0** | **0** | 12 a | **0** | **0** |
| `joule_heating` | 67 Am | 45 Amr | 13 ma | 1 - | **0** | 13 A |
| `thermal_expansion` | 92 MA | 61 Am | 10 Am | 1 m | 1 m | 14 Am |
| `electromagnetic_heating` | 13 a | 2 a | **0** | **0** | **0** | **0** |
| `reactions` | 3 M | 10 Mr | 1 M | **0** | **0** | **0** |
| `flow + heat` | 63 MAr | 25 Amr | 4 ma | 2 - | **0** | **0** |
| `flow + species` | 29 MA | 13 mra | 3 ma | 1 - | **0** | **0** |

### Solver

| | Iterative | Field split | Segregated | Monolithic |
| --- | ---: | ---: | ---: | ---: |
| `heat_transfer` | 14 A | 3 - | 108 MA | 137 MA |
| `electric_currents` | 3 a | 3 - | 24 ma | 30 ma |
| `electrostatics` | **0** | **0** | 3 a | 2 a |
| `solid_mechanics` | 11 a | **0** | 33 MA | 32 MA |
| `solid_mechanics_plane_stress` | 1 - | **0** | 23 MA | 39 MA |
| `species_transport` | 5 - | **0** | 27 MA | 38 MRA |
| `laminar_flow` | 11 m | 1 A | 25 MA | 39 MA |
| `bioheat` | **0** | **0** | 1 - | 1 - |
| `pde` | 1 - | **0** | 20 MA | 16 MA |
| `electromagnetic_waves` | **0** | **0** | 1 a | 1 a |
| `cavity_modes` | **0** | **0** | **0** | **0** |
| `joule_heating` | 3 a | 3 - | 24 ma | 30 ma |
| `thermal_expansion` | 2 - | **0** | 46 MA | 59 MA |
| `electromagnetic_heating` | **0** | **0** | 1 a | 1 a |
| `reactions` | **0** | **0** | 6 M | 10 Mr |
| `flow + heat` | 5 - | **0** | 24 MA | 38 MA |
| `flow + species` | 2 - | **0** | 13 MA | 16 MA |

Zeros that are no gap, because the program does not offer the combination or refuses it with a message: solids in 1D; waves and cavities outside 3D,
and with an iterative solver; an adaptive mesh with a flow, a wave or `reactions`; buckling of anything but a solid.

### Number of processes

Every folder of integration tests runs in the continuous integration with 1 and with 2 processes (`ci.yml`), so each row above holds for both.
Few tests compare the two results with each other; most hold each to the same answer. No test
runs with 3 or more. The performance study has runs with 4, by hand; they measure time and memory.

### Other counts

| What | Measured |
| --- | --- |
| Rows of the accuracy page that are not run again when the program changes ("By hand") | 22 of 68 |
| Rows of that page compared with an experiment | 2 of 68 |
| Folders of `examples/` whose model no engine test of the core or a module names | 16 of 56 (one of them runs in a test of the window) |
| Model files of a past version that a test runs with the present one | 0 |
| Tests with generated (random) model files | 0 |
| Tests of the engine with a full disk | 0 (the window has them for its own files) |
| Checks of time or memory against a past version, in the continuous integration | 0 |
| Scans of the code or the dependencies for known flaws, in the repository | 0 (Dependabot proposes updates; `zizmor` and Scorecard look at the workflows) |
| Sessions with a person who had never seen the window | 0 recorded |

The 16 examples: `busbar`, `capacitor_fringing`, `heated_pipe`, `vortex_street`, `thermal_stress_pipe`, `boundary_layer`, `manufactured`,
`cantilever`, `cantilever_modes`, `rubber_pad`, `copper_slab`, `hollow_sphere`, `layered_plate`, `oscillating_wall`, `pipe_insulation` and `wall_sweep`. All are
validated by a unit test, which does not solve them. Some of their physics is tested with other models.

## The gaps, the most serious first

1. **No proof that a 1.x model gives the same number in 2.0.** Version 2.0 changes defaults (the degree of a solid in a file) and refuses what 1.x
   took (an angle without a unit). Nothing keeps the results of 1.x to compare with.
2. **A result may be wrong without a word.** Newton's method may accept a solution because its step became small, with the residual still
   high; an electric current that nothing fixes passes in a transient step. Both were found by trying, not by a test, so there
   may be others: no test looks for them at random.
3. **The update from 1.x to 2.0 was never done with the real 2.0.** Since 1 January 2027 the CI takes the published 1.6.3, with its own button, to a build
   of the repository numbered 2.0.0, whose packages accept each other. Its engine is still a published one under another number.
4. **A third of the comparisons is by hand.** 22 of 68 rows would not notice a change of the program. The weekly job runs the *other*
   program again and compares it with stored results of Omphys.
5. **Tissue has the least proof and the most delicate use.** `bioheat` had one axisymmetric test, three in 3D and none with an adaptive time step:
   since 31 December 2026 all three have a proof of their own. None yet with the iterative solver. The one experiment is missed by 20 %.
6. **Nobody new has been watched using the window.** The tests drive it with no display. Real screens, scaling, a screen
   reader and a first-time user are untried.
7. **Speed and memory may get worse unseen.** The performance study is run by hand, on one machine.
8. **More than 2 processes: nothing.** A process between two others, and one with no cell of a small region, are common with many processes and rare or absent with two.
9. **Couplings with a flow outside 2D are thin.** Flow with species had one axisymmetric test and four in 3D, none of these with a proof of its own; `reactions` had nothing in 3D, nor its coupling with an adaptive time step. Since 31 December 2026 each has a manufactured solution, with the flow solved first and not coupled both ways.
   `electrostatics`, `bioheat` and `reactions` were never solved with the iterative solver, `pde` once.
10. **Clean machines.** The installers are tested on the runners of GitHub, which come with much installed. No Windows 11 fresh from the box is recorded; no Linux but Ubuntu.

## The battery

Each item has an identifier. **Runs** says how: *CI* on each change, *weekly* in the continuous integration, *script* by
hand on the release candidate, or **person**. An item passes only by its criterion; "looks right" is not one.
A failure is corrected, or written in [Accuracy and limits](../reference/accuracy.md) and accepted by the author. A failure that changes a result without a note
is never accepted.

### 1. Results

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| R1 | Each physics converges at its order in each space it offers | CI | Manufactured solution, degrees 1 and 2, order within 0.2 of the theory | Done for `bioheat`, `flow + species` and `reactions` in 3D and axisymmetric, and `heat_transfer` in 3D; list the other cells without M |
| R2 | Each scheme converges in time | CI | Order within 0.15 (1 or 2), fixed step; adaptive: the error follows the tolerance | Done for `bioheat`, its damage and `reactions`; list the others |
| R3 | Iterative, field-split, segregated and monolithic solve the same equations as direct | CI | Difference below 10 times the tolerance asked | Iterative: `electrostatics`, `bioheat`, `reactions`; more of `pde`, `thermal_expansion` |
| R4 | Balances close: heat, charge, mass, force | CI | What goes in, less what goes out and what is stored, below 1e-8 of the flow, or the documented error of the scheme | A common check over every example |
| R5 | Comparisons with an independent open program still hold | weekly | Within the difference on the accuracy page, plus its spread between the two finest meshes | Run the side of Omphys again, not its stored results |
| R6 | Comparisons with published benchmarks (cylinder, cube, cavity, microstructures) still hold | script on the candidate; coarse version weekly | As R5 | The scripts exist; one command for all and a table of verdicts |
| R7 | Private comparisons with an independent reference solution | script, by the author's machine | Relative differences no larger than in 1.6 | One command; only relative differences are published |
| R8 | Every example gives the number in its README | weekly | Each documented number within its stated tolerance | The 16 examples above |
| R9 | A model describes reality | **person** (chooses the data) and script | Inside the interval of the measurement, or the difference explained and written | One experiment for heat or solid; the answer of the authors of the needle data |

### 2. Robustness

A run may end in two ways: a right result, or a message that says what to change. This front looks for the third.

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| B1 | The size of the numbers does not matter | CI | The same model with loads times 1e-12 to 1e12 and lengths from nm to km gives the scaled result to 1e-6, or a note | A sweep over every physics and solver; today three tests, of small fields |
| B2 | Bad meshes are told | CI | Flat, folded, very uneven cells, and parts 1 µm apart: a note or a refusal, and the balance R4 | A table of bad meshes for all physics |
| B3 | Wrong units are told | CI | A list of common mistakes (GPa for MPa, °C without its sign, comma for point, `45` as an angle): each is refused, or has a note | The list; part is covered by `test_result_sanity.py` |
| B4 | Sudden data in time is not lost | CI | Pulses and steps shorter than the step: seen, or a note; energy given within 1 % with the adaptive step | The same case over every physics with time |
| B5 | An unusual model file never breaks the reader | CI (short), weekly (long) | Random changes of every example: only a list of problems with the line, never a Python traceback, never over 10 s | All of it |
| B6 | A random valid model gives a right result | weekly | Models composed at random with a known solution: right to the tolerance, in all solvers | All of it. This is what finds the unknown cases of gap 2 |
| B7 | Newton's method does not accept a bad solution in silence | CI | Residual relative to its start above the tolerance on exit: always a note | The rule and the steep cases (gap 2) |
| B8 | A cancelled or killed run is told apart from a finished one | CI | Stopped at 10 instants, 1 and 2 processes: no process left, the manifest does not say "ok", the next run works, the files written are readable | The runner has tests of stopping; the state of the results has not |
| B9 | A full disk, a folder without permission, a path with accents and 260 characters | CI | A message with the folder; no damaged file that looks complete; the model untouched | The engine side |
| B10 | Too large a model is refused before the PC stops | CI | The estimate of the mesh and the memory is told before meshing | `omphys run` warns above one million cells since #776 (after this measurement); it says nothing of the memory and refuses nothing |

### 3. Processes and reproducibility

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| P1 | The number of processes does not change the result | weekly | 1, 2, 3, 4 and 8 processes, one model of each physics and coupling: difference below 10 times the tolerance | 3, 4 and 8. The runners of GitHub have few cores: slow, but it works |
| P2 | Small parts over many processes | weekly | A region of 10 cells with 8 processes, for contacts, periodic sides, probes and bodies | All of it |
| P3 | The same run twice gives the same file | CI | Serial: identical numbers; 2 processes: below 1e-12 relative | One test, of heat |
| P4 | A flaky test is known | script | The whole suite 10 times on the candidate with no failure; each failure has a ticket | Never done as a whole |
| P5 | The manifest is enough to repeat | script | Take manifests of the battery, install what they say, get the numbers | All of it |

### 4. Speed and memory

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| S1 | No quiet loss of speed | weekly | On the same runner, candidate against 1.6.0, alternated: median time at most 1.15 times, five repetitions. The limit is a proposal: measure the noise of the runner first | A small series of `benchmarks/performance`, two versions side by side |
| S2 | No quiet loss of memory | weekly | Peak at most 1.10 times that of 1.6.0; the same remark | As S1 |
| S3 | Long runs do not grow | weekly | 10 000 steps: memory at the end within 2 % of that after 500 | All of it |
| S4 | The published study still holds | script, a whole night on a quiet machine | The figures of [Performance](performance.md) within their spread, or redone | Run for 2.0 |
| S5 | The first run of a new user | script | Time from the click to the result, new cache, written in the guide | Measured on no installed program |

### 5. The window

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| W1 | A beginner gets a right result alone | **person**: 5 or more who never saw Omphys | See the tasks below | Everybody |
| W2 | All with the keyboard | CI, and a **person** once | Task T1 from start to result with no mouse | Focus and names are tested; not a whole task |
| W3 | A screen reader says what is there | **person** | T1 with Narrator or NVDA: each control says its name, value and problem | Untried |
| W4 | Contrast and colours | CI | Text at least 4.5:1, signs never by colour alone, both themes | Exists; the scale of colours of the results on a real screen |
| W5 | Scaled and small screens | CI (100, 125, 150, 200 %) and a **person** | Nothing cut or out of reach at 1366 × 768 and at 200 %; two screens with different scales | One test at 150 % |
| W6 | Portuguese | CI and a **person** | No English text in a whole task, errors and notes included; decimal comma in and out | A search over all the pages; a reading by a speaker |
| W7 | The window falls and nothing is lost | CI | Killed at 20 random instants of an edit: the work back up to the last minute | Tests with chosen instants |
| W8 | Real display drivers | **person** | The 3D view opens and turns on Intel, NVIDIA and AMD, and by remote desktop | CI has no display |
| W9 | A random user does not break it | weekly | 10 000 random commands: no traceback, and the document still reads | All of it |

The tasks of W1. The person has only the program and its own help; somebody watches, does not help, and writes down the time, the errors and where the person stopped.
The times are proposals: a trial with one person sets them before the others.

| Task | Passes when | Time |
| --- | --- | --- |
| T1. Install, open an example, run it, say the highest temperature | The right value, with its unit | 15 min, without the download |
| T2. A plate with heat on one side and air on the other, from nothing | Within 1 % of the value of the script | 15 min |
| T3. A beam with a weight at the end, in steel of the library | Deflection within 2 % | 15 min |
| T4. A wire heated by its current | Within 2 % | 20 min |
| T5. Change the material and compare the two results | The right difference | 5 min |
| T6. A model with a mistake placed on purpose | The person finds it from the message | 5 min |

The front passes when 4 of 5 people finish each task without help, and no one leaves with a wrong result that seems right to them.

### 6. Installation, update and removal

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| I1 | Clean Windows 11 and Windows 10 | **person**, on a PC or a virtual machine with a snapshot | From the download to T1, with no terminal; one with WSL absent, one without administrator rights, one with virtualization off (a clear message) | Windows 10 was tried once by the author, with 1.6; Windows 11 clean is not recorded |
| I2 | Update from 1.x to 2.0 | CI and a **person** once | From 1.6.0 and from the last 1.x, by the button: models, preferences and shortcut kept, old engine removed, T1 works | The CI does it from 1.6.3 with the interface of the repository as 2.0.0 (since 1 January 2027); the new engine is a published one, and the **person** is missing |
| I3 | An update that fails | CI | Network cut, power cut, disk full, at each stage: the old version still opens | Part of the stages. A removal that stands still is given up after 1 min and tried at the next start |
| I4 | A candidate is not offered to those who did not ask | CI | An installed 1.x does not offer `2.0.0rc1` | The CI publishes one by mistake as the latest, to 1.6.3 and to the repository (since 1 January 2027); not tried with the real one |
| I5 | Removal | CI | Nothing left but the user's files; what is left is listed | Exists on Windows; the engine in WSL and Linux |
| I6 | Linux and macOS | CI | Batch installation and T1's model on Ubuntu, Debian, Fedora and macOS (arm64) | Only Ubuntu and macOS |
| I7 | `pip`, conda-forge and the image | CI | Installed from the index in a new environment, the smoke tests pass | From the index, and not from the built files |

### 7. Compatibility with 1.x

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| C1 | Every 1.x model opens | CI | The example files of the tags 1.0.0 to the last 1.x (25 files in 1.0.0, 57 in 1.6.0) and the models of the guides of each: no refusal, except those written in the notes of 2.0, each with the message and the way out | All. The files are in the tags |
| C2 | It gives the same number | script, then stored for CI | Each model run with the 1.6.0 image and with the candidate: every probe, integral and extreme within 10 times the solver's tolerance, or on a list of intended changes with the reason | All |
| C3 | Changed defaults do not change old files in silence | CI | A 1.x file with no `degree` for a solid, or a bare angle: the migration writes the old value, or a note says what changed | A decision first: raise `schema_version` to 2 with a migrator (ADR 0056), or only notes |
| C4 | Python code of 1.x runs | CI | The public interface has the names and arguments of 1.6; the scripts of the guides run | A list of the public names, compared in CI |
| C5 | Results of 1.x open in the window of 2.0 | CI | Folders written by 1.0, 1.3 and 1.6 open with their fields | Stored folders |

### 8. Documentation

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| D1 | Every command of the guides works | weekly | Each `bash` block of the tutorials and guides runs in a new folder and ends with 0, or is on a list with the reason | All |
| D2 | Every complete model of the guides runs | weekly | Solved, not only validated | Two pages are run; all are validated |
| D3 | Numbers and pictures are of this version | script, and a **person** for the pictures | Each number quoted from a run is within its tolerance | A number has no link to its run today |
| D4 | Links | weekly | No broken link, inside or outside | Inside, by Sphinx |
| D5 | A newcomer follows the first tutorial | **person** | As T1, from the web page only | Untried |

### 9. Security and licences

| Id | What it proves | Runs | Passes when | Missing today |
| --- | --- | --- | --- | --- |
| L1 | A model from a stranger does no harm | CI | Hostile files (expressions, paths outside the folder, YAML bombs, `petsc_options`, cells of a document): no code run, no file written outside the output, bounded memory | One list for every kind of file; paths outside the folder are tested in documents, meshes and updates |
| L2 | No known flaw in what is shipped | weekly | No open high or critical advisory in `uv.lock` or `conda-lock.yml`, or a written reason | A scan of both |
| L3 | The files are those that were built | script and a **person** (the key) | `sign_release.py verify`, the attestations and the hashes of the installers | Exists; also for a candidate |
| L4 | Licences | CI | The inventory of each installer and of the image has no licence outside ADR 0050 | Exists; read once by a **person** for 2.0 |
| L5 | A way to report a flaw | **person** | `SECURITY.md` and private reports turned on | There is no such file |

## Order

1. **Before the candidate:** what decides the shape of 2.0 (C3, I2) and what finds wrong results (B5, B6, B7, B1), with C1 and C2, which need the
   1.6.0 results stored. P1, S1 and R5 too: they need time to show their noise.
2. **On the candidate:** all of the rest once, the people included.
3. **After a correction:** the continuous integration, the weekly jobs, C2, and the items of the front that failed.
4. **2.0.0 is published** when every item has passed or is written among the limits and accepted, no known error changes a result in silence, and a last
   candidate has gone through without a change of code.

## What only a person can do

W1, W3, W8, I1 and D5; one pass of W2, W5, W6 and I2; the choice of data in R9; the licences read in L4; the key in L3 and the private reports in L5; and the
author's decisions: C3, the limits proposed in S1, S2 and W1, and each difference accepted as a limit.
