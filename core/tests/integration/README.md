# Integration tests

Tests that use real adapters (dolfinx, gmsh, FreeCAD). Mark them with
`@pytest.mark.integration` and run them inside the Docker image or the conda
environment: `pytest -m integration`.

`test_fem_stack.py` checks the stack itself (a dolfinx solve against an analytic
solution and a Gmsh mesh converted to dolfinx); it is skipped where dolfinx is
not installed. The CI job `integration` runs these tests in the
`environment.yml` environment, in serial and with `mpirun -n 2`.
