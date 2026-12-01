"""Independent chip check using lane-center color scans, not components."""
from pathlib import Path
import json
from PIL import Image

ROOT = Path(__file__).parent
COLUMNS = [(35,39,1347),(39,43,1472),(55,59,1972),(59,62,2097),
           (91,95,3222),(95,99,3347),(99,104,3472),(116,120,3972),(120,124,4097)]


def expected_chips(first, last):
    px = Image.open(ROOT / "source/buttons_normal.png").convert("RGBA").load()
    output = set()
    for start, end, center in COLUMNS:
        if last < start or first >= end:
            continue
        for lane, offset in [("BT-A",-15),("BT-B",-5),("BT-C",5),("BT-D",15),("FX-L",-10),("FX-R",10)]:
            rows=[]
            for y in range(978):
                red, green, blue, alpha=px[center+offset,y]
                is_fx = red > 230 and blue < 40
                if alpha > 128 and (is_fx if lane.startswith("FX") else blue > 80 and not is_fx):
                    rows.append(y)
            bottoms=[y+1 for i,y in enumerate(rows) if i==len(rows)-1 or rows[i+1] != y+1]
            for y in bottoms:
                q=(972-y)/48
                m=start+int(q//4)
                if start <= m < end and first <= m <= last:
                    output.add((m,round(q%4,6),lane))
    return output


if __name__ == "__main__":
    data=json.loads((ROOT / "ranges-extracted.json").read_text(encoding="utf-8"))
    failures=[]
    for r in data["ranges"]:
        actual={(c["measure"],round(c["beat_offset"],6),c["lane"]) for c in r["chips"]}
        expected=expected_chips(r["start_measure"],r["end_measure"])
        result={"range":[r["start_measure"],r["end_measure"]],"chips":len(actual),
                "missing":sorted(expected-actual),"extra":sorted(actual-expected),
                "duplicates":len(r["chips"])-len(actual)}
        print(json.dumps(result,ensure_ascii=False))
        if result["missing"] or result["extra"] or result["duplicates"]:
            failures.append(result)
    assert not failures, "Chip events disagree with independent source center scans"
