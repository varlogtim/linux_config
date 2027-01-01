import os
import sys

# Make shared modules in the repository root importable.
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from gen_helpers import cfg_flag, lc_args, render

TEMPLATE_PATH = "./config.template.jsonc"
OUTPUT_PATH = "./build/config.jsonc"

args = lc_args()
if args.out:
    OUTPUT_PATH = args.out

render(
    TEMPLATE_PATH,
    OUTPUT_PATH,
    juggler=cfg_flag("juggler"),  # lc: [config] juggler = false leaves the juggler module out
)
