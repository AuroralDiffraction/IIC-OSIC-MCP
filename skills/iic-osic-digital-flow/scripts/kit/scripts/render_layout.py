# KLayout batch render of the final GDS.
# Usage: klayout -z -rd gds=<file.gds> -rd out=<prefix> -r render_layout.py
# Writes <prefix>_full.png (whole macro) and <prefix>_zoom.png (40x40 um at the centre).
import pya, os

gds = globals().get("gds")
out = globals().get("out", "layout")
lyp = "/foss/pdks/sky130A/libs.tech/klayout/tech/sky130A.lyp"

lv = pya.LayoutView()
lv.set_config("background-color", "#ffffff")
lv.set_config("grid-visible", "false")
lv.set_config("text-visible", "false")
lv.load_layout(gds, 0)
if os.path.exists(lyp):
    lv.load_layer_props(lyp)
lv.max_hier()

# hide fill/decap clutter layers that wash out the picture (keep routing + cells)
hide = ("areaid", "pr.boundary", "boundary")
it = lv.begin_layers()
while not it.at_end():
    lp = it.current()
    if any(h in (lp.name or "").lower() for h in hide):
        lp.visible = False
        lv.set_layer_properties(it, lp)
    it.next()

top = lv.active_cellview().cell
bb = top.dbbox()
lv.zoom_box(bb.enlarged(2, 2))
lv.save_image(out + "_full.png", 2000, int(2000 * bb.height() / bb.width()))

c = bb.center()
lv.zoom_box(pya.DBox(c.x - 20, c.y - 20, c.x + 20, c.y + 20))
lv.save_image(out + "_zoom.png", 1600, 1600)
print("rendered", out, "bbox", bb)
