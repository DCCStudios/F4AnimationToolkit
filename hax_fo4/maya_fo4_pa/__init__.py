"""Power armor tools for Maya and plain Python: retargeting human animation to the power armor
skeleton (retarget), applying it to the PA rig (rig_apply), validation against vanilla pairs
(validate) and a small PySide6 dialog (retarget_ui).

The core (skeletons, retarget, validate) imports no Maya module. It needs fo4hkx beside it (the
installed hax_exporter_data\\fo4 folder, or hax_fo4 of the project, must be importable) and the
skeleton data in data\\; no game file and nothing from the rig's tools folder.
"""
