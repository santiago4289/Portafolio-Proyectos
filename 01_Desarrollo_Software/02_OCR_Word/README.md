# OCR Híbrido a Word (Lotes, Tablas y GUI)

Aplicación **local-first** en Python para extraer texto estructurado, encabezados y tablas desde imágenes hacia documentos de Word (`.docx`), combinando visión por computadora con **OpenCV**, reconocimiento óptico con **Tesseract** (`pytesseract`) y una interfaz gráfica ligera en **Tkinter**.

---

## Características principales

* **Pipeline híbrido texto + tablas:** detecta regiones tabulares mediante máscaras morfológicas, las enmascara para evitar interferencias y procesa el texto libre respetando la jerarquía de títulos y párrafos.
* **Segmentación robusta de celdas:** filtra residuos de bordes mediante umbrales relativos, agrupa columnas por coordenadas $X$ y filas por centroides $Y$, eliminando columnas fantasma y texto duplicado.
* **Preprocesamiento adaptativo:** aplica CLAHE, reducción de ruido, lectura compatible con rutas Unicode en Windows (`np.fromfile` + `cv2.imdecode`), inversión/Otsu para encabezados oscuros y filtrado bilateral con margen blanco para celdas claras.
* **Normalización y métricas:** corrige patrones comunes de ordinales (`1.ª`, `2.ª`, `3.ª`, `4.ª`) mediante expresiones regulares y calcula la confianza media global, de texto libre y de celdas de tabla.
* **Procesamiento por lotes multi-imagen:** genera un único documento `.docx` con saltos de página entre imágenes y reporte de errores por archivo.
* **Interfaz gráfica en Tkinter (`gui_ocr.py`):** permite agregar, reordenar, quitar o limpiar imágenes, detectar dinámicamente los idiomas instalados en Tesseract (incluyendo `spa+eng`), definir la ruta de salida y monitorear el progreso en un hilo secundario sin congelar la ventana.

---

## Estructura recomendada de la carpeta

> **Dónde colocar las imágenes de depuración:** crea una subcarpeta llamada `assets/` (o `img/`) dentro de la carpeta de tu proyecto en GitHub y sube allí tus tres capturas usando nombres limpios (sin espacios ni tildes) para que los enlaces de Markdown funcionen sin problemas.

```text
02_OCR_Word/
├── assets/
│   ├── depuracion_visual_1.png
│   ├── resultados_depuracion_visual_1.png
│   ├── debug_v3.jpg
│   └── resultados_depuracion_final.png
├── ocr_a_word.py      # Motor OCR híbrido, detección de idiomas y lotes a Word
├── gui_ocr.py         # Interfaz gráfica en Tkinter con cola de eventos y progreso
├── debug_hibrido.py   # Depuración visual de cajas, recortes y confianza por celda
└── README.md
```

---

## Requisitos y entorno

* **Python 3.10+** (probado en entorno local `ocr_docx`, Windows)
* **Tesseract OCR** (v5.x) instalado en el sistema (ruta por defecto: `C:\Program Files\Tesseract-OCR\tesseract.exe`) con los paquetes de idioma necesarios (`spa`, `eng`, etc.).
* Dependencias Python:
  * `opencv-python`
  * `numpy`
  * `pandas`
  * `pytesseract`
  * `python-docx`
  * `tkinter` (incluido en la distribución estándar de Python en Windows)

---

## Uso

### 1. Interfaz gráfica (recomendado)

```bash
python gui_ocr.py
```

1. Agrega las imágenes en el orden deseado y ajústalas con **Subir / Bajar**.
2. Selecciona el idioma de Tesseract y, si lo deseas, el encabezado temporal.
3. Elige la ruta del `.docx` de salida y pulsa **Generar Word**.

### 2. Procesamiento por lotes desde Python

```python
from ocr_a_word import ocr_lote_a_word

resumen = ocr_lote_a_word(
    rutas_imagenes=["cronograma.png", "Pag1.png"],
    ruta_salida="salida_lote.docx",
    idioma="spa",
    callback_progreso=lambda actual, total, nombre: print(f"[{actual}/{total}] {nombre}"),
)
print(resumen)
```

### 3. Depuración visual y confianza

```bash
python debug_hibrido.py
```

Genera una imagen anotada con las regiones de tabla, celdas detectadas, recortes enviados a Tesseract y el desglose de confianza en consola.

---

## Evolución y validación visual (Antes vs. Después)

| Etapa | Hallazgo / Cambio clave | Resultado observado |
| :--- | :--- | :--- |
| **1. Diagnóstico inicial** | Tesseract colapsaba la tabla en un solo bloque horizontal, mezclando columnas y perdiendo la estructura tabular. | Confianza media base de **85.5%**. |
| **2. Segmentación híbrida (`V2`)** | Aislamiento de la tabla mediante morfología con OpenCV y OCR celda por celda con alineación por coordenadas $X$. | Estructura tabular recuperada; celdas aún sensibles a bordes y sombreados. |
| **3. Pipeline final (`Final`)** | Umbrales relativos anti-residuos, polaridad adaptativa (Otsu/bilateral), margen blanco de `14 px`, regex para ordinales (`1.ª`–`4.ª`), lectura Unicode y soporte multi-imagen. | **93.9%** de confianza global (**95.7%** texto libre, **93.0%** celdas) sobre 361 palabras y exportación en lote sin errores en OneDrive. |

### 1. Diagnóstico inicial (OCR sin segmentación de tabla)
En la primera prueba, Tesseract fusionaba el texto de distintas columnas en una misma línea horizontal, impidiendo reconstruir la tabla en Word.

![Diagnóstico inicial del OCR](assets/01_debug_inicial.png)

### 2. Segmentación híbrida intermedia (`V2`)
Al aislar la cuadrícula y extraer cada celda por separado, se recuperó la estructura de 4 columnas y se eliminó la mezcla entre filas.

![Depuración visual V2](assets/02_debug_v2.jpg)

### 3. Resultado final (`93.9%` de confianza global)
Con los filtros geométricos, polaridad adaptativa para encabezados oscuros y márgenes blancos de recorte, la alineación y la precisión de lectura se consolidaron tanto en tablas como en texto libre.

![Depuración visual final](assets/03_debug_final.jpg)

---

## Limitaciones conocidas

* Glifos diminutos o celdas muy cortas con fondo sombreado (como viñetas circulares o la celda de *Receso*) pueden requerir un repaso manual rápido en Word.
* Siglas muy específicas o términos técnicos poco frecuentes en el diccionario base de Tesseract pueden presentar erratas puntuales.
* La ruta por defecto de `tesseract_cmd` está configurada para Windows; conviene leerla desde variable de entorno si se ejecuta en Linux o macOS.
