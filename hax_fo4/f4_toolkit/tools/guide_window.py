"""The Guide: every guide of the toolkit in one window, with contents and search across all of them."""

TOOL = {
    "name": "Guide",
    "category": "Help",
    "tooltip": "Read and search the guides: toolkit, rig, exporter, weapons, mocap, power armor and install.",
    "order": 10,
}


def launch():
    from .. import guide
    guide.show()
