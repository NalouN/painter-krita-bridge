"""Boutons « Matériau Paintover » et « Roughness depuis la Base Color » : calques calculés par Painter avec les fichiers
Substance du dossier ``materials``. Ils se règlent dans la fenêtre Properties de Painter, sans Krita ni numpy."""
import os

import substance_painter as sp

from . import uv_paintover
from .texts import tr
from .uv_paintover import METADATA_CONTEXT, BridgeError

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "materials")
PAINTOVER_NAME = "Paintover"
ROUGHNESS_NAME = "Roughness from Base Color"
PAINTOVER_CHANNELS = ("BaseColor", "Roughness", "Metallic", "Height")
PAINTOVER_MAPS = ("AO", "Curvature", "Position", "WorldSpaceNormal")  # maps bakées lues par le matériau


def _active_stack(*channels):
    """Pile active, après avoir vérifié qu'on peut la modifier et qu'elle a ces canaux."""
    if not sp.project.is_open():
        raise BridgeError(tr("No project is open."))
    if uv_paintover._project_locked() or sp.project.is_busy() or not sp.project.is_in_edition_state():
        raise BridgeError(tr("Painter is busy. Try again in a moment."))
    stack = sp.textureset.get_active_stack()
    for name in channels:
        if not stack.has_channel(getattr(sp.textureset.ChannelType, name)):
            raise BridgeError(tr("Texture set '{}' has no {} channel.").format(
                uv_paintover._stack_root_path(stack)[1], uv_paintover.CHANNELS[name].label))
    return stack


def _import(file_name, usage, name):
    """Ajoute un fichier Substance au projet. Painter réutilise celui qui y est déjà s'il est identique."""
    path = os.path.join(FOLDER, file_name)
    if not os.path.isfile(path):
        raise BridgeError(tr("A file of the plugin is missing: {}. Close Painter and Krita, then run Install.bat "
                             "again.").format(file_name))
    resource = sp.resource.import_project_resource(path, usage, name, "krita_bridge")
    return (resource.children() or [resource])[0].identifier()  # le graphe, pas le fichier


def _import_filter():
    return _import("basecolor_to_roughness.sbsar", sp.resource.Usage.FILTER, "Base Color to Roughness")


def _insert_filter(layer, resource):
    effect = sp.layerstack.insert_filter_effect(
        sp.layerstack.InsertPosition.inside_node(layer, sp.layerstack.NodeStack.Content), resource)
    effect.active_channels = {sp.textureset.ChannelType.Roughness}
    return effect


def add_paintover():
    """Pose le matériau sous les calques du plugin et le sélectionne. Renvoie (état, avertissement)."""
    stack = _active_stack("BaseColor")
    texture_set, root_path = uv_paintover._stack_root_path(stack)
    material = _import("paintover.sbsar", sp.resource.Usage.BASE_MATERIAL, "Paintover")
    channels = {getattr(sp.textureset.ChannelType, name) for name in PAINTOVER_CHANNELS}
    with sp.layerstack.ScopedModification(PAINTOVER_NAME):
        layer = sp.layerstack.insert_fill(uv_paintover.below_all_plugin_layers(stack))
        layer.set_name(PAINTOVER_NAME)
        layer.active_channels = {channel for channel in channels if stack.has_channel(channel)}
        layer.set_material_source(material)
    sp.layerstack.set_selected_nodes([layer])
    missing = [name for name in PAINTOVER_MAPS
               if texture_set.get_mesh_map_resource(getattr(sp.textureset.MeshMapUsage, name)) is None]
    warning = tr("Missing baked maps: {}. Bake them in Painter for a better result.").format(
        ", ".join(missing)) if missing else ""
    return tr("Paintover added to '{}': choose a preset in Properties").format(root_path), warning


def add_roughness():
    """Pose le filtre, ou sélectionne celui qui existe déjà. Renvoie (état, avertissement).

    Le filtre lit la Base Color des calques en dessous et n'écrit que la Roughness : il suit donc la peinture."""
    stack = _active_stack("BaseColor", "Roughness")
    root_path = uv_paintover._stack_root_path(stack)[1]
    layer = uv_paintover.generated_layer(stack, "generated_roughness")
    if layer is None:
        color, roughness = sp.textureset.ChannelType.BaseColor, sp.textureset.ChannelType.Roughness
        resource = _import_filter()
        with sp.layerstack.ScopedModification(ROUGHNESS_NAME):
            layer = sp.layerstack.insert_paint(uv_paintover.above_base_color(stack))
            layer.set_name(ROUGHNESS_NAME)
            for channel in (color, roughness):  # sinon le filtre ne voit que ce calque, vide
                layer.set_blending_mode(sp.layerstack.BlendingMode.Passthrough, channel)
            effect = _insert_filter(layer, resource)
        metadata = sp.project.Metadata(METADATA_CONTEXT)
        known = metadata.get("generated_roughness") or {}
        known[str(int(layer.uid()))] = int(layer.uid())  # pas le nom du texture set : il peut changer
        metadata.set("generated_roughness", known)
    else:
        effect = next((node for node in layer.content_effects()
                       if isinstance(node, sp.layerstack.FilterEffectNode)), None)
        if effect is None:  # retiré du calque à la main
            resource = _import_filter()
            with sp.layerstack.ScopedModification(ROUGHNESS_NAME):
                effect = _insert_filter(layer, resource)
    # Le filtre plutôt que son calque : ce sont ses réglages que Properties doit montrer.
    sp.layerstack.set_selected_nodes([effect])
    warning = tr("This filter hides the Roughness you painted in Krita. In the layer stack, move your Krita Roughness "
                 "folder above it.") if uv_paintover.roughness_paint_below(layer) else ""
    return tr("Roughness ready for '{}': adjust it in Properties").format(root_path), warning
