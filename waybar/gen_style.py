import os
import sys

# Hack to access config
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import config
from mako.template import Template


def lc_args(parser=None):
    """Added for lc (`cd lc && make configs`): `--out FILE` writes there instead of ./build/, and the
    CFG_* environment variables set by lc are available. Without --out nothing changes."""
    import argparse
    parser = parser or argparse.ArgumentParser(description="Render config template")
    parser.add_argument('--out', help="write the rendered file here (used by lc); default ./build/")
    return parser.parse_args()


def write_output(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def cfg_flag(name, default=True):
    """CFG_<NAME> from lc: false/0/no/off -> False; unset -> default."""
    value = os.environ.get("CFG_" + name.upper())
    if value is None or value == "":
        return default
    return value.strip().lower() not in ("false", "0", "no", "off")


TEMPLATE_PATH = "./style.template.css"
OUTPUT_PATH = "./build/style.css"

# keys cannot have hyphen(-) in them.
template_vars = {
    "bg_color": config.colors["gr3"].to_hex(),
    "fg_color": config.colors["brwhite"].to_hex(),
    "gr0": config.colors["gr0"].to_hex(),
    "gr1": config.colors["gr1"].to_hex(),
    "gr2": config.colors["gr2"].to_hex(),
    "gr3": config.colors["gr3"].to_hex(),
    "gr4": config.colors["gr4"].to_hex(),
    "gr5": config.colors["gr5"].to_hex(),
    "gr6": config.colors["gr6"].to_hex(),
    "gr7": config.colors["gr7"].to_hex(),
    "white": config.colors["white"].to_hex(),
}

args = lc_args()
if args.out:
    OUTPUT_PATH = args.out

css_template = Template(filename=TEMPLATE_PATH)
rendered_css = css_template.render(**template_vars)

write_output(OUTPUT_PATH, rendered_css)

