"""The tool registry. Every .py file in the tools folder is one tool.

A tool module declares a dict named TOOL and one of two functions:

    TOOL = {
        "name": "My tool",              # shown on the button
        "category": "Animation",        # the section it appears under
        "tooltip": "One line that says what it does.",
        "order": 50,                    # optional, lower comes first inside the category
        "icon": "my_tool.png",          # optional, a file in the tools folder or a Maya icon name
    }

    def create_widget(parent):          # a panel shown inside the toolkit window
        return SomeQWidget(parent)

    def launch():                       # or: open the tool's own window
        ...

Files whose name starts with an underscore are skipped. A module that fails to import, or
that has no usable TOOL, becomes a "broken" entry: the toolkit still opens, shows the tool
greyed out and puts the reason in its tooltip and in the script editor.
"""
import importlib
import os
import sys
import traceback

TOOLS_PACKAGE = __name__.rsplit(".", 1)[0] + ".tools"
CATEGORY_ORDER = ["Animation", "Rig", "Export", "Files"]


class ToolSpec(object):
    def __init__(self, tool_id):
        self.id = tool_id
        self.name = tool_id
        self.category = "Other"
        self.tooltip = ""
        self.order = 100
        self.icon = None
        self.create_widget = None
        self.launch = None
        self.error = None           # text of the import problem, or None
        self.module = None

    @property
    def broken(self):
        return self.error is not None


def tools_folder():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools")


def discover(extra_folders=None):
    """Import every tool module and return the specs, sorted by category and order.

    extra_folders lists more folders with tool files (the F4_TOOLKIT_EXTRA_TOOLS environment
    variable adds to it, separated by the path separator). Those files are loaded by path.
    """
    specs = []
    folder = tools_folder()
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith(".py") or filename.startswith("_"):
            continue
        tool_id = filename[:-3]
        specs.append(_load(tool_id, lambda tid=tool_id: importlib.import_module("%s.%s" % (TOOLS_PACKAGE, tid))))
    extra = list(extra_folders or []) + [p for p in os.environ.get("F4_TOOLKIT_EXTRA_TOOLS", "").split(os.pathsep) if p]
    for extra_folder in extra:
        if not os.path.isdir(extra_folder):
            continue
        for filename in sorted(os.listdir(extra_folder)):
            if filename.endswith(".py") and not filename.startswith("_"):
                path = os.path.join(extra_folder, filename)
                specs.append(_load(filename[:-3], lambda p=path: _import_path(p)))
    specs.sort(key=lambda s: (CATEGORY_ORDER.index(s.category) if s.category in CATEGORY_ORDER else len(CATEGORY_ORDER),
                              s.category, s.order, s.name))
    return specs


def _import_path(path):
    import importlib.util
    name = "f4_toolkit_extra_" + os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load(tool_id, importer):
    spec = ToolSpec(tool_id)
    try:
        module = importer()
        info = getattr(module, "TOOL", None)
        if not isinstance(info, dict) or not info.get("name"):
            raise ValueError("the module has no TOOL dict with a name")
        spec.module = module
        spec.name = str(info["name"])
        spec.category = str(info.get("category") or "Other")
        spec.tooltip = str(info.get("tooltip") or "")
        spec.order = int(info.get("order", 100))
        spec.icon = info.get("icon")
        spec.create_widget = getattr(module, "create_widget", None)
        spec.launch = getattr(module, "launch", None)
        if not callable(spec.create_widget) and not callable(spec.launch):
            raise ValueError("the module has neither create_widget(parent) nor launch()")
    except Exception as e:
        spec.error = "%s: %s" % (type(e).__name__, e)
        print("[F4 Toolkit] Tool '%s' is broken and was left out:\n%s" % (tool_id, traceback.format_exc()))
    return spec
