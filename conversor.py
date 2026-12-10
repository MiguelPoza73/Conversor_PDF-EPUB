"""Conversión de libros PDF a EPUB pensada para leer en Kindle.

Recorrido:
1. `_extraer_lineas`: lee cada línea del PDF con su tamaño de letra, posición y negrita.
2. `_quitar_cabeceras`: elimina números de página y cabeceras/pies repetidos.
3. `_construir_libro`: une las líneas en párrafos (aunque crucen de página), quita los
   guiones de final de línea y detecta los títulos de capítulo.
4. `_escribir_epub`: genera un EPUB 3 con índice por capítulos, portada, idioma y
   números de página del PDF original.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape
import re
import unicodedata
from uuid import uuid4
import zipfile

import pymupdf

LIGADURAS = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
FIN_DE_FRASE = tuple(".!?…:»”\"')")
PALABRA = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
# Títulos fuertes: se aceptan aunque no tengan un formato llamativo.
TITULO_CON_NOMBRE = re.compile(
    r"^(cap[ií]tulo|chapter|parte|part|libro|book|volumen|tomo|pr[oó]logo|prologue|"
    r"ep[ií]logo|epilogue|introducci[oó]n|introduction|prefacio|preface|carta|"
    r"ap[eé]ndice|appendix|conclusi[oó]n|nota (del|de la) (autor|autora|traductor|editor))\b",
    re.IGNORECASE,
)
DIALOGO = re.compile(r"^(—|–|-[^\W\d_¿¡]|-[¿¡])")
TITULO_NUMERADO = re.compile(r"^([IVXLCDM]+|\d{1,3})(\s*\.|\s*[-–—:]\s|\s*$)")
NIVEL_SUPERIOR = re.compile(r"^(parte|part|libro|book|volumen|tomo)\b", re.IGNORECASE)
IDIOMAS = {
    "es": {"de", "la", "que", "el", "en", "los", "se", "del", "las", "por", "con", "una", "su", "para", "como"},
    "en": {"the", "and", "of", "to", "in", "that", "was", "he", "it", "his", "with", "as", "had", "for", "you"},
    "fr": {"le", "de", "et", "la", "les", "des", "il", "que", "une", "dans", "qui", "est", "pas", "pour", "ne"},
    "it": {"di", "che", "il", "la", "non", "per", "un", "del", "della", "una", "si", "le", "con", "gli", "è"},
    "pt": {"de", "que", "não", "do", "da", "em", "um", "para", "uma", "os", "com", "no", "se", "na", "por"},
    "de": {"der", "die", "und", "den", "das", "nicht", "ist", "ich", "sie", "es", "mit", "sich", "des", "auf", "dem"},
}


@dataclass
class Linea:
    texto: str
    pagina: int
    tam: float
    negrita: bool
    x0: float
    x1: float
    y0: float
    y1: float
    lineas_bloque: int


@dataclass
class Capitulo:
    entradas: list = field(default_factory=list)  # [(nivel, título)] para el índice
    html: list = field(default_factory=list)
    paginas: list = field(default_factory=list)  # números de página que empiezan aquí
    debil: bool = False


def limpiar(texto):
    texto = unicodedata.normalize("NFC", texto)
    for ligadura, letras in LIGADURAS.items():
        texto = texto.replace(ligadura, letras)
    texto = texto.replace("\xad", "").replace("\xa0", " ").replace("﻿", "")
    texto = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", texto)
    return " ".join(texto.split())


def _clave(texto):
    """Versión simplificada para comparar textos (sin tildes, mayúsculas ni números)."""
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\d+", "#", re.sub(r"[^\w#]+", " ", texto)).strip()


# ---------------------------------------------------------------- extracción

def _extraer_lineas(documento, progreso):
    # Sin TEXT_PRESERVE_LIGATURES: "ﬁ" sale como "fi".
    opciones = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
    paginas = []
    total = documento.page_count
    for numero, pagina in enumerate(documento, 1):
        lineas = []
        for bloque in pagina.get_text("dict", flags=opciones, sort=True)["blocks"]:
            filas = [f for f in bloque.get("lines", []) if limpiar("".join(s["text"] for s in f["spans"]))]
            for fila in filas:
                spans = [s for s in fila["spans"] if s["text"].strip()]
                texto = limpiar("".join(s["text"] for s in fila["spans"]))
                letras = sum(len(s["text"].strip()) for s in spans) or 1
                lineas.append(Linea(
                    texto=texto,
                    pagina=numero,
                    tam=round(max(s["size"] for s in spans), 1),
                    negrita=sum(len(s["text"].strip()) for s in spans if s["flags"] & 16 or "bold" in s["font"].lower()) / letras > 0.6,
                    x0=fila["bbox"][0], x1=fila["bbox"][2], y0=fila["bbox"][1], y1=fila["bbox"][3],
                    lineas_bloque=len(filas),
                ))
        paginas.append((pagina.rect, lineas))
        if progreso and numero % 10 == 0:
            progreso(0.7 * numero / total, f"Leyendo página {numero} de {total}…")
    return paginas


def _quitar_cabeceras(paginas):
    """Quita números de página y textos que se repiten en el margen de muchas páginas."""
    def en_margen(linea, rect):
        return linea.y1 < rect.y0 + rect.height * 0.12 or linea.y0 > rect.y1 - rect.height * 0.12

    repetidos = Counter()
    for rect, lineas in paginas:
        repetidos.update({_clave(l.texto) for l in lineas if en_margen(l, rect)})
    minimo = max(3, len(paginas) * 0.2)
    resultado = []
    for rect, lineas in paginas:
        limpias = []
        for linea in lineas:
            if en_margen(linea, rect) and len(linea.texto) < 120 and (
                repetidos[_clave(linea.texto)] >= minimo
                or re.fullmatch(r"[-–—\s]*(\d{1,4}|[ivxlcdm]{1,6})[-–—\s]*", linea.texto, re.IGNORECASE)
            ):
                continue
            limpias.append(linea)
        resultado.append((rect, limpias))
    return resultado


def _es_indice_impreso(lineas, numero, total):
    """Detecta la página de 'Índice' con números de página, que no sirve en un EPUB."""
    if not lineas or (numero > 15 and numero < total - 10):
        return False
    cabecera = " ".join(_clave(l.texto) for l in lineas[:3])
    if not re.search(r"\b(indice|contenido|sumario|contents|index|table des matieres)\b", cabecera):
        return False
    con_numero = sum(1 for l in lineas if re.search(r"(^|\s|\.)\d{1,4}$", l.texto))
    return con_numero >= len(lineas) * 0.3


def _detectar_idioma(texto):
    palabras = Counter(p.lower() for p in PALABRA.findall(texto[:200_000]))
    puntos = {idioma: sum(palabras[p] for p in comunes) for idioma, comunes in IDIOMAS.items()}
    return max(puntos, key=puntos.get) if any(puntos.values()) else "es"


# ---------------------------------------------------------- párrafos y títulos

class _Unidor:
    """Une líneas quitando los guiones de corte de palabra según el vocabulario del libro."""

    def __init__(self, todas_las_lineas):
        self.vocabulario = Counter()
        incisos = 0
        for linea in todas_las_lineas:
            self.vocabulario.update(p.lower() for p in PALABRA.findall(linea.texto))
            incisos += len(re.findall(r"\w- \w", linea.texto))
        # Algunos libros usan "-" en vez de "—" para los diálogos ("-dijo Holmes- y...").
        self.guion_de_dialogo = incisos > 20

    def unir(self, anterior, siguiente):
        """Devuelve (texto_anterior_corregido, separador)."""
        corte = re.search(r"([^\W\d_]+)-$", anterior)
        inicio = re.match(r"[^\W\d_]+", siguiente)
        if not corte or not inicio:
            return anterior, " "
        izquierda, derecha = corte.group(1), inicio.group(0)
        if self.vocabulario[(izquierda + derecha).lower()] > 0:
            return anterior[:-1], ""  # "Morti-" + "mer" -> "Mortimer"
        if self.vocabulario[f"{izquierda}-{derecha}".lower()] > 0 or derecha[0].isupper():
            return anterior, ""  # compuesto real: "pipa-hacha"
        palabras = self.vocabulario[izquierda.lower()] > 1 and self.vocabulario[derecha.lower()] > 1
        if palabras and self.guion_de_dialogo:
            return anterior, " "  # inciso de diálogo: "-dijo Holmes- que..."
        if (palabras and len(izquierda) >= 4 and len(derecha) >= 4 and derecha.lower() != "mente"
                and min(self.vocabulario[izquierda.lower()], self.vocabulario[derecha.lower()]) >= 3):
            return anterior, ""  # dos palabras frecuentes: probablemente compuesto
        return anterior[:-1], ""  # corte silábico normal: "con-" + "tiene"


def _medidas_pagina(lineas, cuerpo):
    normales = [l for l in lineas if abs(l.tam - cuerpo) < 1] or lineas
    izquierda = Counter(round(l.x0) for l in normales).most_common(1)[0][0]
    derechos = sorted(l.x1 for l in normales)
    derecha = derechos[int(len(derechos) * 0.9)] if derechos else 0
    pasos = sorted(b.y0 - a.y0 for a, b in zip(normales, normales[1:]) if 0 < b.y0 - a.y0 < cuerpo * 3)
    paso = pasos[len(pasos) // 2] if pasos else cuerpo * 1.3
    return izquierda, derecha, paso


def _tipo_titulo(linea, cuerpo, cuerpo_negrita, izquierda, derecha):
    """'fuerte', 'debil' o None."""
    texto = linea.texto
    if len(texto) > 100 or texto.endswith((",", ";")) or not re.search(r"[^\W_]", texto):
        return None
    aislada = linea.lineas_bloque <= 3
    con_formato = linea.tam >= cuerpo * 1.15 or (linea.negrita and not cuerpo_negrita)
    centrada = (
        linea.x0 > izquierda + 20 and abs((linea.x0 + linea.x1) / 2 - (izquierda + derecha) / 2) < (derecha - izquierda) * 0.08
    )
    nombrado = TITULO_CON_NOMBRE.match(texto)
    if nombrado and (not texto[0].isupper() or texto[nombrado.end():].startswith(",")):
        nombrado = None  # "parte, aunque..." o "libro en un..." son texto normal
    if texto.endswith((".»", '."', ".”")) or (len(texto) > 15 and texto.endswith(".")):
        return None  # una frase terminada (nota al pie, cita), no un título
    if nombrado or TITULO_NUMERADO.match(texto):
        if aislada and (con_formato or centrada or len(texto) < 60):
            return "fuerte"
        if con_formato and len(texto) < 80:
            return "fuerte"
        return None
    if aislada and (con_formato or (centrada and texto.isupper() and len(texto) > 3)):
        return "debil"
    return None


def _unir_titulo(partes):
    """'CAPÍTULO 1' + 'El viaje' -> 'CAPÍTULO 1. El viaje'; un título partido en dos líneas se une con espacio."""
    titulo = partes[0]
    for parte in partes[1:]:
        etiqueta = len(titulo) < 16 and (TITULO_CON_NOMBRE.match(titulo) or TITULO_NUMERADO.match(titulo))
        titulo = f"{titulo.rstrip('.')}. {parte}" if etiqueta else f"{titulo} {parte}"
    return titulo


def _construir_libro(paginas, indice_pdf, progreso):
    todas = [l for _, lineas in paginas for l in lineas]
    if not todas:
        raise ValueError("El PDF no contiene texto extraíble (¿es un escaneo?). Esta versión no incluye OCR.")
    tamanos = Counter()
    for linea in todas:
        tamanos[linea.tam] += len(linea.texto)
    cuerpo = tamanos.most_common(1)[0][0]
    cuerpo_negrita = sum(len(l.texto) for l in todas if l.negrita) > sum(tamanos.values()) * 0.5
    unidor = _Unidor(todas)

    # Con marcadores en el PDF, el índice sale de ellos; si no, de los títulos detectados.
    entradas_pdf = {}
    for nivel, titulo, pagina in indice_pdf:
        titulo = limpiar(titulo)
        if titulo and pagina >= 1:
            entradas_pdf.setdefault(pagina, []).append((nivel, titulo))
    usar_indice_pdf = len(indice_pdf) >= 3

    capitulos = [Capitulo()]
    parrafo = []  # trozos de texto y números de página (int)
    ultima = None
    titulos_detectados = []

    def cerrar_parrafo():
        nonlocal parrafo
        if any(isinstance(t, str) for t in parrafo):
            html = "".join(
                f'<span epub:type="pagebreak" role="doc-pagebreak" id="pag{t}" aria-label="{t}"></span>'
                if isinstance(t, int) else escape(t, quote=False)
                for t in parrafo
            )
            capitulos[-1].html.append(f"<p>{html}</p>")
        elif parrafo:  # solo marcas de página: se conservan
            capitulos[-1].html.append("".join(
                f'<span epub:type="pagebreak" role="doc-pagebreak" id="pag{t}" aria-label="{t}"></span>' for t in parrafo
            ))
        capitulos[-1].paginas.extend(t for t in parrafo if isinstance(t, int))
        parrafo = []

    def nuevo_capitulo(entradas):
        cerrar_parrafo()
        if capitulos[-1].html or capitulos[-1].entradas:
            capitulos.append(Capitulo())
        capitulos[-1].entradas.extend(entradas)

    total = len(paginas)
    for indice, (rect, lineas) in enumerate(paginas):
        numero = indice + 1
        if not lineas:
            continue
        izquierda, derecha, paso = _medidas_pagina(lineas, cuerpo)
        marca_pendiente = numero

        pendientes_pdf = list(entradas_pdf.get(numero, [])) if usar_indice_pdf else []
        if pendientes_pdf:
            # Si el título del marcador aparece en la página, el capítulo empieza en esa línea.
            claves = [_clave(t) for _, t in pendientes_pdf]
            if not any(any(_clave(l.texto) and (_clave(l.texto) in c or c in _clave(l.texto)) for c in claves) for l in lineas[:8]):
                nuevo_capitulo(pendientes_pdf)
                pendientes_pdf = []
                ultima = None

        i = 0
        while i < len(lineas):
            linea = lineas[i]
            tipo = _tipo_titulo(linea, cuerpo, cuerpo_negrita, izquierda, derecha)

            if pendientes_pdf and i < 8:
                clave = _clave(linea.texto)
                if clave and any(clave in _clave(t) or _clave(t) in clave for _, t in pendientes_pdf):
                    nuevo_capitulo(pendientes_pdf)
                    titulo = " ".join(l.texto for l in lineas[i:i + 1])
                    capitulos[-1].html.append(f"<h1>{escape(titulo, quote=False)}</h1>")
                    pendientes_pdf = []
                    if marca_pendiente:
                        capitulos[-1].paginas.append(marca_pendiente)
                        capitulos[-1].html.insert(0, f'<span epub:type="pagebreak" role="doc-pagebreak" id="pag{marca_pendiente}" aria-label="{marca_pendiente}"></span>')
                        marca_pendiente = None
                    ultima = None
                    i += 1
                    continue

            if tipo:
                # Agrupa las líneas de título consecutivas ("CAPÍTULO 1" + "El comienzo").
                grupo = [(linea, tipo)]
                j = i + 1
                while j < len(lineas) and len(grupo) < 4:
                    otro = _tipo_titulo(lineas[j], cuerpo, cuerpo_negrita, izquierda, derecha)
                    if not otro or lineas[j].y0 - lineas[j - 1].y1 > paso * 4:
                        break
                    grupo.append((lineas[j], otro))
                    j += 1
                cerrar_parrafo()
                if marca_pendiente:
                    parrafo.append(marca_pendiente)
                    marca_pendiente = None
                    cerrar_parrafo()
                fuertes = [k for k, (_, t) in enumerate(grupo) if t == "fuerte"]
                if not usar_indice_pdf and fuertes:
                    for l, _ in grupo[:fuertes[0]]:
                        capitulos[-1].html.append(f'<p class="titulo">{escape(l.texto, quote=False)}</p>')
                    for posicion, inicio in enumerate(fuertes):
                        fin = fuertes[posicion + 1] if posicion + 1 < len(fuertes) else len(grupo)
                        partes = [l.texto for l, _ in grupo[inicio:fin]]
                        titulo = _unir_titulo(partes)
                        nivel = 1 if NIVEL_SUPERIOR.match(partes[0]) else 2
                        nuevo_capitulo([(nivel, titulo)])
                        capitulos[-1].html.append(
                            f"<h{nivel}>" + "<br/>".join(escape(p, quote=False) for p in partes) + f"</h{nivel}>"
                        )
                        titulos_detectados.append(titulo)
                elif not usar_indice_pdf:
                    titulo = _unir_titulo([l.texto for l, _ in grupo])
                    nuevo_capitulo([(2, titulo)])
                    capitulos[-1].html.append("<h2>" + "<br/>".join(escape(l.texto, quote=False) for l, _ in grupo) + "</h2>")
                    capitulos[-1].debil = True  # título detectado solo por formato
                else:
                    for l, _ in grupo:
                        capitulos[-1].html.append(f'<p class="titulo">{escape(l.texto, quote=False)}</p>')
                ultima = None
                i = j
                continue

            # ¿Empieza párrafo nuevo o sigue el anterior?
            nuevo = True
            if ultima is not None and parrafo:
                if ultima.pagina == linea.pagina:
                    sangria = linea.x0 > izquierda + cuerpo * 0.6
                    hueco = linea.y0 - ultima.y0 > paso * 1.35
                    anterior_corta = ultima.x1 < derecha - cuerpo * 2.5 and ultima.texto.endswith(FIN_DE_FRASE)
                    dialogo = DIALOGO.match(linea.texto) and ultima.texto.endswith(FIN_DE_FRASE)
                    nuevo = sangria or hueco or anterior_corta or bool(dialogo)
                else:  # cambio de página: sigue si la frase no había terminado
                    sangria = linea.x0 > izquierda + cuerpo * 0.6
                    nuevo = sangria or ultima.texto.endswith(FIN_DE_FRASE)
            if nuevo:
                cerrar_parrafo()
            if marca_pendiente:
                parrafo.append(marca_pendiente)
                marca_pendiente = None
            textos = [k for k, t in enumerate(parrafo) if isinstance(t, str)]
            if textos:
                k = textos[-1]
                parrafo[k], separador = unidor.unir(parrafo[k], linea.texto)
                if separador:
                    parrafo[k] += separador
            parrafo.append(linea.texto)
            ultima = linea
            i += 1
        if progreso and numero % 20 == 0:
            progreso(0.7 + 0.25 * numero / total, "Organizando capítulos…")
    cerrar_parrafo()

    # Los títulos "débiles" (solo negrita o letra grande) se descartan como capítulos si el
    # libro ya tiene títulos claros ("CAPÍTULO 3", "IV. ...") o si salen demasiados.
    debiles = [c for c in capitulos if c.debil]
    if debiles and (len(debiles) > max(10, len(paginas) / 3) or len(titulos_detectados) >= 3):
        fusionados = [capitulos[0]]
        for capitulo in capitulos[1:]:
            if capitulo.debil:
                fusionados[-1].html.extend(
                    h.replace("<h2>", '<p class="titulo">').replace("</h2>", "</p>") for h in capitulo.html
                )
                fusionados[-1].paginas.extend(capitulo.paginas)
            else:
                fusionados.append(capitulo)
        capitulos = fusionados
    return [c for c in capitulos if c.html], cuerpo


# ------------------------------------------------------------------- EPUB

CSS = """body { margin: 0 2%; }
p { margin: 0; text-indent: 1.3em; text-align: justify; }
h1, h2, h3 { text-align: center; margin: 2em 0 1em; page-break-before: always; }
h1 { font-size: 1.5em; } h2 { font-size: 1.3em; }
p.titulo { text-align: center; text-indent: 0; font-weight: bold; margin: 1em 0; }
"""


def _xhtml(titulo, idioma, cuerpo):
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{idioma}" xml:lang="{idioma}">\n'
        f'<head><meta charset="utf-8"/><title>{escape(titulo)}</title>'
        '<link rel="stylesheet" type="text/css" href="estilo.css"/></head>\n'
        f"<body>\n{cuerpo}\n</body>\n</html>\n"
    )


def _dividir_largos(capitulos, maximo=150_000):
    """Divide capítulos enormes en varios archivos (el lector va más fluido)."""
    resultado = []
    for capitulo in capitulos:
        actual = Capitulo(entradas=capitulo.entradas)
        tam = 0
        for bloque in capitulo.html:
            if tam > maximo and not bloque.startswith("<h"):
                resultado.append(actual)
                actual, tam = Capitulo(), 0
            actual.html.append(bloque)
            tam += len(bloque)
        resultado.append(actual)
    return resultado


def _escribir_epub(destino, titulo, autor, idioma, capitulos, portada):
    identificador = f"urn:uuid:{uuid4()}"
    archivos = [(f"cap{n:03d}.xhtml", c) for n, c in enumerate(capitulos, 1)]

    # Índice: lista anidada según el nivel de cada entrada.
    entradas = [(nivel, texto, nombre) for nombre, c in archivos for nivel, texto in c.entradas]
    if not entradas:
        entradas = [(1, titulo, archivos[0][0])]
    minimo = min(n for n, _, _ in entradas)
    toc, previo = [], 0
    for nivel, texto, nombre in entradas:
        nivel = min(nivel - minimo + 1, previo + 1)
        if previo == 0:
            pass
        elif nivel > previo:
            toc.append("<ol>")
        else:
            toc.append("</li>")
            for _ in range(previo - nivel):
                toc.append("</ol></li>")
        toc.append(f'<li><a href="{nombre}">{escape(texto)}</a>')
        previo = nivel
    toc.append("</li>")
    for _ in range(previo - 1):
        toc.append("</ol></li>")
    paginas = [(p, nombre) for nombre, c in archivos for p in re.findall(r'id="pag(\d+)"', "".join(c.html))]
    lista_paginas = "".join(f'<li><a href="{nombre}#pag{p}">{p}</a></li>' for p, nombre in paginas)
    primero = next((nombre for nombre, c in archivos if c.entradas), archivos[0][0])
    nav = _xhtml("Índice", idioma, (
        f'<nav epub:type="toc" id="toc"><h1>Índice</h1><ol>{"".join(toc)}</ol></nav>\n'
        f'<nav epub:type="page-list" hidden=""><ol>{lista_paginas}</ol></nav>\n'
        f'<nav epub:type="landmarks" hidden=""><ol><li><a epub:type="bodymatter" href="{primero}">Inicio</a></li>'
        f'<li><a epub:type="toc" href="nav.xhtml">Índice</a></li></ol></nav>'
    ))

    # NCX para lectores antiguos (índice plano).
    puntos = "".join(
        f'<navPoint id="n{k}" playOrder="{k}"><navLabel><text>{escape(texto)}</text></navLabel><content src="{nombre}"/></navPoint>'
        for k, (_, texto, nombre) in enumerate(entradas, 1)
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{identificador}"/></head>'
        f"<docTitle><text>{escape(titulo)}</text></docTitle><navMap>{puntos}</navMap></ncx>"
    )

    manifiesto = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="estilo.css" media-type="text/css"/>',
    ]
    if portada:
        manifiesto.append('<item id="portada" href="portada.jpg" media-type="image/jpeg" properties="cover-image"/>')
    manifiesto += [f'<item id="c{n}" href="{nombre}" media-type="application/xhtml+xml"/>' for n, (nombre, _) in enumerate(archivos, 1)]
    spine = "".join(f'<itemref idref="c{n}"/>' for n in range(1, len(archivos) + 1))
    modificado = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="id">{identificador}</dc:identifier>'
        f"<dc:title>{escape(titulo)}</dc:title>"
        + (f"<dc:creator>{escape(autor)}</dc:creator>" if autor else "")
        + f"<dc:language>{idioma}</dc:language>"
        f'<meta property="dcterms:modified">{modificado}</meta>'
        + ('<meta name="cover" content="portada"/>' if portada else "")
        + f'</metadata><manifest>{"".join(manifiesto)}</manifest>'
        f'<spine toc="ncx">{spine}</spine></package>'
    )

    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as epub:
        epub.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        epub.writestr("META-INF/container.xml", (
            '<?xml version="1.0" encoding="utf-8"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
        ))
        epub.writestr("OEBPS/content.opf", opf)
        epub.writestr("OEBPS/nav.xhtml", nav)
        epub.writestr("OEBPS/toc.ncx", ncx)
        epub.writestr("OEBPS/estilo.css", CSS)
        if portada:
            epub.writestr("OEBPS/portada.jpg", portada)
        for nombre, capitulo in archivos:
            nombre_cap = capitulo.entradas[0][1] if capitulo.entradas else titulo
            epub.writestr(f"OEBPS/{nombre}", _xhtml(nombre_cap, idioma, "\n".join(capitulo.html)))
    return len(entradas)


# ------------------------------------------------------------- uso público

def sugerir_metadatos(ruta):
    """Título y autor propuestos a partir de los metadatos del PDF o del nombre del archivo."""
    with pymupdf.open(ruta) as documento:
        meta = documento.metadata or {}
    titulo = limpiar(meta.get("title") or "")
    if not titulo or re.search(r"\.(indd|pdf|docx?|odt|rtf|txt|qxd)$", titulo, re.IGNORECASE) or "_" in titulo:
        titulo = limpiar(ruta.stem.replace("_", " "))
    return titulo, limpiar(meta.get("author") or "")


def pdf_a_epub(origen, destino, titulo=None, autor=None, progreso=None):
    with pymupdf.open(origen) as documento:
        if documento.needs_pass:
            raise ValueError("El PDF tiene contraseña. Guarda una copia sin protección.")
        if progreso:
            progreso(0.0, "Leyendo el PDF…")
        paginas = _extraer_lineas(documento, progreso)
        total = len(paginas)

        # Portada: imagen de la primera página. Si casi no tiene texto, no se repite como texto.
        pix = documento[0].get_pixmap(dpi=150)
        portada = pix.tobytes("jpeg", jpg_quality=85)
        if sum(len(l.texto) for l in paginas[0][1]) < 400:
            paginas[0] = (paginas[0][0], [])

        paginas = _quitar_cabeceras(paginas)
        paginas = [
            (rect, [] if _es_indice_impreso(lineas, n, total) else lineas)
            for n, (rect, lineas) in enumerate(paginas, 1)
        ]
        indice_pdf = documento.get_toc(simple=True)

        capitulos, _ = _construir_libro(paginas, indice_pdf, progreso)
        texto = " ".join(re.sub("<[^>]+>", " ", h) for c in capitulos for h in c.html)
        idioma = _detectar_idioma(texto)
        sugerido_titulo, sugerido_autor = sugerir_metadatos(origen)
        titulo = (titulo or "").strip() or sugerido_titulo
        autor = (autor or "").strip() or sugerido_autor
        if progreso:
            progreso(0.97, "Guardando el EPUB…")
        en_indice = _escribir_epub(destino, titulo, autor, idioma, _dividir_largos(capitulos), portada)
        vacias = sum(1 for _, lineas in paginas if not lineas)
    resumen = f"Capítulos en el índice: {en_indice}. Páginas del PDF: {total}"
    if vacias:
        resumen += f" ({vacias} sin texto u omitidas: portada, índice impreso o páginas escaneadas)"
    return resumen + "."
