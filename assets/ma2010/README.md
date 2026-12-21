# Yaskawa Motoman MA2010

The seven GLB files are conversions of the
[ROS-Industrial visual meshes](https://github.com/ros-industrial/motoman/tree/846fbbc57c60223f12bf4795ea6404982d57709e/motoman_ma2010_support/meshes/ma2010/visual).
The source package credits Thomas Lehmann and lists BSD-3-Clause in its
[manifest](https://github.com/ros-industrial/motoman/blob/846fbbc57c60223f12bf4795ea6404982d57709e/motoman_ma2010_support/package.xml).

The [original Xacro](https://github.com/ros-industrial/motoman/blob/846fbbc57c60223f12bf4795ea6404982d57709e/motoman_ma2010_support/urdf/ma2010_macro.xacro)
supplies the joint origins, axes, position and velocity limits and the
`tool0` offset. See [robot.js](../../arc-welding/robot.js). The torch, riser
and acceleration and jerk limits are demo values.

To regenerate the files from the STL files in the visual folder:

```sh
pip install trimesh scipy
python scripts/convert_assets.py ma2010 /path/to/visual assets/ma2010
```

The STL files have no colors. The conversion paints the links a muted
Yaskawa blue and the flange dark, and smooths normals below 30°.
