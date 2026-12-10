# klayout -z -r render_layout.py : PNG renderings of the op-amp GDS
import os
import pya

PROJ = "/foss/designs/sky130_fc_opamp"
gds = f"{PROJ}/layout/fc_opamp.gds"
lyp = None
for cand in ("/foss/pdks/sky130A/libs.tech/klayout/tech/sky130A.lyp",
             "/foss/pdks/sky130A/libs.tech/klayout/sky130A.lyp"):
    if os.path.exists(cand):
        lyp = cand
        break

lv = pya.LayoutView()
lv.load_layout(gds, True)
if lyp:
    lv.load_layer_props(lyp)
lv.set_config("background-color", "#ffffff")
lv.set_config("grid-visible", "false")
lv.set_config("text-visible", "true")
lv.max_hier()
lv.zoom_fit()
os.makedirs(f"{PROJ}/report/figs", exist_ok=True)
lv.save_image(f"{PROJ}/report/figs/layout_full.png", 2400, 2000)

# metal-only view: hide everything below metal1 to show routing
it = lv.begin_layers()
while not it.at_end():
    lp = it.current()
    name = (lp.source or "") + " " + (lp.name or "")
    keep = any(k in name for k in ("met3", "met4", "via3", "via2", "68/", "69/", "70/", "71/", "met2"))
    lp.visible = keep
    lv.set_layer_properties(it, lp)
    it.next()
lv.save_image(f"{PROJ}/report/figs/layout_routing.png", 2400, 2000)
print("lyp:", lyp)
