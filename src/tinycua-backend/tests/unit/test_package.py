import tinycua_backend


def test_backend_package_imports():
    """Condition: package imported. Expected: module docstring present."""
    assert tinycua_backend.__doc__
