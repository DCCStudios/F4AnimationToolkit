"""Mocap onto the FO4 rigs through AdvancedSkeleton's own MoCap Matcher.

    presets     mapping presets (UE5, UE4, Mixamo, _JNT layout, user saved) in the matcher's terms
    fbxsource   FBX import into its own namespace and group, frame rate and skeleton detection
    calibrate   reference pose on frame -1 aligned to the rig's build pose, scale and start placement
    matcher     drives the matcher window: mapping, connect, bake, disconnect, twist wrap fix
    rootmotion  travel onto RootMotion_M (the track the exporter extracts root motion from)
    cleanup     foot contact lock, floor fix, loop, trim and offset, key reduction
    metrics     source against result: bone directions, end effectors, slide, floor, limits, flips

The guide is hax_fo4/docs/F4_Toolkit_Mocap.md.
"""
