import tinycua


def test_package_version_is_beta():
    """Condition: package imported. Expected: beta version string."""
    assert tinycua.__version__ == "0.2.0b0"
