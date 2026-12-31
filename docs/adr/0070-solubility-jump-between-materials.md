# ADR 0070: Solubility jump between two materials

- **Status:** Accepted (author, 2026-12-26; see the end)
- **Date:** 2026-12-26

## Context

Hydrogen in a coated wall, or a solute between a membrane and water, dissolves differently in the
two materials. On their interface the flux is continuous and the chemical potential is equal, so the
concentration jumps:

$$
\frac{c_a}{S_a} = \frac{c_b}{S_b}, \qquad \mathbf{N}_a \cdot \mathbf{n} = \mathbf{N}_b \cdot \mathbf{n},
$$

with $S$ the solubility of Sieverts' or of Henry's law in each material, usually Arrhenius in the
temperature. `omphys-species` had one continuous concentration. ADR 0020 already breaks a field along
an interface for a contact resistance, with a term that is bilinear in the two sides.

## Decision

A new condition of `species_transport`, `partition`, of kind `CONTACT`, on an interface between a
first region $a$ and a second $b$:

```yaml
- type: partition
  boundaries: joint
  partition_coefficient: {expression: "0.05*exp(2500[K]/temperature)"}   # K = c_a / c_b = S_a / S_b
  # transfer_coefficient: 1e-6 m/s                                       # optional, N = k (c_a - K c_b)
```

It uses the machinery of ADR 0020 (J2) as it is, with the form
$\int_\Gamma k \, (c_a - K c_b)(v_a - v_b) \, dS$: the same flux enters both rows, so matter is conserved
whatever $k$. Without a `transfer_coefficient` the sides are at equilibrium by

$$
k = \beta \, \frac{g_a g_b}{g_a + g_b}, \qquad g_a = \frac{D_a}{h_a}, \quad g_b = \frac{D_b}{K h_b},
\qquad \beta = 10^6 ,
$$

which follows the mesh, $K$ and the diffusivities, so the user has nothing to tune. Both
coefficients may read the field of another physics that is continuous on the interface.

Everything is in `modules/species`; the core changed only in rule 6 of ADR 0020 (an interface value
may read a field that is continuous there).

## Measurements

One manufactured solution on two unit squares, $D_a = 1$ and $D_b = 0.01$ m²/s, solved by a dense direct
solver outside Omphys (2026-12-26). Relative L2 error on the $16 \times 16$ mesh (rate), and the
condition number on the $4 \times 4$ one:

| Form | $K = 100$, P1 | $K = 100$, P2 | $K = 0.01$, P2 | Condition number, P2, $K = 100$ / $0.01$ |
| --- | --- | --- | --- | --- |
| change of variable, $c = K \theta$ | 4.380e-3 (1.99) | 6.138e-5 (3.00) | 2.506e-5 (3.00) | 7.6e5 / 3.0e2 |
| Nitsche | 4.352e-3 (1.98) | 6.117e-5 (3.00) | 2.498e-5 (2.99) | 7.6e3 / 2.7e4 |
| contact, $\beta = 10^2$ | 4.293e-3 (2.00) | 6.177e-4 (1.09) | 1.640e-4 (1.21) | 7.7e3 / 7.2e4 |
| contact, $\beta = 10^4$ | 4.378e-3 (1.99) | 6.166e-5 (2.99) | 2.511e-5 (3.00) | 4.3e4 / 6.9e6 |
| **contact, $\beta = 10^6$** | 4.380e-3 (1.99) | 6.138e-5 (3.00) | 2.506e-5 (3.00) | 4.3e6 / 6.9e8 |
| contact, $\beta = 10^9$ | 4.380e-3 (1.99) | 6.138e-5 (3.00) | 2.506e-5 (3.00) | 4.3e9 / 6.9e11 |

On these meshes $\beta = 10^6$ hides the error of the form in every case and leaves the direct solver at
least six digits. $10^4$ already shows in P2 and would show more on finer meshes; $10^9$
gains nothing.

## Alternatives considered

- **Change of variable** to $\theta = c / S$, continuous. Exact partition, no extra unknowns, a symmetric
  matrix. But every condition, source, initial value, output, probe,
  storage term and reader of `concentration` must be converted by $S$, a $K(T)$ adds the term
  $D \theta \nabla S$ and one in $\partial_t S$, and the solubility becomes compulsory in every region. The
  numbers above show no gain in accuracy, and a finite `transfer_coefficient` does not fit it.
- **Nitsche's method.** Consistent, the best conditioned of the broken forms, equal errors. It needs the
  flux of the unknown (with $D(c)$, tensors and the advective part) and a trace constant per degree inside
  the contact term, which today sees no gradient. Worth it if the iterative solver becomes necessary.
- **Lagrange multipliers, or tying the degrees of freedom.** Exact, but a saddle point, or a constraint
  between two sub-meshes that the core does not have.
- **Asking the user for a large `transfer_coefficient`.** Nothing to derive, but the right value depends on
  the mesh, and a wrong one is silent: with $\beta = 100$, P2 falls to first order.

## Consequences

- Permeation through coatings and membranes, with the solubilities at the computed temperature.
- One more field per side, and a nonsymmetric matrix for $K \ne 1$: the direct solver (the default)
  is the one to use; `iterative` runs conjugate gradients. *(2026-12-30: `iterative` takes GMRES
  for such a matrix, ADR 0084.)*
- As for every broken field, the temperature it reads must be solved in the same step, and
  `immobile_exchange` is refused in the same physics (state variables on a broken field are missing in
  the core).
- Sieverts' law beside Henry's, $c_a^2 / S_a^2 = c_b / S_b$, is not covered: the contact term of the core is
  bilinear. It needs a contact residual solved by Newton's method.

## Open questions

1. **A coefficient of the interface, or a `solubility` of each material?** The ratio works for any pair
   and needs no new property; the property is what tables give, and would serve Sieverts' boundary value
   too. *Recommendation:* keep the coefficient now, and accept a material `solubility` as its default later.
2. **Name.** *Recommendation:* `partition` and `partition_coefficient`, the terms used for membranes and
   extraction; the documentation names the solubility ratio.
3. **Should $\beta$ be a setting?** *Recommendation:* no; the measurements show a plateau of at least
   three orders of magnitude around it.
4. **Sieverts beside Henry.** *Recommendation:* a ticket of its own, when a case asks for it: a contact
   residual in the core would also serve nonlinear thermal contact.
5. **Traps beside a partition** (`immobile_exchange`). *Recommendation:* next, since coated metals with
   traps are the usual permeation case; it is work in the core (state variables on a broken field).

## References

- FESTIM, Apache-2.0, https://github.com/festim-dev/FESTIM (interface conditions between materials).
- J. Nitsche, "Über ein Variationsprinzip zur Lösung von Dirichlet-Problemen bei Verwendung von
  Teilräumen, die keinen Randbedingungen unterworfen sind", *Abhandlungen aus dem Mathematischen Seminar
  der Universität Hamburg* 36 (1971) 9-15.

## Answer of the author (2026-12-26)

Jânio, 2026-12-26: "aceito a ADR 0070 e pode mesclar o #483". As recommended in the five questions.
Traps beside a partition (question 5) get a ticket of their own, after the milestone of the
46 requirements.
