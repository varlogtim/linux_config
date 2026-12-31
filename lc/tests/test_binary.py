"""Binary provider: `bins` takes just the named programs out of a loose release archive."""
import hashlib
import io
import tarfile
import unittest

from helpers import Sandbox
from lcengine.recipe import ARCH


class BinsTests(unittest.TestCase):
    def test_bins_from_archive_and_stage_hook_rename(self):
        sb = Sandbox({"hosts/testhost.toml": "[type_deps]\n"})
        try:
            tgz = sb.dir / "tool.tar.gz"
            with tarfile.open(tgz, "w:gz") as t:
                for name, mode in {"tool-1.0/tool-linux_amd64": 0o755, "tool-1.0/LICENSE": 0o644}.items():
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = 3, mode
                    t.addfile(info, io.BytesIO(b"hi\n"))
            sha = hashlib.sha256(tgz.read_bytes()).hexdigest()
            (sb.root / "deps/tool.toml").write_text(
                'providers = ["binary"]\ncheck.cmd = "lc-test-tool-nope"\n'
                "stage_hook = 'mv \"$DEST/bin/tool-linux_amd64\" \"$DEST/bin/tool\"'\n"
                f'[binary]\nurl = "file://{tgz}"\nstrip = 1\nbins = ["tool-linux_amd64"]\n')
            (sb.root / "versions.toml").write_text('[versions]\ntool = "1.0"\n')
            (sb.root / "checksums.toml").write_text(f'[sha256]\ntool."1.0".{ARCH} = "{sha}"\n')
            e = sb.engine()
            e.install("tool")
            tree = e.store.tree("tool", "1.0")
            self.assertTrue((tree / "bin/tool").is_file())
            self.assertFalse((tree / "bin/tool-linux_amd64").exists())
            self.assertFalse((tree / "LICENSE").exists() or (tree / "bin/LICENSE").exists())
            self.assertTrue((e.paths.local / "bin/tool").is_symlink())
        finally:
            sb.close()

    def test_file_kind_lands_in_bin(self):
        sb = Sandbox({"hosts/testhost.toml": "[type_deps]\n"})
        try:
            prog = sb.dir / "prog-linux-amd64"
            prog.write_text("#!/bin/sh\necho 1.0\n")
            sha = hashlib.sha256(prog.read_bytes()).hexdigest()
            (sb.root / "deps/prog.toml").write_text('providers = ["binary"]\ncheck.cmd = "lc-test-prog-nope"\n'
                                                   f'[binary]\nurl = "file://{prog}"\nkind = "file"\nbins = ["prog"]\n')
            (sb.root / "versions.toml").write_text('[versions]\nprog = "1.0"\n')
            (sb.root / "checksums.toml").write_text(f'[sha256]\nprog."1.0".{ARCH} = "{sha}"\n')
            e = sb.engine()
            e.install("prog")
            self.assertTrue((e.paths.local / "bin/prog").is_symlink())
            self.assertFalse((e.paths.local / "prog").exists())
        finally:
            sb.close()


if __name__ == "__main__":
    unittest.main()
