import os
import sys

# Make shared modules in the repository root importable.
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import config
from gen_helpers import lc_args, write_output
from mako.template import Template


TEMPLATE_PATH = "./alacritty.template.toml"
OUTPUT_PATH = "./build/alacritty.toml"

# keys cannot have hyphen(-) in them.
template_vars = {
    "bg_color": config.colors["gr3"],
}

args = lc_args()
if args.out:
    OUTPUT_PATH = args.out

css_template = Template(filename=TEMPLATE_PATH)
rendered_css = css_template.render(**template_vars)

write_output(OUTPUT_PATH, rendered_css)

