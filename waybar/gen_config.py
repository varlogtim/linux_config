import os
import sys

# Make shared modules in the repository root importable.
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import config
from gen_helpers import cfg_flag, lc_args, write_output
from mako.template import Template


TEMPLATE_PATH = "./config.template.jsonc"
OUTPUT_PATH = "./build/config.jsonc"

# keys cannot have hyphen(-) in them.
template_vars = {
    "bg_color": config.colors["gr3"],
    "juggler": cfg_flag("juggler"),  # lc: [config] juggler = false leaves the juggler module out
}

args = lc_args()
if args.out:
    OUTPUT_PATH = args.out

css_template = Template(filename=TEMPLATE_PATH)
rendered_css = css_template.render(**template_vars)

write_output(OUTPUT_PATH, rendered_css)

