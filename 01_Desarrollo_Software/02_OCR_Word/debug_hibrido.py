from pathlib import Path
import cv2
import numpy as np
import pytesseract
from pytesseract import Output

from ocr_a_word import detectar_tablas, preparar_imagen_ocr

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def leer_celda_con_confianza(
    celda_gris: np.ndarray, ch: int, idioma: str = "spa"
) -> tuple[str, list[float]]:
    """Ejecuta OCR sobre una celda con preprocesamiento adaptativo y devuelve texto y confianzas."""
    if celda_gris.size == 0:
        return "", []

    # Invertir y binarizar si el fondo es oscuro (p. ej. encabezados sombreados)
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

    return " ".join(palabras), confs


def generar_debug_hibrido(
    ruta_imagen: str,
    salida_png: str = "debug_hibrido.png",
    idioma: str = "spa",
    carpeta_celdas: str | None = "debug_celdas",
    umbral_conf_texto: float = 35.0,
) -> None:
    img_bgr = cv2.imread(ruta_imagen)
    if img_bgr is None:
        raise FileNotFoundError(f"No se pudo abrir la imagen: {ruta_imagen}")

    img_gris = preparar_imagen_ocr(img_bgr)
    alto, ancho = img_gris.shape
    tablas = detectar_tablas(img_gris)

    # 1. Enmascarar tablas para inspeccionar el OCR del texto libre
    img_sin_tablas = img_gris.copy()
    for x, y, w, h in tablas:
        cv2.rectangle(img_sin_tablas, (x, y), (x + w, y + h), 255, thickness=-1)

    datos_texto = pytesseract.image_to_data(img_sin_tablas, lang=idioma, output_type=Output.DICT)
    lienzo = cv2.cvtColor(img_gris, cv2.COLOR_GRAY2BGR)

    confs_texto: list[float] = []
    detecciones_bajas: list[tuple[str, float, str]] = []

    for i in range(len(datos_texto["text"])):
        txt = str(datos_texto["text"][i]).strip()
        try:
            conf = float(datos_texto["conf"][i])
        except (ValueError, TypeError):
            conf = -1.0
        if not txt or conf < umbral_conf_texto:
            continue

        confs_texto.append(conf)
        x, y, w, h = (
            datos_texto["left"][i],
            datos_texto["top"][i],
            datos_texto["width"][i],
            datos_texto["height"][i],
        )
        cv2.rectangle(lienzo, (x, y), (x + w, y + h), (255, 255, 0), 1)
        if conf < 60:
            detecciones_bajas.append((txt, conf, "texto_libre"))

    out_celdas = Path(carpeta_celdas) if carpeta_celdas else None
    if out_celdas:
        out_celdas.mkdir(parents=True, exist_ok=True)

    confs_tabla: list[float] = []

    # 2. Inspeccionar cada tabla, sus celdas y la confianza por celda
    for t_idx, (x, y, w, h) in enumerate(tablas):
        cv2.rectangle(lienzo, (x, y), (x + w, y + h), (255, 0, 0), 3)
        cv2.putText(
            lienzo,
            f"Tabla {t_idx}",
            (x, max(20, y - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (255, 0, 0),
            2,
        )

        recorte = img_gris[y : y + h, x : x + w]
        thresh = cv2.adaptiveThreshold(
            ~recorte, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2
        )
        horiz = cv2.morphologyEx(
            thresh,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 25), 1)),
        )
        vert = cv2.morphologyEx(
            thresh,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 25))),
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
            continue

        # Agrupar columnas por centroide X
        centros_x = sorted(c[4] for c in celdas)
        tol_x = max(25.0, w * 0.04)
        clusters_x: list[list[float]] = []
        for cx_val in centros_x:
            if not clusters_x or abs(cx_val - np.mean(clusters_x[-1])) > tol_x:
                clusters_x.append([cx_val])
            else:
                clusters_x[-1].append(cx_val)
        col_centers = [float(np.mean(grp)) for grp in clusters_x]

        # Agrupar filas por centroide Y
        celdas_por_y = sorted(celdas, key=lambda c: c[5])
        filas_raw: list[list[tuple]] = []
        tol_y = max(18.0, float(np.median([c[3] for c in celdas])) * 0.5)
        for celda in celdas_por_y:
            if not filas_raw or abs(celda[5] - np.mean([r[5] for r in filas_raw[-1]])) > tol_y:
                filas_raw.append([celda])
            else:
                filas_raw[-1].append(celda)

        cols_por_fila = [len(f) for f in filas_raw]
        print(f"Tabla {t_idx}: {len(filas_raw)} filas | cols por fila: {cols_por_fila}")

        for r_idx, fila in enumerate(filas_raw):
            fila.sort(key=lambda c: c[1])
            for cy, cx, cw, ch, c_center_x, _ in fila:
                c_idx = int(np.argmin([abs(c_center_x - cc) for cc in col_centers]))
                gx0, gy0 = x + cx, y + cy
                gx1, gy1 = gx0 + cw, gy0 + ch

                # Componente detectado (verde)
                cv2.rectangle(lienzo, (gx0, gy0), (gx1, gy1), (0, 200, 0), 2)

                # Recorte real enviado a Tesseract (naranja) con padding vertical más suave
                pad_x = max(3, int(cw * 0.04))
                pad_y = max(2, int(ch * 0.04))
                rx0, ry0 = max(0, cx + pad_x), max(0, cy + pad_y)
                rx1, ry1 = min(w, cx + cw - pad_x), min(h, cy + ch - pad_y)
                cv2.rectangle(lienzo, (x + rx0, y + ry0), (x + rx1, y + ry1), (0, 140, 255), 1)

                cv2.putText(
                    lienzo,
                    f"({r_idx},{c_idx})",
                    (gx0 + 2, min(alto - 4, gy0 + 14)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.42,
                    (0, 0, 220),
                    1,
                )

                celda_gris = recorte[ry0:ry1, rx0:rx1]
                texto, confs_celda = leer_celda_con_confianza(celda_gris, ch, idioma=idioma)
                confs_tabla.extend(confs_celda)

                conf_celda = float(np.mean(confs_celda)) if confs_celda else 0.0
                if conf_celda < 65 or len(texto) < 3:
                    detecciones_bajas.append((texto or "[VACIO]", conf_celda, f"t{t_idx}_r{r_idx}_c{c_idx}"))
                    if out_celdas and celda_gris.size > 0:
                        cv2.imwrite(
                            str(out_celdas / f"t{t_idx}_r{r_idx}_c{c_idx}.png"),
                            celda_gris,
                        )

    Path(salida_png).parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(salida_png, lienzo)

    todas = confs_texto + confs_tabla
    print(f"Imagen de depuración guardada en: {salida_png}")
    if todas:
        print(f"Confianza media global: {np.mean(todas):.1f}% ({len(todas)} palabras)")
    if confs_texto:
        print(f"  - Texto libre: {np.mean(confs_texto):.1f}% ({len(confs_texto)} palabras)")
    if confs_tabla:
        print(f"  - Celdas de tabla: {np.mean(confs_tabla):.1f}% ({len(confs_tabla)} palabras)")

    if detecciones_bajas:
        detecciones_bajas.sort(key=lambda item: item[1])
        print("Peores detecciones / celdas a revisar:")
        for txt, conf, origen in detecciones_bajas[:8]:
            print(f"  [{origen}] {conf:.1f}% -> {txt}")


if __name__ == "__main__":
    generar_debug_hibrido("cronograma.png")