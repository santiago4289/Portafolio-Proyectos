from pathlib import Path
import re
from typing import Callable

import cv2
import numpy as np
import pandas as pd
import pytesseract
from pytesseract import Output
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import RGBColor

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def listar_idiomas_tesseract() -> list[str]:
    """Devuelve los idiomas instalados en Tesseract (excluye 'osd')."""
    try:
        langs = pytesseract.get_languages(config="")
        filtrados = sorted(l for l in langs if l and l.lower() != "osd")
        return filtrados if filtrados else ["spa", "eng"]
    except Exception:
        return ["spa", "eng"]


def estilizar_encabezado_temporal(doc: Document, texto: str, color_fondo: str = "FFF3CD") -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(texto)
    run.bold = True
    run.font.size = doc.styles["Heading 1"].font.size
    run.font.color.rgb = RGBColor(0x66, 0x4D, 0x03)

    pPr = p._p.get_or_add_pPr()
    pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{color_fondo}"/>'))
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "12")
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), "D39E00")
    pBdr.append(bottom)
    pPr.append(pBdr)


def leer_imagen_unicode(ruta: str | Path) -> np.ndarray | None:
    """Lee imágenes en Windows aunque la ruta contenga tildes o caracteres no ASCII."""
    path = Path(ruta)
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except OSError:
        return None

def preparar_imagen_ocr(img_bgr: np.ndarray, escala_min_ancho: int = 1800) -> np.ndarray:
    """Mejora contraste y escala imágenes pequeñas para dar más resolución a la LSTM."""
    alto, ancho = img_bgr.shape[:2]
    if ancho < escala_min_ancho:
        factor = escala_min_ancho / float(ancho)
        img_bgr = cv2.resize(
            img_bgr,
            (int(ancho * factor), int(alto * factor)),
            interpolation=cv2.INTER_CUBIC,
        )

    gris = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    realzada = clahe.apply(gris)
    return cv2.fastNlMeansDenoising(realzada, h=10)


def detectar_tablas(img_gris: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Detecta regiones rectangulares de tablas a partir de líneas horizontales y verticales."""
    alto, ancho = img_gris.shape
    thresh = cv2.adaptiveThreshold(
        ~img_gris, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2
    )

    horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(25, ancho // 30), 1))
    vert_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(25, alto // 30)))

    horiz_lines = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, horiz_kernel, iterations=2)
    vert_lines = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, vert_kernel, iterations=2)

    grid = cv2.add(horiz_lines, vert_lines)
    grid_dilatada = cv2.dilate(grid, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=2)

    contornos, _ = cv2.findContours(grid_dilatada, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    tablas = []
    for cnt in contornos:
        x, y, w, h = cv2.boundingRect(cnt)
        if w > ancho * 0.35 and h > alto * 0.08:
            tiene_h = np.count_nonzero(horiz_lines[y : y + h, x : x + w]) > w * 0.5
            tiene_v = np.count_nonzero(vert_lines[y : y + h, x : x + w]) > h * 0.5
            if tiene_h and tiene_v:
                tablas.append((x, y, w, h))

    tablas.sort(key=lambda b: b[1])
    return tablas


def normalizar_ordinales(texto: str) -> str:
    """Convierte patrones típicos de OCR como '1.*', '2.?', '4?' a '1.ª'."""
    return re.sub(r"\b(\d+)\s*\.?\s*[\*\?]+(?=\s|$)", r"\1.ª", texto)


def _ocr_celda_limpia(celda_gris: np.ndarray, ch: int, idioma: str = "spa") -> tuple[str, list[float]]:
    """Preprocesa cada celda según polaridad (oscura/clara), añade margen y devuelve texto + confianzas."""
    if celda_gris.size == 0:
        return "", []

    if float(np.mean(celda_gris)) < 110:
        celda_proc = cv2.bitwise_not(celda_gris)
        _, celda_proc = cv2.threshold(celda_proc, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    else:
        celda_proc = cv2.bilateralFilter(celda_gris, d=5, sigmaColor=35, sigmaSpace=35)

    borde = 14
    celda_con_margen = cv2.copyMakeBorder(
        celda_proc, borde, borde, borde, borde, cv2.BORDER_CONSTANT, value=255
    )

    psm = "--psm 6" if ch >= 45 else "--psm 7"
    datos = pytesseract.image_to_data(
        celda_con_margen, lang=idioma, config=psm, output_type=Output.DICT
    )

    palabras: list[str] = []
    confs: list[float] = []
    for txt, conf in zip(datos["text"], datos["conf"]):
        t = str(txt).strip()
        try:
            c = float(conf)
        except (ValueError, TypeError):
            c = -1.0
        if t and c >= 0:
            palabras.append(t)
            confs.append(c)

    texto_limpio = normalizar_ordinales(" ".join(palabras))
    return texto_limpio, confs


def extraer_celdas_tabla(
    img_gris: np.ndarray, bbox: tuple[int, int, int, int], idioma: str = "spa"
) -> tuple[list[list[str]], list[float]]:
    """Segmenta celdas de una tabla, ignora residuos de bordes, alinea por columnas y devuelve confianzas."""
    x, y, w, h = bbox
    recorte = img_gris[y : y + h, x : x + w]

    thresh = cv2.adaptiveThreshold(
        ~recorte, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2
    )
    horiz = cv2.morphologyEx(
        thresh, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 25), 1))
    )
    vert = cv2.morphologyEx(
        thresh, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 25)))
    )
    mascara_lineas = cv2.add(horiz, vert)

    mascara_celdas = cv2.bitwise_not(
        cv2.dilate(mascara_lineas, np.ones((3, 3), np.uint8), iterations=1)
    )
    num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(mascara_celdas)

    min_w = max(40, int(w * 0.05))
    min_h = max(24, int(h * 0.03))
    min_area = max(1200, int((w * h) * 0.002))

    celdas = []
    for i in range(1, num_labels):
        cx, cy, cw, ch, area = stats[i]
        if cw < min_w or ch < min_h or area < min_area:
            continue
        if cw > w * 0.95 and ch > h * 0.95:
            continue
        if cw / max(ch, 1) > 12 and ch < h * 0.05:
            continue
        celdas.append((cy, cx, cw, ch, centroids[i][0], centroids[i][1]))

    if not celdas:
        return [], []

    centros_x = sorted(c[4] for c in celdas)
    tol_x = max(25.0, w * 0.04)
    clusters_x: list[list[float]] = []
    for cx_val in centros_x:
        if not clusters_x or abs(cx_val - np.mean(clusters_x[-1])) > tol_x:
            clusters_x.append([cx_val])
        else:
            clusters_x[-1].append(cx_val)
    col_centers = [float(np.mean(grp)) for grp in clusters_x]

    celdas_por_y = sorted(celdas, key=lambda c: c[5])
    filas_raw: list[list[tuple]] = []
    tol_y = max(18.0, float(np.median([c[3] for c in celdas])) * 0.5)

    for celda in celdas_por_y:
        if not filas_raw or abs(celda[5] - np.mean([r[5] for r in filas_raw[-1]])) > tol_y:
            filas_raw.append([celda])
        else:
            filas_raw[-1].append(celda)

    n_cols = len(col_centers)
    tabla_texto: list[list[str]] = []
    confs_tabla: list[float] = []

    for fila in filas_raw:
        fila_ocr = [""] * n_cols
        for cy, cx, cw, ch, c_center_x, _ in fila:
            col_idx = int(np.argmin([abs(c_center_x - cc) for cc in col_centers]))

            pad_x = max(3, int(cw * 0.04))
            pad_y = max(2, int(ch * 0.04))
            x0, y0 = max(0, cx + pad_x), max(0, cy + pad_y)
            x1, y1 = min(w, cx + cw - pad_x), min(h, cy + ch - pad_y)

            celda_img = recorte[y0:y1, x0:x1]
            texto, confs_celda = _ocr_celda_limpia(celda_img, ch, idioma)
            confs_tabla.extend(confs_celda)

            if not fila_ocr[col_idx]:
                fila_ocr[col_idx] = texto
            elif texto and texto.lower() not in fila_ocr[col_idx].lower():
                fila_ocr[col_idx] = f"{fila_ocr[col_idx]} {texto}".strip()

        tabla_texto.append(fila_ocr)

    return tabla_texto, confs_tabla


def procesar_imagen_en_documento(
    doc: Document,
    ruta_imagen: str | Path,
    idioma: str = "spa",
) -> dict:
    """Procesa una imagen con el pipeline híbrido y añade su contenido al Document."""
    ruta = Path(ruta_imagen)
    img_bgr = leer_imagen_unicode(ruta)
    if img_bgr is None:
        raise FileNotFoundError(f"No se pudo abrir la imagen: {ruta}")

    img_gris = preparar_imagen_ocr(img_bgr)
    _, ancho = img_gris.shape
    tablas = detectar_tablas(img_gris)

    img_sin_tablas = img_gris.copy()
    for x, y, w, h in tablas:
        cv2.rectangle(img_sin_tablas, (x, y), (x + w, y + h), 255, thickness=-1)

    datos = pytesseract.image_to_data(img_sin_tablas, lang=idioma, output_type=Output.DICT)
    df = pd.DataFrame(datos)
    df["conf"] = pd.to_numeric(df["conf"], errors="coerce").fillna(-1)
    df["text"] = df["text"].astype(str).str.strip()
    df = df[(df["text"] != "") & (df["conf"] >= 35)].copy()
    df["right"] = df["left"] + df["width"]

    confs_texto = df["conf"].tolist() if not df.empty else []
    confs_tablas: list[float] = []

    eventos = []
    if not df.empty:
        lineas = (
            df.groupby(["block_num", "par_num", "line_num"], sort=True)
            .agg(
                texto=("text", " ".join),
                altura=("height", "median"),
                top=("top", "min"),
                left=("left", "min"),
                right=("right", "max"),
            )
            .reset_index()
        )
        altura_base = lineas["altura"].median()
        margen_der_doc = lineas["right"].quantile(0.95)

        for (_, _), grupo in lineas.groupby(["block_num", "par_num"], sort=True):
            eventos.append(("parrafo", float(grupo["top"].min()), grupo, altura_base, margen_der_doc))

    for bbox in tablas:
        eventos.append(("tabla", float(bbox[1]), bbox, None, None))

    eventos.sort(key=lambda e: e[1])

    for tipo, _, payload, altura_base, margen_der_doc in eventos:
        if tipo == "parrafo":
            grupo = payload
            texto_completo = " ".join(grupo["texto"])
            ratio = grupo["altura"].median() / altura_base
            num_lineas = len(grupo)

            centro_par = (grupo["left"].min() + grupo["right"].max()) / 2
            esta_centrado = abs(centro_par - (ancho / 2)) < (ancho * 0.08) and (
                grupo["right"].max() - grupo["left"].min() < ancho * 0.75
            )
            esta_justificado = num_lineas > 1 and (
                margen_der_doc - grupo.iloc[:-1]["right"].median() < ancho * 0.05
            )

            if num_lineas == 1 and len(texto_completo) < 85 and ratio >= 1.35:
                p = doc.add_heading(texto_completo, level=1)
            elif num_lineas == 1 and len(texto_completo) < 85 and ratio >= 1.15:
                p = doc.add_heading(texto_completo, level=2)
            else:
                p = doc.add_paragraph(texto_completo)

            if esta_centrado:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif esta_justificado:
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        else:
            filas, confs_celdas = extraer_celdas_tabla(img_gris, payload, idioma=idioma)
            confs_tablas.extend(confs_celdas)
            if filas:
                n_filas, n_cols = len(filas), len(filas[0])
                word_table = doc.add_table(rows=n_filas, cols=n_cols)
                word_table.style = "Table Grid"
                for r_idx, fila in enumerate(filas):
                    for c_idx, valor in enumerate(fila):
                        word_table.cell(r_idx, c_idx).text = valor

    return {
        "archivo": ruta.name,
        "tablas": len(tablas),
        "confs_texto": confs_texto,
        "confs_tablas": confs_tablas,
    }


def ocr_lote_a_word(
    rutas_imagenes: list[str | Path],
    ruta_salida: str | Path,
    idioma: str = "spa",
    callback_progreso: Callable[[int, int, str], None] | None = None,
    agregar_encabezado_temporal: bool = True,
) -> dict:
    """Procesa múltiples imágenes en orden y genera un solo documento Word con saltos de página."""
    if not rutas_imagenes:
        raise ValueError("Debes proporcionar al menos una imagen para procesar.")

    doc = Document()
    if agregar_encabezado_temporal:
        estilizar_encabezado_temporal(doc, "Transcripción OCR")

    total = len(rutas_imagenes)
    total_tablas = 0
    todas_confs: list[float] = []
    errores: list[tuple[str, str]] = []

    for idx, ruta_img in enumerate(rutas_imagenes, start=1):
        ruta = Path(ruta_img)
        if callback_progreso:
            callback_progreso(idx, total, ruta.name)

        if idx > 1:
            doc.add_page_break()

        try:
            res = procesar_imagen_en_documento(doc, ruta, idioma=idioma)
            total_tablas += res["tablas"]
            todas_confs.extend(res["confs_texto"])
            todas_confs.extend(res["confs_tablas"])
        except Exception as exc:
            errores.append((ruta.name, str(exc)))
            doc.add_paragraph(f"[Error al procesar {ruta.name}: {exc}]")

    salida = Path(ruta_salida)
    salida.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(salida))

    confianza_media = float(np.mean(todas_confs)) if todas_confs else 0.0
    return {
        "ruta_salida": str(salida),
        "imagenes_procesadas": total - len(errores),
        "total_imagenes": total,
        "tablas_detectadas": total_tablas,
        "confianza_media": confianza_media,
        "errores": errores,
    }


def ocr_hibrido_a_word(ruta_imagen: str, ruta_salida: str, idioma: str = "spa") -> dict:
    """Wrapper retrocompatible para procesar una sola imagen."""
    return ocr_lote_a_word(
        rutas_imagenes=[ruta_imagen],
        ruta_salida=ruta_salida,
        idioma=idioma,
    )


if __name__ == "__main__":
    resumen = ocr_hibrido_a_word(
        ruta_imagen="cronograma.png",
        ruta_salida="salida_hibrida.docx",
        idioma="spa",
    )
    print(
        f"Listo: {resumen['ruta_salida']} | "
        f"Tablas: {resumen['tablas_detectadas']} | "
        f"Confianza media: {resumen['confianza_media']:.1f}%"
    )