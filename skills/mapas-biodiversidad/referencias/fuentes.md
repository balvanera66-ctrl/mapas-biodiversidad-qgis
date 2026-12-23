# Fuentes de datos: URL, licencia y cómo citar

Las licencias cambian. Antes de publicar, verifica la licencia vigente en el sitio de cada
fuente y anota la fecha de consulta en la bitácora. Donde aquí dice "verificar la licencia
vigente en el sitio", no estamos seguros de los términos actuales.

## Registros de ocurrencia

### GBIF — Global Biodiversity Information Facility
- URL: https://www.gbif.org/ · API: https://api.gbif.org/v1/
- Licencia: cada conjunto de datos tiene la suya (CC0 1.0, CC BY 4.0 o CC BY-NC 4.0). Hay que
  respetar la más restrictiva de los datos usados.
- Cómo citar: con el **DOI de la descarga**, p. ej. `GBIF.org (<fecha>) GBIF Occurrence Download
  https://doi.org/10.15468/dl.xxxxxx`. El DOI solo se obtiene con la descarga oficial desde
  gbif.org con la cuenta del usuario (el plugin nunca maneja sus credenciales).
- Límite: la API de búsqueda de ocurrencias no pagina más allá de 100 000 registros; si
  `descargar_gbif` marca `truncado`, usa la descarga oficial (TSV; se convierte con
  `leer_csv_campo(..., fuente="GBIF")`).
- **DOI con datos de la API ("derived dataset"):** GBIF asigna un DOI citable si el usuario registra
  en https://www.gbif.org/derived-dataset/register la lista de `datasetKey` con cuántos registros
  usó de cada uno. `descargar_gbif` guarda `datasetKey` y `license` de cada registro, y
  `mapasbio.descarga.conteo_derived_dataset(limpio)` da esa lista (`datasetKey,count,titulo`, como
  `informes/gbif_derived_dataset.csv`). Solo cuentan los registros de fuente GBIF (las copias de
  iNaturalist en GBIF van en "iNaturalist Research-grade Observations",
  `50c9509d-22c7-4a22-a47d-8c48425ef4a7`). Las observaciones bajadas de la API de iNaturalist no
  se incluyen: GBIF solo recibe las de licencia CC0, CC BY o CC BY-NC, con retraso, y la descarga
  no dice cuáles; se citan como iNaturalist (abajo). Cita:
  `GBIF.org (<fecha>) Filtered export of GBIF occurrence data https://doi.org/10.15468/dd.xxxxxx`.
- La licencia más restrictiva de los datos usados se lee en la columna `license` de los registros
  de GBIF que quedaron en `limpio.csv`.

### iNaturalist / NaturaLista
- URL: https://www.inaturalist.org/ · NaturaLista (México, CONABIO): https://www.naturalista.mx/
- Licencia: **por observación** y por foto (CC0, CC BY, CC BY-NC y otras; algunas con todos los
  derechos reservados). El plugin solo descarga observaciones de **grado de investigación**.
- En la API, `license_code` nulo (la columna `license` queda vacía) significa **todos los derechos
  reservados**, no falta de dato.
- Cómo citar: `iNaturalist (<año>). Observaciones de <taxón> descargadas el <fecha> de
  https://www.inaturalist.org`. Las observaciones de grado de investigación también están en GBIF
  como el conjunto "iNaturalist Research-grade Observations"; si usas ambas fuentes, habrá
  duplicados.

### GRSciColl — registro de colecciones científicas de GBIF
- URL: https://scientific-collections.gbif.org/ · API: https://api.gbif.org/v1/grscicoll/institution
- Uso: coordenadas de instituciones para el motivo `cerca_de_institucion`; se consulta al marcar y se
  guarda en `02_depuracion/instituciones_AAAA-MM-DD.csv` (no se redistribuye con el plugin).
- Licencia: verificar la licencia vigente en el sitio.

### SNIB-CONABIO (Sistema Nacional de Información sobre Biodiversidad)
- URL: http://www.snib.mx/ (portal de CONABIO: https://www.gob.mx/conabio)
- Licencia: verificar la licencia vigente en el sitio y en los metadatos de cada ejemplar o
  proyecto.
- Uso: descarga manual del CSV (https://www.snib.mx/ejemplares/descarga/, llega por correo); el
  usuario lo deja en `00_originales/` y se importa con `leer_csv_campo`.
- **Sin formulario, vía EncicloVida** (comprobado 2026-12-21): la ficha de la especie
  (`https://enciclovida.mx/especies/<id>`) usa dos servicios públicos:
  `https://enciclovida.mx/explora-por-region/ejemplares?catalogo_id=<id de catálogo>` (lista de
  ejemplares `[lon, lat, id]` agrupados por tipo; el 5 son observaciones de NaturaLista) y
  `https://enciclovida.mx/explora-por-region/ejemplar?ejemplar_id=<id>` (detalle: fecha, colección,
  institución, `urlorigen`). Muchos registros del SNIB son copias de NaturaLista o de GBIF: conserva
  `urlorigen` para marcar duplicados y observaciones no vigentes.
- Cómo citar: según la cita indicada en los metadatos del proyecto o la consulta descargada; si se
  usó EncicloVida: `CONABIO (<año>). Sistema Nacional de Información sobre Biodiversidad (SNIB),
  ejemplares consultados en EncicloVida (https://enciclovida.mx), <fecha de consulta>.`

### Datos abiertos UNAM
- URL: https://datosabiertos.unam.mx/
- Licencia: verificar la licencia vigente en el sitio (cada colección indica sus condiciones).
- Uso: descarga manual del CSV en `00_originales/` y luego `leer_csv_campo`. La descarga del portal
  también llega por correo. Para saber si hay registros antes de pedirla, el portal usa un servicio
  público de búsqueda: `POST https://datosabiertos.unam.mx/ccud_search431/biodiversity_v_pub_v/select`
  con `q` (p. ej. `+"Paraphidippus" +"aurantius"`), `wt=json`, `df=full`. Guarda la respuesta como
  evidencia si no hay registros.
- Cómo citar: con la cita que indica la ficha de la colección, más la fecha de consulta.

## Capas geográficas

### INEGI (Instituto Nacional de Estadística y Geografía)
- URL: https://www.inegi.org.mx/ (Marco Geoestadístico, relieve, uso de suelo y vegetación)
- Licencia: Términos de Libre Uso de la Información del INEGI
  (https://www.inegi.org.mx/inegi/terminos.html, leídos el 2026-12-23).
- Cómo citar: `INEGI (<año>). <Nombre del producto>. Instituto Nacional de Estadística y
  Geografía, Aguascalientes, México.`

### CONABIO — Uso de suelo y vegetación modificado por CONABIO (1999)
- Descarga directa: geoportal de CONABIO, capa `usv731mgw`
  (http://www.conabio.gob.mx/informacion/gis/maps/geo/usv731mgw.zip, ~150 MB). Escala 1:1 000 000.
  No es la serie VII del INEGI.
- Licencia (metadato `usv731mgw.xml`): sin restricciones.
- Cómo citar: `CONABIO (1999). 'Uso de suelo y vegetación modificado por CONABIO'. Escala
  1:1 000 000. Comisión Nacional para el Conocimiento y Uso de la Biodiversidad. México.`

### INEGI — División política estatal 1:250 000 (2015), vía geoportal de CONABIO
- Descarga directa: capa `dest_2015gw`
  (http://www.conabio.gob.mx/informacion/gis/maps/geo/dest_2015gw.zip).
- Licencia de la copia del geoportal (metadato): CC BY-NC 2.5 MX, citar la fuente y a CONABIO.
- Cómo citar: `INEGI (2016). 'División política estatal 1:250000. 2015', escala 1:250 000, edición
  2015. Instituto Nacional de Estadística y Geografía. Obtenido de Cartografía geoestadística
  urbana y rural amanzanada, geoportal de CONABIO.`

### Natural Earth
- URL: https://www.naturalearthdata.com/ (anota la versión del archivo `*.VERSION.txt` del zip;
  5.1.1 en diciembre de 2026)
- Licencia: dominio público.
- Cómo citar: no es obligatorio; se recomienda `Made with Natural Earth` o
  `Natural Earth (https://www.naturalearthdata.com/)`.

### Copernicus DEM GLO-90 (relieve)
- URL: https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model ; teselas
  COG sin cuenta en `https://copernicus-dem-90m.s3.amazonaws.com/` (1° × 1°, nombre
  `Copernicus_DSM_COG_30_N<lat>_00_W<lon>_00_DEM`; las de puro mar no existen).
- Licencia: uso libre (licencia de Copernicus DEM) con atribución obligatoria.
- Atribución obligatoria: `© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018
  provided under COPERNICUS by the European Union and ESA; all rights reserved`.

### CHELSA-bioclim 2.1 (clima, 1981–2010, ~1 km)
- URL: https://www.chelsa-climate.org/datasets/chelsa_bioclim
- Licencia: CC0 1.0 (según esa página, consultada el 2026-12-23).
- Cómo citar (la página pide datos y artículo): `Brun, P., Zimmermann, N. E., Hari, C., Pellissier, L. y
  Karger, D. N. (2022). CHELSA-BIOCLIM+ A novel set of global climate-related predictors at
  kilometre-resolution. EnviDat. https://doi.org/10.16904/envidat.332` y `Brun, P., Zimmermann, N. E.,
  Hari, C., Pellissier, L. y Karger, D. N. (2022). Global climate-related predictors at kilometer
  resolution for the past and future. *Earth System Science Data*, 14, 5573–5603.
  https://doi.org/10.5194/essd-14-5573-2022`.
- `mapasbio.clima.bajar_clima` baja solo el recorte del área a `00_originales/capas/chelsa/` y lo registra
  en `capas.json`; no se dibuja en el mapa salvo que se pida en `opciones["capas"]`.
- Se usan 15 de las 19 variables. Quedan fuera bio8, bio9, bio18 y bio19, que combinan temperatura y lluvia
  por trimestres y pueden dar saltos bruscos. Booth, T. H. (2022). *Austral Ecology*, 47(7), 1506–1514.
  https://doi.org/10.1111/aec.13234 recomienda no usarlas **si hay discontinuidades en el área de estudio**;
  revisó WorldClim, no CHELSA. Quitarlas siempre es una decisión de precaución del plugin.

### WorldClim (el plugin no lo descarga)
- URL: https://www.worldclim.org/
- Licencia: uso académico y no comercial; no se permite redistribuir ni uso comercial sin permiso
  (https://www.worldclim.org/about.html, 2026-12-23). Sí permite publicar mapas en artículos académicos.
- Cómo citar (versión 2.1): Fick, S. E. y Hijmans, R. J. (2017). WorldClim 2: new 1-km spatial
  resolution climate surfaces for global land areas. *International Journal of Climatology*,
  37(12), 4302–4315.

### CONANP — Áreas Naturales Protegidas de México
- URL: https://www.gob.mx/conanp (sistema de información geográfica de la CONANP)
- Descarga directa sin formulario: geoportal de CONABIO, capa `anpmx`
  (http://www.conabio.gob.mx/informacion/gis/maps/geo/anpmx.zip). **Lee la versión, la fecha y
  la licencia en el `anpmx.xml` que viene en el zip**, no en la página web (en la primera corrida
  la página decía 09/2024 y el archivo era de julio de 2025).
- Licencia de la capa del geoportal (según su metadato, consultado 2026-12-20): **CC BY-NC 2.5 MX**,
  sin fines lucrativos y citando la fuente y a la CONABIO. La cláusula NC puede chocar con
  revistas de acceso abierto CC BY: revisarlo con la revista.
- Cómo citar (forma del metadato): `CONABIO CONANP (07/2025). 'Áreas Naturales Protegidas
  Federales de México, julio 2025', Comisión Nacional para el Conocimiento y Uso de la
  Biodiversidad. Ciudad de México, México.` (ajusta la fecha a la versión descargada).
- Solo trae ANP federales de México, también las marinas: para especies terrestres conviene
  recortarlas a tierra.

### WDPA — World Database on Protected Areas (Protected Planet)
- URL: https://www.protectedplanet.net/
- Licencia: términos de uso propios de UNEP-WCMC; restringen el uso comercial y la
  redistribución de los datos. Verificar la licencia vigente en el sitio. La descarga requiere
  aceptar los términos: la hace el usuario.
- Cómo citar: `UNEP-WCMC e IUCN (<año>). Protected Planet: The World Database on Protected Areas
  (WDPA) [en línea], <mes/año>. Cambridge, Reino Unido: UNEP-WCMC e IUCN.
  www.protectedplanet.net`.

## Casos de enfermedades y población (zoonosis)

Licencias leídas el 2026-12-23. Los formatos de los archivos están en el plan del paso 5.

### DGE — Anuario de Morbilidad (casos por estado y año)
- Descarga: https://datosabiertos.salud.gob.mx/gobmx/salud/datos_abiertos/Anuarios/Anuario_<año>.zip (2015 a 2025) ;
  diccionario: https://datosabiertos.salud.gob.mx/gobmx/salud/datos_abiertos/Anuarios/DiccionarioDatos.zip
- Licencia: Términos de Libre Uso de Datos Abiertos de la DGE
  (https://www.gob.mx/salud/documentos/terminos-de-libre-uso-de-datos-abiertos-de-la-direccion-general-de-epidemiologia).
  Permite copiar, difundir, adaptar y uso comercial, sin modificar los datos originales, con crédito visible (también en
  mapas y publicaciones) y sin aparentar aval oficial.
- Cómo citar: `Fuente: SSA/DGE/SINAVE <año de actualización>`; en la bibliografía: `Secretaría de Salud, Dirección
  General de Epidemiología (<año>). Anuario de Morbilidad <año> [datos abiertos], consultado el <fecha>.`

### DGE — Base abierta de dengue (casos individuales anónimos)
- Descarga: https://datosabiertos.salud.gob.mx/gobmx/salud/datos_abiertos/etv/datos_abiertos_dengue.zip (año en curso) ;
  diccionario: https://datosabiertos.salud.gob.mx/gobmx/salud/datos_abiertos/etv/diccionario_datos_dengue.zip
- Años anteriores: https://www.gob.mx/salud/documentos/datos-abiertos-bases-historicas-de-enfermedades-transmitidas-por-vector
  (URL del cierre de cada año: por verificar).
- Licencia y cita: las de la DGE de arriba. La base original no sale de `00_originales/casos/`.

### CONAPO — población municipal 1990–2040
- Página: https://www.gob.mx/conapo/documentos/reconstruccion-y-proyecciones-de-la-poblacion-de-los-municipios-de-mexico-1990-2040
- Descarga: https://conapo.segob.gob.mx/work/models/CONAPO/pry23/DBMun/00_Republica_mexicana.zip (53 MB; por estado,
  `01` a `32` en lugar de `00_Republica_mexicana`).
- Licencia: la página de gob.mx y los Excel no declaran una (por verificar). La misma serie en datos.gob.mx, en CSV
  (https://www.datos.gob.mx/dataset/proyecciones-de-poblacion), se publica con CC BY 4.0.
- Cómo citar: `SGCONAPO (2024). Reconstrucción y proyecciones de la población de los municipios de México, 1990-2040.`

### INEGI — Marco Geoestadístico (límites de estados y municipios)
- Edición: la del último año del periodo de los casos; si no hay de ese año, la más cercana anterior. Abajo solo está
  comprobada la de 2024.
- Otras ediciones (por verificar): cada una tiene su propia ficha y sus propias URL. Se buscan como «Marco Geoestadístico
  <año>» en la biblioteca de publicaciones de https://www.inegi.org.mx/ y se toma el enlace de descarga de esa ficha; no se
  arma la URL cambiando la de 2024. Citar la edición usada.
- Ficha: https://www.inegi.org.mx/app/biblioteca/ficha.html?upc=794551132173
- Descarga nacional (3.1 GB):
  https://www.inegi.org.mx/contenidos/productos/prod_serv/contenidos/espanol/bvinegi/productos/geografia/marcogeo/794551132173_s.zip ;
  por estado: `.../794551132173/NN_<estado>.zip` (Colima, `06_colima.zip`, 32 MB).
- Licencia: Términos de Libre Uso de la Información del INEGI (https://www.inegi.org.mx/inegi/terminos.html). Permite
  copiar, adaptar y uso comercial, con crédito, avisando de las transformaciones y sin aparentar aval del INEGI.
- Cómo citar: `Fuente: INEGI, Marco Geoestadístico 2024.` No es fuente oficial de la división político-administrativa.

## Imágenes de satélite

### Microsoft Planetary Computer
- URL: https://planetarycomputer.microsoft.com/ · STAC: https://planetarycomputer.microsoft.com/api/stac/v1
- Colecciones usadas: `sentinel-2-l2a` (Sentinel-2 Nivel 2A) y `landsat-c2-l2` (Landsat
  Colección 2 Nivel 2).
- Licencia:
  - Sentinel-2: datos Copernicus de acceso libre y abierto. Cita:
    `Contiene datos modificados de Copernicus Sentinel <año>`, procesados vía Microsoft Planetary
    Computer.
  - Landsat: dominio público (USGS). Cita: `Landsat Collection 2 Level-2, cortesía del U.S.
    Geological Survey`, vía Microsoft Planetary Computer.
- Anota en el informe el id de cada escena y su fecha.

## Siluetas e imágenes de organismos

### PhyloPic
- URL: https://www.phylopic.org/
- Licencia: **por silueta** (CC0, dominio público, CC BY, CC BY-SA, CC BY-NC y otras). La de cada
  imagen está en su página.
- Cómo citar: si la licencia es CC BY o similar, el crédito es obligatorio:
  `<Taxón>: <autor>, PhyloPic, <licencia>`. El plugin lo imprime en el texto de fuentes del mapa
  (`Siluetas: …`) y lo guarda en `05_mapas/creditos.csv`.

## Autoridades taxonómicas

### Catalogue of Life eXtended Release (la que consulta el plugin)
- URL: https://www.catalogueoflife.org/ · en GBIF:
  https://www.gbif.org/dataset/7ddf754f-d193-4cc9-b351-99906754a03b ·
  API: https://api.gbif.org/v2/species/match con `checklistKey=7ddf754f-d193-4cc9-b351-99906754a03b`
- Es el catálogo vigente de GBIF desde 2026. Los registros de GBIF también se buscan con él.
- Licencia: CC BY 4.0 (verificar la licencia vigente en el sitio).
- Cómo citar: con la cita de la versión consultada que da la ficha en GBIF, p. ej. `Bánki, O.,
  Roskov, Y., Döring, M., et al. (2026). Catalogue of Life (2026-08-26 XR). Catalogue of Life
  Foundation, Ámsterdam, Países Bajos. https://doi.org/10.48580/dgyy9`. La versión y el DOI cambian.

### GBIF Backbone Taxonomy (proyectos anteriores)
- No se actualiza desde 2023. Cítala solo si `nombres.csv` la trae en la columna `fuente`.
- URL: https://www.gbif.org/dataset/d7dddbf4-2cf0-4f39-9b2a-bb099caae36c
- Licencia: CC BY 4.0 (verificar la licencia vigente en el sitio).
- Cómo citar: `GBIF Secretariat (<año>). GBIF Backbone Taxonomy. Checklist dataset
  https://doi.org/10.15468/39omei consultado vía GBIF.org el <fecha>.`

### World Spider Catalog (arañas)
- URL: https://wsc.nmbe.ch/
- Licencia: verificar la licencia vigente en el sitio.
- Cómo citar: `World Spider Catalog (<año>). World Spider Catalog. Versión <n>. Natural History
  Museum Bern, en línea en http://wsc.nmbe.ch, consultado el <fecha>.`

### The Reptile Database (reptiles)
- URL: https://reptile-database.reptarium.cz/
- Licencia: verificar la licencia vigente en el sitio.
- Cómo citar: `Uetz, P., Freed, P., Aguilar, R. y Hošek, J. (eds.) (<año>). The Reptile
  Database, http://www.reptile-database.org, consultado el <fecha>.` (revisa en el sitio la lista
  de editores vigente).

### Amphibian Species of the World (anfibios)
- URL: https://amphibiansoftheworld.amnh.org/
- Licencia: verificar la licencia vigente en el sitio.
- Cómo citar: `Frost, D. R. (<año>). Amphibian Species of the World: an Online Reference.
  Versión <n>. American Museum of Natural History, Nueva York. https://amphibiansoftheworld.amnh.org/,
  consultado el <fecha>.`

### World Flora Online y POWO (plantas)
- World Flora Online: https://www.worldfloraonline.org/
- POWO (Plants of the World Online, Royal Botanic Gardens, Kew): https://powo.science.kew.org/
- Licencia: verificar la licencia vigente en cada sitio.
- Cómo citar: `WFO (<año>). World Flora Online. http://www.worldfloraonline.org, consultado el
  <fecha>.` · `POWO (<año>). Plants of the World Online. Royal Botanic Gardens, Kew.
  https://powo.science.kew.org/, consultado el <fecha>.`

## Áreas de distribución (AOO y EOO)

### Red List Guidelines de la UICN
- Versión leída: **16 (marzo de 2024)**, consultada el 2026-12-22.
  PDF: https://nc.iucnredlist.org/redlist/content/attachment_files/RedListGuidelines.pdf
- Cómo citar: `IUCN Standards and Petitions Committee. 2024. Guidelines for Using the IUCN Red List
  Categories and Criteria. Version 16. https://nc.iucnredlist.org/redlist/content/attachment_files/RedListGuidelines.pdf`.
  Antes de citarla, confirma en https://www.iucnredlist.org/resources/redlistguidelines que la versión 16
  siga siendo la vigente.
- Reglas que usa `mapasbio.areas`:
  - Sección 4.10: la AOO se escala con celdas de 2 × 2 km (4 km²).
  - Sección 4.10.2: si distintos orígenes de la cuadrícula dan distintas AOO, se usa la menor.
  - Sección 4.9: la EOO suele medirse con el polígono convexo mínimo; para el criterio B1
    desaconsejan excluir discontinuidades.
  - Sección 4.9, EOO menor que AOO: «EOO should be changed to make it equal to AOO».
- El plugin no asigna categorías. Las guías cuentan solo sitios de presencia actual, sin errantes;
  el plugin no puede saberlo y usa todos los registros del limpio.

## NOM-059-SEMARNAT (especies en riesgo en México)

Van dentro del plugin (`mapasbio/datos/nom059_*.csv`), generadas con `herramientas/generar_nom059.py` desde el
Diario Oficial de la Federación (texto oficial, sin derechos de autor: LFDA, art. 14, fr. VIII). Consultado el
2026-12-22. La norma solo aplica en México.

- **2010 (vigente hasta el 2027-06-18):** `SEMARNAT. 2019. Modificación del Anexo Normativo III, Lista de
  especies en riesgo de la Norma Oficial Mexicana NOM-059-SEMARNAT-2010. Diario Oficial de la Federación,
  14 de noviembre de 2019.` https://sidof.segob.gob.mx/notas/getDoc/5578808, con la fe de erratas del 4 de
  marzo de 2020 (https://sidof.segob.gob.mx/notas/getDoc/5588344). 2,678 filas.
- **2026 (vigente desde el 2027-06-19):** `SEMARNAT. 2026. Norma Oficial Mexicana NOM-059-SEMARNAT-2026,
  Protección ambiental. Especies nativas de México de flora y fauna silvestres. Categorías de riesgo. Diario
  Oficial de la Federación, 21 de diciembre de 2026.`
  https://dof.gob.mx/nota_detalle.php?codigo=5808289&fecha=21/12/2026. 2,759 filas.
- EncicloVida no se usa para el estatus. El XLSX de dataMares (https://doi.org/10.6075/J0CN72FQ) tampoco: su
  descarga está detrás de una verificación contra programas automáticos y no hizo falta, porque la lista sale
  del texto oficial.

## Software

- QGIS: `QGIS.org (<año>). QGIS Geographic Information System. QGIS Association.
  https://www.qgis.org` (con la versión usada).
- Leaflet 1.9.4 (https://leafletjs.com): dibuja los mapas web. Va incluido en el paquete (`mapasbio/plantillas/`) y
  dentro de cada página. Licencia BSD-2-Clause (© 2010-2023 Volodymyr Agafonkin, © 2010-2011 CloudMade): su texto debe
  acompañar a cada copia, y la página ya lo lleva.
- Uso de IA: el párrafo de métodos del revisor lo declara (Claude, Anthropic, mediante el plugin
  mapas-biodiversidad-qgis).
