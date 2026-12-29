"""Puts several page pictures side by side:  python sheet.py out.jpg height name-360 name-360 ..."""
import sys
from PIL import Image
out, height, *names = sys.argv[1:]
pictures = [Image.open(f"shots/{n}.png").convert("RGB") for n in names]
height = int(height)
pictures = [p.crop((0, 0, p.width, min(p.height, height))) for p in pictures]
sheet = Image.new("RGB", (sum(p.width + 16 for p in pictures), max(p.height for p in pictures)), "#444")
x = 0
for p in pictures:
    sheet.paste(p, (x, 0)); x += p.width + 16
sheet.save("shots/" + out, quality=88)
print(sheet.size)
