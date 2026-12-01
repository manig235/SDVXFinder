from pathlib import Path
from PIL import Image

ROOT = Path(__file__).parent
layers = ["lane", "holds_normal", "laser_left_normal", "laser_left_icon_normal",
          "laser_right_normal", "laser_right_icon_normal", "text_normal", "buttons_normal"]
canvas = Image.new("RGBA", (4570, 978), "#15171b")
for layer in layers:
    canvas.alpha_composite(Image.open(ROOT / "source" / f"{layer}.png").convert("RGBA"))
canvas.convert("RGB").save(ROOT / "source-composite.png")
canvas.crop((0, 0, 620, 978)).save(ROOT / "inspection.png")
print("Saved original-layer composite and first-column inspection.")
