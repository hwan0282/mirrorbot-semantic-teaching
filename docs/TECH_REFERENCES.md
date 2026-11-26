# Technology references

- PyBullet official quickstart: https://github.com/bulletphysics/bullet3/blob/master/docs/pybullet_quickstart_guide/PyBulletQuickstartGuide.md.html
- MediaPipe Hand Landmarker (Python): https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker/python
- RDK Model Zoo: https://github.com/D-Robotics/rdk_model_zoo

MediaPipe Tasks requires a suitable `.task` model asset. Verify its official provenance/license and do not commit weights without permission.
PyBullet's `franka_panda/panda.urdf` sample is loaded through `pybullet_data` in `sim/scene.py`. Verify asset availability and actual link/joint indices locally; do not infer control indices from filenames.
