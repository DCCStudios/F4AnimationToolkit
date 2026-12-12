"""Run a block in DG evaluation with cached playback off, then put the user's settings back.

The rig audit (docs/audits/A3_rig_audit.md) found that in serial evaluation, and on the
first frame after a mode switch in parallel, the game bones at the end of the hand chain
(WEAPON, weapon parts, AnimObjectL and R, Pipboy) can evaluate wrong when arm and weapon
move together. The importer bake, the space switcher, the FK/IK match and the weapon tools
run inside this guard.

Cached playback is switched off through its evaluator (cmds.evaluator, name "cache"), which
is what the time slider's cache button toggles; the cachedPlaybackEnable option variable is
only the preference and is switched with it. __exit__ puts back exactly what __enter__ found:
the evaluation manager mode, the cache evaluator's state and the option variable (also its
absence), also when the block raises.

Stale values after the switch (audit A8, D10). Leaving serial or parallel evaluation does not
mark the nodes the evaluation manager computed as dirty for the DG. The first frame read in
DG could then return a pose left over from the manager: on the A8 reproduction the sampler
read WeaponExtra2 0.69 units away from the scene saved and reopened, while a later read was
right, and the export guard refused the clip. So when the mode was not already DG, every plug
is marked dirty (dgdirty -a) after the switch, and again before the manager takes over at the
end, so neither side starts from the other's cached values.

    from maya_fo4.evalguard import dg_evaluation
    with dg_evaluation():
        ...
"""
import maya.cmds as cmds


class dg_evaluation(object):
    def __enter__(self):
        self.mode = None
        self.cache_evaluator = None
        self.cache_pref = None
        self.cache_pref_existed = False
        try:
            self.mode = (cmds.evaluationManager(query=True, mode=True) or ["off"])[0]
        except Exception:
            self.mode = None
        try:
            self.cache_evaluator = bool(cmds.evaluator(name="cache", query=True, enable=True))
            if self.cache_evaluator:
                cmds.evaluator(name="cache", enable=False)
        except Exception:
            self.cache_evaluator = None
        try:
            self.cache_pref_existed = bool(cmds.optionVar(exists="cachedPlaybackEnable"))
            if self.cache_pref_existed:
                self.cache_pref = cmds.optionVar(query="cachedPlaybackEnable")
                if self.cache_pref:
                    cmds.optionVar(intValue=("cachedPlaybackEnable", 0))
        except Exception:
            self.cache_pref = None
        try:
            if self.mode and self.mode != "off":
                cmds.evaluationManager(mode="off")
                cmds.dgdirty(allPlugs=True)
            elif self.cache_evaluator:
                cmds.dgdirty(allPlugs=True)
        except Exception:
            pass
        return self

    def __exit__(self, *exc):
        try:
            if self.mode and self.mode != "off":
                cmds.dgdirty(allPlugs=True)
                cmds.evaluationManager(mode=self.mode)
        except Exception:
            pass
        try:
            if self.cache_pref_existed and self.cache_pref is not None:
                cmds.optionVar(intValue=("cachedPlaybackEnable", int(self.cache_pref)))
        except Exception:
            pass
        try:
            if self.cache_evaluator:
                cmds.evaluator(name="cache", enable=True)
        except Exception:
            pass
        return False


def state():
    """(evaluation manager mode, cache evaluator on, cachedPlaybackEnable option or None) for tests."""
    try:
        mode = (cmds.evaluationManager(query=True, mode=True) or ["off"])[0]
    except Exception:
        mode = None
    try:
        cache = bool(cmds.evaluator(name="cache", query=True, enable=True))
    except Exception:
        cache = None
    pref = cmds.optionVar(query="cachedPlaybackEnable") if cmds.optionVar(exists="cachedPlaybackEnable") else None
    return mode, cache, pref
