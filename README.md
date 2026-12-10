# Conversor PDF a EPUB

Programa de escritorio para Windows que convierte libros en **PDF** a **EPUB** para leerlos con comodidad en un Kindle (o cualquier lector). Funciona sin conexión: los archivos no salen de tu ordenador.

## Descargar y usar

1. En **[Releases](https://github.com/MiguelPoza73/Conversor_PDF-EPUB/releases)**, descarga **`ConversorPDFaEPUB.exe`** (no necesitas Python ni instalar nada).
2. Ábrelo con doble clic y pulsa **Elegir PDF…**.
3. Revisa el **título** y el **autor** que propone (es lo que verás en la biblioteca del Kindle).
4. Pulsa **Convertir a EPUB** y elige dónde guardarlo.
5. Envía el `.epub` al Kindle con [Send to Kindle](https://www.amazon.com/sendtokindle) (web, app o correo).

## Qué hace la conversión

- **Índice por capítulos**: usa los marcadores del PDF si los tiene; si no, detecta los títulos (`CAPÍTULO IV`, `III. La posada`, `1. El señor Holmes`, títulos en negrita o letra grande…).
- **Párrafos continuos**: une las líneas en párrafos aunque crucen de página, sin cortes por cada página del PDF.
- **Sin guiones de corte**: `Morti-` + `mer` → `Mortimer`, comprobando el vocabulario del propio libro para respetar compuestos como `pipa-hacha`.
- **Limpieza**: quita números de página, cabeceras y pies repetidos, la página de «Índice» impresa y las ligaduras tipográficas (`ﬁ` → `fi`).
- **Idioma correcto** (español, inglés, francés…): el Kindle lo usa para el diccionario y para partir palabras.
- **Portada**: la primera página del PDF.
- **Números de página del PDF** (page-list), para lectores que los muestran.

Limitaciones: solo texto (no copia imágenes interiores ni tablas); no hace OCR, así que los PDF escaneados no tienen texto que extraer; no admite PDF con contraseña ni DRM. Los documentos a varias columnas pueden salir desordenados.

## Desarrollo

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Generar el ejecutable (`dist\ConversorPDFaEPUB.exe`, con icono):

```powershell
powershell -ExecutionPolicy Bypass -File compilar.ps1
```

Archivos:

- `conversor.py`: toda la conversión (extracción de líneas, limpieza, párrafos, capítulos y escritura del EPUB).
- `app.py`: la ventana (Tkinter).
- `icono.ico`: icono del programa; `herramientas/crear_icono.py` lo regenera (requiere Pillow).
- `compilar.ps1`: crea el `.exe` con PyInstaller.

Dependencia: [PyMuPDF](https://pymupdf.readthedocs.io/) (licencia AGPL/comercial; revísala antes de distribuir).
