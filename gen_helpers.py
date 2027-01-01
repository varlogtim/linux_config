"""Shared helpers for the config generators (sway/, waybar/, alacritty/, nvim/ gen_*.py).

Host settings: `make -C lc configs` reads [config] from lc/hosts/<hostname>.toml and runs each
generator with every key as an environment variable, CFG_<KEY in upper case>=str(value).
For example `touchpad_accel = "0.3"` arrives as CFG_TOUCHPAD_ACCEL=0.3 and `juggler = false`
as CFG_JUGGLER=False. Read them only through cfg_str / cfg_flag, so every host setting is
looked up the same way and the key name matches the one in the host file.
"""
import argparse
import os


def cfg_str(name, default=""):
    """[config] <name> as text; unset or empty -> default."""
    value = os.environ.get("CFG_" + name.upper())
    return value if value else default


def cfg_flag(name, default=True):
    """[config] <name> as a boolean: false/0/no/off -> False, anything else -> True; unset -> default.
    Needed because TOML's false arrives as the text "False", which Python treats as true."""
    value = os.environ.get("CFG_" + name.upper())
    if value is None or value == "":
        return default
    return value.strip().lower() not in ("false", "0", "no", "off")


def lc_args(parser=None):
    """`--out FILE` writes there instead of ./build/ (lc always passes it). Without --out nothing changes."""
    parser = parser or argparse.ArgumentParser(description="Render config template")
    parser.add_argument('--out', help="write the rendered file here (used by lc); default ./build/")
    return parser.parse_args()


def write_output(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def render(template_path, out_path, **template_vars):
    """Render a Mako template file with template_vars and write it to out_path."""
    from mako.template import Template
    rendered = Template(filename=template_path).render(**template_vars)
    write_output(out_path, rendered)
