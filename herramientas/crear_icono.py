"""Genera icono.ico (libro abierto). Solo hace falta ejecutarlo si se quiere cambiar el icono.

    .venv\\Scripts\\python.exe -m pip install pillow
    .venv\\Scripts\\python.exe herramientas\\crear_icono.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

T = 1024  # se dibuja grande y se reduce para que los bordes queden suaves
img = Image.new("RGBA", (T, T), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((40, 40, T - 40, T - 40), radius=200, fill=(32, 76, 140))

# Libro abierto: dos páginas inclinadas con lomo central.
lomo_arriba, lomo_abajo = (T // 2, 300), (T // 2, 800)
izquierda = [(170, 230), lomo_arriba, lomo_abajo, (170, 730)]
derecha = [lomo_arriba, (T - 170, 230), (T - 170, 730), lomo_abajo]
d.polygon(izquierda, fill=(250, 248, 240))
d.polygon(derecha, fill=(236, 232, 220))
# Líneas de texto
for k in range(5):
    y = 330 + k * 75
    d.line((230, y - 20, T // 2 - 50, y + 10), fill=(140, 150, 170), width=22)
    d.line((T // 2 + 50, y + 10, T - 230, y - 20), fill=(140, 150, 170), width=22)
d.line((lomo_arriba, lomo_abajo), fill=(32, 76, 140), width=14)

destino = Path(__file__).resolve().parent.parent / "icono.ico"
img.save(destino, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((256, 256), Image.LANCZOS).save(destino.with_suffix(".png"))
print("Guardado", destino)
