"""alacritty: the data files cargo does not install (names verified against the v0.17.0 tree)."""
import gzip
import shutil
import subprocess


def stage(ctx):
    share, extra = ctx.dest / "share", ctx.src / "extra"
    terminfo = share / "terminfo"
    terminfo.mkdir(parents=True, exist_ok=True)        # tic needs the target directory to exist
    ctx.run("tic", "-xe", "alacritty,alacritty-direct", "-o", terminfo, extra / "alacritty.info")
    for src, dst in [(extra / "linux/Alacritty.desktop", share / "applications/Alacritty.desktop"),
                     (extra / "logo/alacritty-term.svg", share / "icons/hicolor/scalable/apps/Alacritty.svg")]:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    if shutil.which("scdoc"):                          # man page is optional
        page = subprocess.run(["scdoc"], stdin=(extra / "man/alacritty.1.scd").open("rb"),
                              capture_output=True, check=True).stdout
        man = share / "man/man1/alacritty.1.gz"
        man.parent.mkdir(parents=True, exist_ok=True)
        man.write_bytes(gzip.compress(page))
