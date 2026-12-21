"""Production design kit. Put the repository's collections directory on sys.path."""
from .architecture import (Bounds, BuildingSpec, FacadeLayout, Instance, Plane,
                           build_facade_blender, generate_facade_layout)
from .dressing import (ColorScript, PropCluster, aged_stucco_grime, clark_evans,
                       evaluate_color_script, layout_konbini_shelves, scatter_lived_in,
                       steamed_rain_glass, wet_asphalt_puddle)
