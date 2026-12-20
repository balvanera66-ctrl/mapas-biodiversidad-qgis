import pytest


def _hay_qgis() -> bool:
    try:
        import qgis.core  # noqa: F401
    except ImportError:
        return False
    return True


QGIS_DISPONIBLE = _hay_qgis()


@pytest.fixture(scope="session")
def qgis_disponible() -> bool:
    return QGIS_DISPONIBLE


def pytest_collection_modifyitems(items):
    if QGIS_DISPONIBLE:
        return
    omitir = pytest.mark.skip(reason="QGIS (qgis.core) no está disponible")
    for item in items:
        if "qgis" in item.keywords:
            item.add_marker(omitir)
