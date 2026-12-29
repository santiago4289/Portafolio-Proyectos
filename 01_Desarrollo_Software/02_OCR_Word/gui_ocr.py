from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ocr_a_word import listar_idiomas_tesseract, ocr_lote_a_word


class AppOCRaWord:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("OCR a Word")
        self.root.geometry("760x540")
        self.root.minsize(640, 460)

        self.rutas_imagenes: list[Path] = []
        self.eventos: queue.Queue[tuple] = queue.Queue()
        self.hilo_trabajo: threading.Thread | None = None

        self._construir_ui()
        self._cargar_idiomas()
        self.root.after(100, self._procesar_cola_eventos)

    def _construir_ui(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        # 1. Lista de imágenes
        frame_lista = ttk.LabelFrame(main, text="Imágenes del lote (orden de páginas)", padding=8)
        frame_lista.pack(fill=tk.BOTH, expand=True)

        cont_lista = ttk.Frame(frame_lista)
        cont_lista.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.listbox = tk.Listbox(cont_lista, selectmode=tk.EXTENDED, activestyle="none")
        scrollbar = ttk.Scrollbar(cont_lista, orient=tk.VERTICAL, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scrollbar.set)

        self.listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        panel_botones = ttk.Frame(frame_lista, padding=(8, 0, 0, 0))
        panel_botones.pack(side=tk.RIGHT, fill=tk.Y)

        self.btn_agregar = ttk.Button(panel_botones, text="Agregar...", command=self._agregar_imagenes)
        self.btn_subir = ttk.Button(panel_botones, text="Subir", command=lambda: self._mover(-1))
        self.btn_bajar = ttk.Button(panel_botones, text="Bajar", command=lambda: self._mover(1))
        self.btn_quitar = ttk.Button(panel_botones, text="Quitar", command=self._quitar_seleccion)
        self.btn_limpiar = ttk.Button(panel_botones, text="Limpiar", command=self._limpiar_lista)

        for btn in (self.btn_agregar, self.btn_subir, self.btn_bajar, self.btn_quitar, self.btn_limpiar):
            btn.pack(fill=tk.X, pady=2)

        # 2. Configuración (idioma, encabezado, salida)
        frame_cfg = ttk.LabelFrame(main, text="Configuración", padding=8)
        frame_cfg.pack(fill=tk.X, pady=(10, 0))

        fila_opc = ttk.Frame(frame_cfg)
        fila_opc.pack(fill=tk.X)

        ttk.Label(fila_opc, text="Idioma:").pack(side=tk.LEFT)
        self.combo_idioma = ttk.Combobox(fila_opc, state="readonly", width=16)
        self.combo_idioma.pack(side=tk.LEFT, padx=(6, 18))

        self.var_encabezado = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            fila_opc,
            text='Incluir encabezado temporal ("Transcripción OCR")',
            variable=self.var_encabezado,
        ).pack(side=tk.LEFT)

        fila_salida = ttk.Frame(frame_cfg)
        fila_salida.pack(fill=tk.X, pady=(8, 0))

        ttk.Label(fila_salida, text="Salida .docx:").pack(side=tk.LEFT)
        self.var_salida = tk.StringVar(value=str(Path.cwd() / "salida_lote.docx"))
        self.entry_salida = ttk.Entry(fila_salida, textvariable=self.var_salida)
        self.entry_salida.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

        self.btn_salida = ttk.Button(fila_salida, text="Guardar como...", command=self._elegir_salida)
        self.btn_salida.pack(side=tk.LEFT)

        # 3. Ejecución y progreso
        frame_run = ttk.Frame(main)
        frame_run.pack(fill=tk.X, pady=(10, 0))

        self.btn_generar = ttk.Button(frame_run, text="Generar Word", command=self._iniciar_lote)
        self.btn_generar.pack(side=tk.LEFT)

        self.progress = ttk.Progressbar(frame_run, mode="determinate", maximum=100)
        self.progress.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10, 8))

        self.lbl_estado = ttk.Label(frame_run, text="Listo")
        self.lbl_estado.pack(side=tk.LEFT)

        # 4. Log / Resumen
        frame_log = ttk.LabelFrame(main, text="Registro y resumen", padding=8)
        frame_log.pack(fill=tk.BOTH, expand=False, pady=(10, 0))

        self.txt_log = tk.Text(frame_log, height=7, wrap=tk.WORD, state=tk.DISABLED)
        self.txt_log.pack(fill=tk.BOTH, expand=True)

    def _cargar_idiomas(self) -> None:
        idiomas = listar_idiomas_tesseract()
        opciones = list(idiomas)
        if "spa" in idiomas and "eng" in idiomas and "spa+eng" not in opciones:
            opciones.insert(0, "spa+eng")

        self.combo_idioma["values"] = opciones
        if "spa" in opciones:
            self.combo_idioma.set("spa")
        elif opciones:
            self.combo_idioma.set(opciones[0])

    def _log(self, mensaje: str) -> None:
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.insert(tk.END, mensaje + "\n")
        self.txt_log.see(tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    def _refrescar_listbox(self) -> None:
        self.listbox.delete(0, tk.END)
        for idx, ruta in enumerate(self.rutas_imagenes, start=1):
            self.listbox.insert(tk.END, f"{idx}. {ruta.name}  ({ruta.parent})")

    def _agregar_imagenes(self) -> None:
        archivos = filedialog.askopenfilenames(
            title="Seleccionar imágenes",
            filetypes=[
                ("Imágenes", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not archivos:
            return
        existentes = {r.resolve() for r in self.rutas_imagenes}
        for raw in archivos:
            ruta = Path(raw)
            if ruta.resolve() not in existentes:
                self.rutas_imagenes.append(ruta)
                existentes.add(ruta.resolve())
        self._refrescar_listbox()

    def _mover(self, delta: int) -> None:
        sel = list(self.listbox.curselection())
        if len(sel) != 1:
            return
        idx = sel[0]
        nuevo = idx + delta
        if 0 <= nuevo < len(self.rutas_imagenes):
            self.rutas_imagenes[idx], self.rutas_imagenes[nuevo] = (
                self.rutas_imagenes[nuevo],
                self.rutas_imagenes[idx],
            )
            self._refrescar_listbox()
            self.listbox.selection_set(nuevo)

    def _quitar_seleccion(self) -> None:
        sel = sorted(self.listbox.curselection(), reverse=True)
        for idx in sel:
            del self.rutas_imagenes[idx]
        self._refrescar_listbox()

    def _limpiar_lista(self) -> None:
        self.rutas_imagenes.clear()
        self._refrescar_listbox()

    def _elegir_salida(self) -> None:
        ruta = filedialog.asksaveasfilename(
            title="Guardar documento Word",
            defaultextension=".docx",
            initialfile=Path(self.var_salida.get()).name or "salida_lote.docx",
            filetypes=[("Documento de Word", "*.docx")],
        )
        if ruta:
            self.var_salida.set(ruta)

    def _set_controles_habilitados(self, habilitado: bool) -> None:
        estado = tk.NORMAL if habilitado else tk.DISABLED
        for btn in (
            self.btn_agregar,
            self.btn_subir,
            self.btn_bajar,
            self.btn_quitar,
            self.btn_limpiar,
            self.btn_salida,
            self.btn_generar,
        ):
            btn.configure(state=estado)
        self.entry_salida.configure(state=estado)
        self.combo_idioma.configure(state="readonly" if habilitado else tk.DISABLED)

    def _iniciar_lote(self) -> None:
        if not self.rutas_imagenes:
            messagebox.showwarning("Sin imágenes", "Agrega al menos una imagen antes de generar el Word.")
            return

        idioma = self.combo_idioma.get().strip() or "spa"
        salida = Path(self.var_salida.get().strip() or "salida_lote.docx")
        if salida.suffix.lower() != ".docx":
            salida = salida.with_suffix(".docx")
            self.var_salida.set(str(salida))

        rutas = list(self.rutas_imagenes)
        encabezado = self.var_encabezado.get()

        self._set_controles_habilitados(False)
        self.progress["value"] = 0
        self.lbl_estado.configure(text=f"0/{len(rutas)}")
        self._log(f"Iniciando lote ({len(rutas)} imágenes, idioma='{idioma}') -> {salida}")

        def callback_progreso(actual: int, total: int, nombre: str) -> None:
            self.eventos.put(("progreso", actual, total, nombre))

        def trabajador() -> None:
            try:
                resumen = ocr_lote_a_word(
                    rutas_imagenes=rutas,
                    ruta_salida=salida,
                    idioma=idioma,
                    callback_progreso=callback_progreso,
                    agregar_encabezado_temporal=encabezado,
                )
                self.eventos.put(("fin", resumen))
            except Exception as exc:
                self.eventos.put(("error", str(exc)))

        self.hilo_trabajo = threading.Thread(target=trabajador, daemon=True)
        self.hilo_trabajo.start()

    def _procesar_cola_eventos(self) -> None:
        try:
            while True:
                evento = self.eventos.get_nowait()
                kind = evento[0]

                if kind == "progreso":
                    _, actual, total, nombre = evento
                    pct = ((actual - 1) / max(total, 1)) * 100
                    self.progress["value"] = pct
                    self.lbl_estado.configure(text=f"{actual}/{total} {nombre}")
                    self._log(f"[{actual}/{total}] Procesando {nombre}...")

                elif kind == "fin":
                    resumen = evento[1]
                    self.progress["value"] = 100
                    self.lbl_estado.configure(text="Completado")
                    self._set_controles_habilitados(True)
                    linea = (
                        f"Listo: {resumen['ruta_salida']} | "
                        f"Imágenes: {resumen['imagenes_procesadas']}/{resumen['total_imagenes']} | "
                        f"Tablas: {resumen['tablas_detectadas']} | "
                        f"Confianza media: {resumen['confianza_media']:.1f}%"
                    )
                    self._log(linea)
                    if resumen["errores"]:
                        for arch, err in resumen["errores"]:
                            self._log(f"  [ERROR] {arch}: {err}")
                    messagebox.showinfo("Proceso completado", linea)

                elif kind == "error":
                    err = evento[1]
                    self.lbl_estado.configure(text="Error")
                    self._set_controles_habilitados(True)
                    self._log(f"[ERROR CRÍTICO] {err}")
                    messagebox.showerror("Error en OCR", err)
        except queue.Empty:
            pass

        self.root.after(100, self._procesar_cola_eventos)


def main() -> None:
    root = tk.Tk()
    AppOCRaWord(root)
    root.mainloop()


if __name__ == "__main__":
    main()