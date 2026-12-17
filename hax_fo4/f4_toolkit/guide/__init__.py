"""The F4 Toolkit guide window: every guide in one window with tabs, contents and search across all of them.

    from f4_toolkit import guide
    guide.show()                          # open, or bring forward, at the last tab and section
    guide.show(topic="space switcher")    # open at a section: a topic, tool id, tab#anchor, heading or search words
    guide.help_button(parent, "twist")    # a small "?" button that opens the guide there

The Markdown files stay the only source of the text. guides.json lists them, tab by tab. They are read each time the
window opens (and on Reload) from the first of these places that has them, the newest copy when several do:

  1. the folder in the environment variable F4_GUIDE_DOCS (for tests and for writers previewing a change)
  2. the installed toolkit: f4_toolkit\\docs\\<file name>, then f4_toolkit\\<file name>
  3. the project the toolkit runs from: <project>\\<file> (the toolkit is <project>\\hax_fo4\\f4_toolkit)
  4. the rig folder: the setting rig_folder of maya_fo4.user_paths (FO4RIG_ROOT, the installer's
     fo4_install_settings.json, or the release layout), then <rig folder>\\<file>

Importing this module needs no Qt and no Maya: load_library() and find_topic() run under any Python 3, so the tests
check every guide without Maya. show() and help_button() import the Qt window when called.
"""
import json
import os
import re

from . import markdown_html as md
from . import search as _search

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLKIT_DIR = os.path.dirname(HERE)
MANIFEST = os.path.join(HERE, "guides.json")
STATE_KEY = "guide_viewer"          # the guide's entry in the toolkit settings file (settings.json)


# --------------------------------------------------------------------------- manifest and files

def manifest():
    with open(MANIFEST, "r", encoding="utf-8") as fh:
        return json.load(fh)


def guide_files():
    """Every file the guide shows, as written in guides.json (paths from the project folder, forward slashes)."""
    return [f for tab in manifest()["tabs"] for f in tab["files"]]


def user_paths():
    """maya_fo4.user_paths, or None when the package cannot be imported (the guide then works without it)."""
    try:
        from .. import common
        return common.maya_fo4("user_paths")
    except Exception:
        pass
    try:
        from maya_fo4 import user_paths as up
        return up
    except Exception:
        pass
    project_pkg = os.path.join(os.path.dirname(TOOLKIT_DIR), "maya_fo4")
    if os.path.isfile(os.path.join(project_pkg, "user_paths.py")):
        import importlib.util
        spec = importlib.util.spec_from_file_location("f4_guide_user_paths", os.path.join(project_pkg, "user_paths.py"))
        try:
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        except Exception:
            return None
    return None


def rig_folder():
    up = user_paths()
    if up is not None:
        try:
            v = up.location("rig_folder")
            if v:
                return v
        except Exception:
            pass
    return os.environ.get("FO4RIG_ROOT", "").strip()


def find_image(target, doc_path=None):
    """Absolute path of a guide picture, or None. Looked for beside the guide file first (a path relative to it),
    then by name in the shared images folders: <toolkit>\\docs\\images when installed, hax_fo4\\docs\\images in the
    project. Web addresses are not loaded."""
    target = (target or "").strip()
    if not target or re.match(r"[a-z]+://", target, re.I):
        return None
    native = target.replace("/", os.sep)
    places = []
    if doc_path:
        places.append(os.path.join(os.path.dirname(doc_path), native))
    name = os.path.basename(native)
    places.append(os.path.join(TOOLKIT_DIR, "docs", "images", name))
    places.append(os.path.join(os.path.dirname(TOOLKIT_DIR), "docs", "images", name))
    for p in places:
        if os.path.isfile(p):
            return os.path.abspath(p)
    return None


def candidates(rel):
    """Places a guide file may be, in order (they may not exist)."""
    name = os.path.basename(rel)
    native = rel.replace("/", os.sep)
    out = []
    env = os.environ.get("F4_GUIDE_DOCS", "").strip()
    if env:
        out.append(os.path.join(env, name))
    out.append(os.path.join(TOOLKIT_DIR, "docs", name))
    out.append(os.path.join(TOOLKIT_DIR, name))
    out.append(os.path.join(os.path.dirname(os.path.dirname(TOOLKIT_DIR)), native))
    rig = rig_folder()
    if rig:
        out.append(os.path.join(rig, native))
    seen, unique = set(), []
    for p in out:
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            unique.append(os.path.abspath(p))
    return unique


def resolve(rel):
    """(path, places looked in): the newest existing copy of a guide file, or (None, places) when there is none.
    A copy in F4_GUIDE_DOCS always wins."""
    places = candidates(rel)
    found = [p for p in places if os.path.isfile(p)]
    if not found:
        return None, places
    env = os.environ.get("F4_GUIDE_DOCS", "").strip()
    if env and os.path.normcase(os.path.dirname(found[0])) == os.path.normcase(os.path.abspath(env)):
        return found[0], places
    best = found[0]
    for p in found[1:]:
        try:
            if os.path.getmtime(p) > os.path.getmtime(best) + 1:
                best = p
        except OSError:
            pass
    return best, places


# --------------------------------------------------------------------------- the library: every tab parsed

class Part(object):
    """One Markdown file of a tab."""

    def __init__(self, rel, index):
        self.rel = rel
        self.index = index
        self.path = None
        self.places = []
        self.parsed = None
        self.error = None
        self.mtime = None

    @property
    def missing(self):
        return self.parsed is None


class Tab(object):
    def __init__(self, tab_id, title, order):
        self.id = tab_id
        self.title = title
        self.order = order
        self.parts = []

    @property
    def headings(self):
        return [h for part in self.parts if part.parsed for h in part.parsed.headings]

    def part_of_file(self, name):
        for part in self.parts:
            if os.path.basename(part.rel).lower() == name.lower():
                return part
        return None


class Library(object):
    """Every guide read and parsed, with the search index and the link lookups render needs."""

    def __init__(self):
        self.tabs = []
        self.topics = {}
        self.index = _search.Index()
        self._file_tab = {}
        self._heading_keys = {}

    def tab(self, tab_id):
        for t in self.tabs:
            if t.id == tab_id:
                return t
        return None

    # lookups for markdown_html.LinkContext
    def guide_for_file(self, name):
        return self._file_tab.get(os.path.basename(name).lower())

    def anchor_for(self, tab_id, slug):
        tab = self.tab(tab_id)
        if tab is None:
            return None
        for part in tab.parts:
            if part.parsed:
                a = part.parsed.anchor_for_slug(slug)
                if a:
                    return a
        return None

    def heading_anchor(self, tab_id, key):
        return self._heading_keys.get(tab_id, {}).get(key)

    def link_context(self, tab_id):
        tab = self.tab(tab_id)

        def image_path(target, part):
            return find_image(target, tab.parts[part].path if tab is not None and 0 <= part < len(tab.parts) else None)
        return md.LinkContext(tab_id, self.guide_for_file, self.anchor_for, self.heading_anchor, image_path)

    def render(self, tab_id):
        """(html, links) of a tab. A missing file shows what was looked for instead of its text."""
        tab = self.tab(tab_id)
        ctx = self.link_context(tab_id)
        pieces = []
        for part in tab.parts:
            if part.parsed is None:
                pieces.append(missing_html(part))
            else:
                pieces.append(md.render(part.parsed, ctx, part=part.index))
        return "\n".join(pieces), ctx.links

    def code_block(self, tab_id, part_index, n):
        tab = self.tab(tab_id)
        try:
            return tab.parts[part_index].parsed.code_blocks[n]
        except (AttributeError, IndexError, TypeError):
            return None

    def missing(self):
        return [part for t in self.tabs for part in t.parts if part.missing]


def missing_html(part):
    name = os.path.basename(part.rel)
    looked = "".join("<li><code>%s</code></li>" % md.esc(p) for p in part.places)
    why = (" It could not be read: %s." % md.esc(part.error)) if part.error else ""
    return ('<p class="h2">%s was not found</p><p class="missing">This guide file is not in the installed toolkit or the '
            'project.%s Run the installer again, or set the rig folder in the toolkit\'s Locations dialog. These places '
            'were looked in:</p><ul>%s</ul>' % (md.esc(name), why, looked))


def load_library():
    """Read every guide file in guides.json, parse it, and build the search index. Never raises for a missing file."""
    man = manifest()
    lib = Library()
    lib.topics = dict((k.lower(), v) for k, v in (man.get("topics") or {}).items())
    for order, entry in enumerate(man["tabs"]):
        tab = Tab(entry["id"], entry["title"], order)
        used = set()
        for k, rel in enumerate(entry["files"]):
            part = Part(rel, k)
            part.path, part.places = resolve(rel)
            if part.path:
                try:
                    with open(part.path, "r", encoding="utf-8-sig") as fh:
                        text = fh.read()
                    part.mtime = os.path.getmtime(part.path)
                    part.parsed = md.parse(text, used, source=part.path)
                except (OSError, UnicodeDecodeError) as e:
                    part.error = str(e)
                    part.parsed = None
            tab.parts.append(part)
            lib._file_tab[os.path.basename(rel).lower()] = tab.id
        lib.tabs.append(tab)
        keys = {}
        for h in tab.headings:
            keys.setdefault(md.heading_key(h.title), h.anchor)
        lib._heading_keys[tab.id] = keys
        for part in tab.parts:
            if part.parsed:
                lib.index.add(tab.id, tab.title, order, part.parsed.sections, float(entry.get("search_weight", 1.0)))
    return lib


# --------------------------------------------------------------------------- topics

def _norm_topic(text):
    return re.sub(r"[\s_\-]+", " ", (text or "").strip().lower()).strip()


def find_topic(lib, topic):
    """Where a topic opens: (tab id, anchor, words to mark or None), or None when nothing matches.

    Tried in order: a key of guides.json "topics" (tool ids such as space_switcher, and keywords), "tab#anchor" or
    "#anchor", a tab id or title, an anchor in any tab, a heading title (a trailing "(rig 1.4.0)" part ignored), and
    last a search, whose words are then marked in the text."""
    if not topic:
        return None
    raw = str(topic).strip()
    key = _norm_topic(raw)
    for k, v in lib.topics.items():
        if _norm_topic(k) == key:
            tab_id, _s, anchor = v.partition("#")
            return tab_id, anchor, None
    if "#" in raw:
        tab_id, _s, anchor = raw.partition("#")
        tab_id = tab_id.strip()
        anchor = anchor.strip()
        tabs = [lib.tab(tab_id)] if tab_id else lib.tabs
        for t in tabs:
            if t is not None and (not anchor or any(h.anchor == anchor for h in t.headings)):
                return t.id, anchor, None
    for t in lib.tabs:
        if key in (_norm_topic(t.id), _norm_topic(t.title)):
            return t.id, "", None
    slug = md.slugify(raw)
    for t in lib.tabs:
        for h in t.headings:
            if h.anchor == slug:
                return t.id, h.anchor, None
    hk = md.heading_key(raw)
    for t in lib.tabs:
        for h in t.headings:
            if md.heading_key(h.title) == hk:
                return t.id, h.anchor, None
    results = lib.index.search(raw)
    if results:
        e = results[0].entry
        return e.guide_id, e.anchor, raw
    return None


# --------------------------------------------------------------------------- per-user state (settings.json)

def load_state():
    up = user_paths()
    if up is None:
        return {}
    try:
        v = up.load_settings().get(STATE_KEY)
        return dict(v) if isinstance(v, dict) else {}
    except Exception:
        return {}


def save_state(**values):
    """Merge values into the guide's entry of the toolkit settings file. Returns False when it could not be written."""
    up = user_paths()
    if up is None:
        return False
    try:
        data = up.load_settings()
        state = dict(data.get(STATE_KEY) or {})
        state.update(values)
        data[STATE_KEY] = state
        up.save_settings(data)
        return True
    except Exception as e:
        print("[F4 Toolkit] the guide could not save its state: %s" % e)
        return False


# --------------------------------------------------------------------------- the window

def show(topic=None):
    """Open the guide window (or bring it forward) and go to topic when given. Returns the window."""
    from . import viewer
    return viewer.show(topic)


def help_button(parent, topic, text="?"):
    """A small button that opens the guide at topic (a string, or a function that returns one when clicked)."""
    from . import viewer
    return viewer.help_button(parent, topic, text)


def window():
    """The open guide window, or None."""
    try:
        from . import viewer
        return viewer.instance()
    except Exception:
        return None
