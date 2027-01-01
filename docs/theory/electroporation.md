# Electroporation of tissue

A strong electric field opens pores in the membranes of cells. This page is about what is seen from
the tissue: a conductivity that rises with the field and stays high after it, and the volumes where
the field passed a threshold. It adds no weak form: the potential is that of
[Electric currents](electric-currents.md), with a law of the conductivity published by `omphys-bio`.
Decision record: [ADR 0068](../adr/0068-electroporation-of-tissue.md); how to use it:
[Model the electroporation of a tissue](../how-to/model-electroporation.md). Code:

- the laws: `modules/bio/src/omphys_bio/domain/electroporation.py`;
- the highest value at each point: the state variables of the core with `maximum`
  ([reference](../reference/model-couplings.md#state-variables-odes-per-point)).

## Equations

The potential $V$ is quasi-static, and the conductivity depends on the highest field each point has
had, $E_p$:

$$
\nabla \cdot \bigl( \sigma(E_p) \, \nabla V \bigr) = 0,
\qquad
E_p(\mathbf{x}, t) = \max_{\tau \le t} \lvert \nabla V(\mathbf{x}, \tau) \rvert ,
$$

$$
\sigma(E) = \bigl[ \sigma_0 + (\sigma_m - \sigma_0) \, s(E) \bigr] \,
\bigl[ 1 + \alpha \, (T - T_0) \bigr] .
$$

| Symbol | Meaning | SI unit | Name in the law |
| --- | --- | --- | --- |
| $\sigma_0$, $\sigma_m$ | conductivity of the intact tissue, and with all of it electroporated | S/m | `initial`, `permeabilized` |
| $s$ | how far the rise has gone, from 0 to 1 | 1 | |
| $E_c$, $w$ | field at half of the rise and width of the transition | V/m | `center`, `width` |
| $E_1$, $E_2$ | fields where a linear rise starts and ends | V/m | `reversible`, `irreversible` |
| $\alpha$, $T_0$ | relative change per kelvin, and the temperature where $\sigma_0$ and $\sigma_m$ hold; optional | 1/K, K | `temperature_coefficient`, `reference_temperature` |
| $E_p$ | highest field so far | V/m | `field`; by default the field of the instant |

The two laws are

$$
s = \frac{1}{1 + e^{-(E - E_c)/w}}
\quad \text{(sigmoid)},
\qquad
s = \min\left(1, \max\left(0, \frac{E - E_1}{E_2 - E_1}\right)\right)
\quad \text{(linear)}.
$$

**The sigmoid of the literature** has one more constant,
$s = 1/(1 + \gamma_1 e^{-(E - a)/b})$ (Mondal and Dalal 2022, equation 3). Since
$\gamma_1 = e^{\ln \gamma_1}$, it is the curve above with $E_c = a + b \ln \gamma_1$ and $w = b$: the
constant only moves the centre. It is used with $a = (E_\text{rev} + E_\text{irrev})/2$ and
$b = (E_\text{irrev} - E_\text{rev})/\gamma_2$. Mondal and Dalal take $\gamma_1 = 8$ and
$\gamma_2 = 10$; other articles have the two exchanged. They cite Sel et al. (2005), which we have
not read, so the question is open here. With thresholds of 460 and 700 V/cm the two readings give:

| $\gamma_1$ | $\gamma_2$ | $E_c$ (V/cm) | $w$ (V/cm) |
| --- | --- | --- | --- |
| 8 | 10 | 629.9 | 24 |
| 10 | 8 | 649.1 | 30 |

### One solution at each voltage

The current density $\sigma(E) E$ grows with $E$ in both laws when $\sigma_m \ge \sigma_0$ and the
temperature is given. The problem is then that of the minimum of a strictly convex energy,

$$
\min_V \int_\Omega W(\lvert \nabla V \rvert) \, dx ,
\qquad W'(E) = \sigma(E) \, E ,
$$

which has one solution. With the memory the same holds at each instant, since $\sigma(\max(E_p, E)) E$
also grows with $E$. The result depends on the order of the voltages, as it should, and not on how
Newton's method got there.

### Down from the highest voltage

Where the field falls everywhere, $E_p$ does not change and the problem is linear: the current is
proportional to the voltage, with the conductivity of the peak. So a lower pulse after a higher one shows how
much the tissue has changed.

## In the discrete problem

- $E_p$ is kept in discontinuous elements and raised after each accepted step. During the step the
  equations read $\max(E_p^n, \lvert \nabla V \rvert)$ of the potential being solved, so the
  conductivity has no lag. $E_p$ is interpolated inside each cell, so a field that falls everywhere finds
  the conductivity of the peak with a small error, which falls with the mesh.
- Newton's method has the exact derivative of $\sigma \nabla V$, with a line search. $\max$ and the
  linear law have corners, where the derivative of one side is taken.
- The heat of `joule_heating` is $\sigma(E_p) \lvert \nabla V \rvert^2$ with the same expression.
- The integrand is not a polynomial, and the degree of the quadrature estimated for it is very high in
  3D. `quadrature_degree` fixes it.

## Results

**Volumes.** $\int_\Omega [E_p > E_t] \, dx$ for a threshold $E_t$, by `output.region_integrals`. This is
the usual measure of the tissue treated; the threshold belongs to a tissue and to a train of pulses.

**Survival.** The model of Peleg and Fermi, taken to tissue by Golberg and Rubinsky (2010), is
$S = 1/(1 + e^{(E - E_c(n))/A(n)})$: the fraction of cells alive after $n$ pulses, with $E_c(n)$ the field
that kills half of them and $A(n)$ the width of the curve. (This $E_c$ is not the centre of the
conductivity.) It is an expression of $E_p$ in the model file. Omphys ships no values: the authors
say of theirs, from cells in vitro, that they are for illustration only.

## Validity

- **A law of the end of the pulse.** The conductivity follows the field at once. The time to charge the
  membranes and open the pores is not described, nor the difference between the pulses of a train: the
  constants are those of the pulses they were fitted to.
- **No recovery.** The pores close in the tissue after some time; here they stay open for the whole run.
- **Peaks between two computed instants are missed.**
- **Homogeneous and isotropic tissue**, unless each region has its own material. The effect of the
  electrodes (gel, contact, electrolysis) is not in the law; when the constants were fitted to
  measured currents, part of it is in them.
- **The survival curve** reads one field and one number of pulses. It is not a sum over different trains.

## Verification

In `modules/bio/tests/integration/test_electroporation_laws.py`, on one and two processes:

| Test | Result |
| --- | --- |
| Manufactured solution on a square, sigmoid | orders 2.06 (degree 1) and 3.11 (degree 2) in $L^2$ |
| Coaxial electrodes, both laws, against $\sigma(E) E = I/(2 \pi h r)$ solved at each radius | current within 1e-5 |
| Slab with the voltage up and down, conductivity of the highest field | current within 1e-10 |
| Square whose field turns by 90 degrees and falls from 800 to 500 V/cm | current density $\sigma(E_p) E$ within 1e-6 |
| Coaxial electrodes from 200 V down to 120 V, with `joule_heating` | Joule heat = $U I$ within 1e-6 |

## Comparison with measured currents

`examples/bio/electroporation_needles` is a banana disc between two needles, with the sigmoid that
Andrade et al. (2023) fitted to currents between plates, against the currents they measured with needles.
At 200 V the computed current is inside the 95 % confidence interval, 7 % below the mean. At 350 and 500 V
it is outside, 21 % and 20 % below. The current is converged with the mesh to 0.3 %, and the cause of the
difference is open. The README of the example
has the numbers and the assumptions.

## Comparison with a published calculation

`examples/bio/electroporation_tumor` is a tumor under the skin between two plates, with the
conductivities and thresholds of Corovic et al. (2013), who solved it with another program. The
part of the tumor above 400 and 800 V/cm, from 200 to 600 V, is within 9 points of their curves.
The current is 20 to 30 % higher: it follows the size of the contact, which they do not give. With
conductivities that do not rise, no part of the tumor passes 400 V/cm, as they found. Both are
calculations: this says nothing of a real tissue.

## References

- S. Corovic, I. Lackovic, P. Sustaric, T. Sustar, T. Rodic, D. Miklavcic, "Modeling of electric field distribution in
  tissues during electroporation", *BioMedical Engineering OnLine* 12:16, 2013. <https://doi.org/10.1186/1475-925X-12-16>
- D. L. L. S. Andrade, G. B. Pintarelli, J. V. Rosa, I. B. Paro, P. J. T. Pagano, J. C. N. Silva,
  D. O. H. Suzuki, "Musa acuminata as electroporation model", *Bioelectrochemistry* 154, 108549,
  2023. <https://doi.org/10.1016/j.bioelechem.2023.108549>
- A. Golberg, B. Rubinsky, "A statistical model for multidimensional irreversible electroporation
  cell death in tissue", 2010. <https://pmc.ncbi.nlm.nih.gov/articles/PMC2839970/> (the text; its
  equations are images).
- N. Mondal, D. C. Dalal, "A model for reversible electroporation to deliver drugs into diseased
  tissues", 2022. <https://arxiv.org/abs/2208.01434>

Cited by them and not read here:

- D. Sel, D. Cukjati, D. Batiuskaite, T. Slivnik, L. M. Mir, D. Miklavčič, "Sequential finite element
  model of tissue electropermeabilization", *IEEE Trans. Biomed. Eng.* 52(5), 816–827, 2005.
  <https://doi.org/10.1109/tbme.2005.845212>
