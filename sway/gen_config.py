import os
import sys
import argparse

# Hack to access config
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import config
from gen_helpers import cfg_flag, cfg_str, lc_args, write_output
from mako.template import Template


TEMPLATE_PATH = "./template.config"
OUTPUT_PATH = "./build/config"

parser = argparse.ArgumentParser(description="Render config template")
parser.add_argument(
    '--screenshot-dir',
    default=cfg_str("screenshot_dir", os.path.expanduser("~/screenshots")),  # lc passes no arguments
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
    "output_name": cfg_str("output_name", "DP-1"),
    "output_mode": cfg_str("output_mode", "3840x2160@60Hz"),
    "output_scale": cfg_str("scale"),
    "adaptive_sync": cfg_flag("adaptive_sync"),
    # lc: [config] touchpad_scroll_factor / touchpad_accel / touchpad_tap in lc/hosts/<hostname>.toml.
    # Unset -> scroll_factor 1.0, libinput's default pointer speed (no accel line), tap-to-click on.
    "touchpad_scroll_factor": cfg_str("touchpad_scroll_factor", "1.0"),
    "touchpad_accel": cfg_str("touchpad_accel"),
    "touchpad_tap": cfg_flag("touchpad_tap"),
    # Passed by lc from the distro file (/usr/lib on Arch, /usr/libexec on Ubuntu).
    "portal_libexec": os.environ.get("PORTAL_LIBEXEC") or "/usr/lib",
}

css_template = Template(filename=TEMPLATE_PATH)
rendered_css = css_template.render(**template_vars)

write_output(OUTPUT_PATH, rendered_css)

