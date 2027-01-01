import os
import sys

# Make shared modules in the repository root importable.
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from gen_helpers import lc_args, render

TEMPLATE_PATH = "./alacritty.template.toml"
OUTPUT_PATH = "./build/alacritty.toml"

args = lc_args()
if args.out:
    OUTPUT_PATH = args.out

render(TEMPLATE_PATH, OUTPUT_PATH)
