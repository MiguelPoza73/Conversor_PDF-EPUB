"""Ventana del conversor PDF → EPUB. La conversión está en conversor.py."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from conversor import pdf_a_epub, sugerir_metadatos


def recurso(nombre):
    """Ruta a un archivo incluido junto al programa (también dentro del .exe)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / nombre


def convertir(origen, destino, titulo, autor, progreso):
    """Escribe primero un temporal para no dejar un EPUB a medias si algo falla."""
    if origen.resolve() == destino.resolve():
        raise ValueError("El destino debe ser distinto del archivo original.")
    with tempfile.NamedTemporaryFile(dir=destino.parent, suffix=".epub", delete=False) as archivo:
        temporal = Path(archivo.name)
    try:
        resumen = pdf_a_epub(origen, temporal, titulo, autor, progreso)
        temporal.replace(destino)
        return resumen
    finally:
        temporal.unlink(missing_ok=True)


class Aplicacion:
    def __init__(self, ventana):
        self.ventana = ventana
        self.origen = None
        self.tarea = None
        self.avance = (0.0, "")
        self.ejecutor = ThreadPoolExecutor(max_workers=1)
        ventana.title("Conversor PDF a EPUB")
        ventana.geometry("560x330")
        ventana.minsize(480, 330)
        ventana.protocol("WM_DELETE_WINDOW", self.cerrar)
        try:
            ventana.iconbitmap(default=str(recurso("icono.ico")))
        except tk.TclError:
            pass

        marco = ttk.Frame(ventana, padding=20)
        marco.pack(fill="both", expand=True)
        marco.columnconfigure(1, weight=1)

        self.elegir = ttk.Button(marco, text="Elegir PDF…", command=self.seleccionar)
        self.elegir.grid(row=0, column=0, sticky="w")
        self.nombre = tk.StringVar(value="Ningún archivo elegido")
        ttk.Label(marco, textvariable=self.nombre).grid(row=0, column=1, sticky="w", padx=10)

        ttk.Label(marco, text="Título:").grid(row=1, column=0, sticky="w", pady=(16, 4))
        self.titulo = tk.StringVar()
        self.campo_titulo = ttk.Entry(marco, textvariable=self.titulo)
        self.campo_titulo.grid(row=1, column=1, sticky="ew", padx=10, pady=(16, 4))
        ttk.Label(marco, text="Autor:").grid(row=2, column=0, sticky="w", pady=4)
        self.autor = tk.StringVar()
        self.campo_autor = ttk.Entry(marco, textvariable=self.autor)
        self.campo_autor.grid(row=2, column=1, sticky="ew", padx=10, pady=4)
        ttk.Label(marco, text="Es lo que mostrará el Kindle en la biblioteca.", foreground="#666").grid(
            row=3, column=1, sticky="w", padx=10
        )

        self.boton = ttk.Button(marco, text="Convertir a EPUB", command=self.iniciar, state="disabled")
        self.boton.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(18, 8))
        self.progreso = ttk.Progressbar(marco, mode="determinate", maximum=1.0)
        self.progreso.grid(row=5, column=0, columnspan=2, sticky="ew")
        self.estado = tk.StringVar(value="Solo texto: las imágenes interiores no se copian. Sin OCR para PDF escaneados.")
        ttk.Label(marco, textvariable=self.estado, wraplength=500).grid(row=6, column=0, columnspan=2, sticky="w", pady=8)

    def seleccionar(self):
        ruta = filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")])
        if not ruta:
            return
        self.origen = Path(ruta)
        self.nombre.set(self.origen.name)
        try:
            titulo, autor = sugerir_metadatos(self.origen)
        except Exception as error:
            messagebox.showerror("No se puede abrir el PDF", str(error))
            return
        self.titulo.set(titulo)
        self.autor.set(autor)
        self.boton.configure(state="normal")
        self.progreso["value"] = 0
        self.estado.set("Revisa el título y el autor y pulsa «Convertir a EPUB».")

    def iniciar(self):
        ruta = filedialog.asksaveasfilename(
            initialdir=str(self.origen.parent), initialfile=self.origen.stem + ".epub",
            defaultextension=".epub", filetypes=[("EPUB", "*.epub")],
        )
        if not ruta:
            return
        destino = Path(ruta).with_suffix(".epub")
        for control in (self.boton, self.elegir, self.campo_titulo, self.campo_autor):
            control.configure(state="disabled")
        self.avance = (0.0, "Empezando…")
        self.tarea = self.ejecutor.submit(
            convertir, self.origen, destino, self.titulo.get(), self.autor.get(), self.informar
        )
        self.ventana.after(100, lambda: self.comprobar(destino))

    def informar(self, fraccion, texto):
        # Se llama desde el hilo de conversión: solo guarda el dato; la ventana lo lee.
        self.avance = (fraccion, texto)

    def comprobar(self, destino):
        fraccion, texto = self.avance
        self.progreso["value"] = fraccion
        self.estado.set(texto)
        if not self.tarea.done():
            self.ventana.after(100, lambda: self.comprobar(destino))
            return
        for control in (self.boton, self.elegir, self.campo_titulo, self.campo_autor):
            control.configure(state="normal")
        try:
            resumen = self.tarea.result()
        except Exception as error:
            self.progreso["value"] = 0
            self.estado.set("No se pudo convertir el archivo.")
            messagebox.showerror("Error de conversión", str(error))
            return
        self.progreso["value"] = 1.0
        self.estado.set(resumen)
        if messagebox.askyesno("EPUB guardado", f"Guardado en:\n{destino}\n\n{resumen}\n\n¿Abrir la carpeta?"):
            os.startfile(destino.parent)

    def cerrar(self):
        if self.tarea and not self.tarea.done():
            messagebox.showinfo("Conversión en curso", "Espera a que termine antes de cerrar.")
            return
        self.ejecutor.shutdown(wait=False)
        self.ventana.destroy()


if __name__ == "__main__":
    raiz = tk.Tk()
    Aplicacion(raiz)
    raiz.mainloop()
