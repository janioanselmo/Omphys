# Integration tests

Tests that use real adapters (dolfinx, gmsh, FreeCAD). Mark them with
`@pytest.mark.integration` and run them inside the Docker image or the conda
environment: `pytest -m integration`.
