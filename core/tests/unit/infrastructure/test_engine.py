from omphys.infrastructure.engine import engine_missing


def test_engine_missing_names_the_package() -> None:
    error = engine_missing(ModuleNotFoundError("No module named 'dolfinx'", name="dolfinx"))
    assert "dolfinx is not installed" in str(error)
    assert "WSL2" in str(error)
