import pytest


@pytest.fixture(scope="session", autouse=True)
def app_qgis(qgis_disponible):
    """Inicia QGIS una sola vez por sesión: reiniciarlo tras exitQgis en el mismo proceso lo cuelga."""
    if not qgis_disponible:
        yield None
        return
    from mapasbio.qgis.correr import cerrar_qgis, iniciar_qgis

    app = iniciar_qgis()
    yield app
    cerrar_qgis(app)
