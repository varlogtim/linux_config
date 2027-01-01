import os
import sys
import argparse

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


TEMPLATE_PATH = "./template.config"
OUTPUT_PATH = "./build/config"

parser = argparse.ArgumentParser(description="Render config template")
parser.add_argument(
    '--screenshot-dir',
    default=os.environ.get("CFG_SCREENSHOT_DIR", os.path.expanduser("~/screenshots")),  # lc passes no arguments
    help="Path to the screenshot directory (will be passed to template as 'screenshot_dir')"
)

args = lc_args(parser)
if args.out:
    OUTPUT_PATH = args.out

# keys cannot have hyphen(-) in them.
template_vars = {
    "bg_color": config.colors["gr3"],
    "screenshot_dir": args.screenshot_dir,
    "juggler": cfg_flag("juggler"),  # lc: [config] juggler = false leaves the juggler include out
    # lc: [config] output_name / output_mode / scale / adaptive_sync in lc/hosts/<hostname>.toml.
    # Unset -> the old hardcoded desktop monitor (DP-1, 4K@60, adaptive sync on, no scale line).
    "output_name": os.environ.get("CFG_OUTPUT_NAME") or "DP-1",
    "output_mode": os.environ.get("CFG_OUTPUT_MODE") or "3840x2160@60Hz",
    "output_scale": os.environ.get("CFG_SCALE") or "",
    "adaptive_sync": cfg_flag("adaptive_sync"),
    # lc: [config] touchpad_scroll_factor / touchpad_accel / touchpad_tap in lc/hosts/<hostname>.toml.
    # Unset -> scroll_factor 1.0, libinput's default pointer speed (no accel line), tap-to-click on.
    "touchpad_scroll_factor": os.environ.get("CFG_TOUCHPAD_SCROLL_FACTOR") or "1.0",
    "touchpad_accel": os.environ.get("CFG_TOUCHPAD_ACCEL") or "",
    "touchpad_tap": cfg_flag("touchpad_tap"),
}

css_template = Template(filename=TEMPLATE_PATH)
rendered_css = css_template.render(**template_vars)

write_output(OUTPUT_PATH, rendered_css)

