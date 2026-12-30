# Analysis

FreeCAD workbench with its own material library and mass property analysis (mass, volume,
center of gravity, moments of inertia) for bodies, Part objects, parts and assemblies.
It does not use FreeCAD's built-in material system.

## Tools

### Assign material
Select one or more bodies, Part objects, App::Parts or assemblies, press **Assign material**
and pick a material (double-click it or press **Assign**). The object gets:

- `AnalysisMaterial` (group *Analysis Material*): a drop-down of all library materials. Pick
  another one to change the material, or **Browse library…** to open the library.
- `Analysis Mechanical` / `Analysis Thermal` / `Analysis Electrical`: the material values
  (density, Young's modulus, yield strength, thermal expansion, ...), read-only. Values the
  material does not define are hidden.

The values are copied into the document, so it keeps working on a computer without your
library. When you edit a material in the library, open documents using it are updated.

A material on an App::Part or assembly applies to every component inside it that has no
material of its own.

### Mass override
For parts whose real mass differs from density × volume, mainly 3D prints with infill,
select the body (or Part object, or a link to one) and press **Mass override**. Enter the
mass you weighed or the slicer reported (`125 g`, `0.4 kg`; a plain number is grams). The
dialog shows the material mass for comparison. **Remove override** deletes it again.

The object gets `UseMassOverride` and `MassOverride` (group *Analysis Mass Override*), which
you can also edit in the property editor; existing results update immediately. With the
override active:

- `Mass` is the override, and assemblies use it for this part;
- the center of gravity and the inertia distribution still come from the geometry, scaled to
  the real mass (as if the mass were spread evenly through the part, which is a good
  approximation for even infill);
- the part needs no material: the default material is not assigned to it.

A link can carry its own override, which then applies to that instance only. The report shows
the override and how it compares to the material mass.

### Material library
Create, edit, duplicate and remove materials, set the **default material** (bold), and
import or export the library as JSON. The library is stored in
`~/.local/share/FreeCAD/v1-1/Analysis/materials.json` and survives workbench updates.
The built-in values are typical handbook values: check them against your supplier's data.
Printed plastic parts weigh less than solid material, depending on their infill.

### Mass properties
Select bodies, Part objects, App::Parts or assemblies and press **Mass properties**. The
results are added to each selected object and shown in a report, which you can copy:

- `Analysis Mass Properties`: `Mass`, `Volume`, `SurfaceArea`, `CenterOfGravity` and
  `ComponentCount` (assemblies only)
- `Analysis Inertia`: `Ixx`, `Iyy`, `Izz` (about axes through the CoG, parallel to the global
  axes), the products `Ixy`, `Ixz`, `Iyz` (∫xy dm etc.), the principal moments `I1 ≤ I2 ≤ I3`
  with `PrincipalAxis1..3`, and `InertiaUnit`

All positions and axes are in global (document) coordinates.

For an assembly (Assembly workbench, App::Part, group, link, link array), every solid
component is found the way the tree shows it, with links followed and placed. Objects used
by another feature (the base and tool of a Cut, a body's base feature) are not counted twice,
and sketches and datums are ignored. Each component's material comes from:

1. its own material (or that of the link pointing to it),
2. else the nearest App::Part / assembly it belongs to,
3. else the part / assembly it is used in,
4. else the **default material**, which is then assigned to it permanently (not when the
   component has a mass override).

The report lists each component with its material, where the material came from, its mass,
share of the total and CoG. The components get their own mass properties too, unless that is
turned off in the preferences.

Results are not updated automatically when the geometry changes. Run the tool again, or use
**Update all**. Changing an object's material does update its existing results.

### Toggle CoG marker
Shows or hides a marker at the center of gravity of the selected objects, or of all analysed
objects when nothing is selected. It is calculated first if needed. Markers are not saved.

### Update all
Recalculates every object in the active document that has mass properties.

### Remove analysis data
Removes the material, mass override and mass property properties from the selected objects.

## Preferences
**Edit → Preferences → Analysis**: inertia unit (kg·m², kg·mm², g·mm², g·cm², lb·in²), whether
hidden components count in assemblies, whether components get their own results, and whether
the report is shown.

## Scripting
```python
from AnalysisWB import materials, objects, massprops
objects.apply_material(body, materials.find("Aluminium 6061-T6"))
body.AnalysisMaterial = "Structural steel S235"      # same as the drop-down
result = massprops.compute(assembly)                  # writes the properties too
result.props.mass, result.props.cog, result.props.tensor   # kg, mm, kg·mm²
```

## Adding material properties
Add a row to `PROPERTIES` in `AnalysisWB/materials.py` (key, label, group, unit, FreeCAD
property type, FreeCAD unit). It then shows up in the library, the JSON file and on the
objects. A new group (e.g. `"Optical"`) becomes a new `Analysis Optical` property group.
