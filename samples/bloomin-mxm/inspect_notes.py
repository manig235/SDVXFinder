from pathlib import Path
from PIL import Image

root = Path(__file__).parent
original = Image.open(root / "source-composite.png")
original.crop((308, 380, 382, 798)).resize((296, 1672)).save(root / "notes-inspection.png")
buttons = Image.open(root / "source/buttons_normal.png").convert("RGBA")
pixels = buttons.load()
points = {(x, y) for y in range(380, 798) for x in range(310, 382) if pixels[x,y][3] > 128}
components = []
while points:
    p = points.pop()
    stack, component = [p], [p]
    while stack:
        x,y = stack.pop()
        for q in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
            if q in points:
                points.remove(q)
                component.append(q)
                stack.append(q)
    xs,ys=zip(*component)
    components.append((min(xs),min(ys),max(xs),max(ys), len(component), pixels[min(xs),max(ys)]))
for c in sorted(components, key=lambda c: -c[1]):
    print(c)
