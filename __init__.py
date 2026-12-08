# SPDX-License-Identifier: GPL-3.0-or-later
# Autonomic: involuntary life (breathing, gaze, saccades, blinks, micro-expressions, weight shifts, fidgets),
# baked as a non-destructive additive NLA layer.
import bpy
from . import props, ops, ui

_classes = props.classes + ops.classes + ui.classes


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.Armature.autonomic = bpy.props.PointerProperty(type=props.AUTONOMIC_Settings)


def unregister():
    del bpy.types.Armature.autonomic
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
