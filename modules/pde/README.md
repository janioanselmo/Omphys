# omphys-pde (planned, phase 3)

Physics module: user-defined PDE in coefficient form, written in the YAML model,
for problems that have no dedicated module yet:

    e_a ∂²u/∂t² + d_a ∂u/∂t + ∇·(−c∇u − αu + γ) + β·∇u + a u = f

Planned verification: MMS on each coefficient separately and combined.
