from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from install import install


class Install(TestCase):
    def test_copy_update_and_backup(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".codex/skills").mkdir(parents=True)
            result = install(home)
            path = Path(result["installed"])
            self.assertEqual(Path(result["links"][0]).resolve(), path.resolve())
            self.assertEqual(result, install(home))
            self.assertFalse((home / ".codex/AGENTS.md").exists())
            (path / "SKILL.md").write_text("local edit")
            with self.assertRaises(ValueError):
                install(home)
            backup = Path(install(home, True)["backup"])
            self.assertEqual((backup / "SKILL.md").read_text(), "local edit")

    def test_foreign_location(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".cursor/skills/adaptive-orchestrator").mkdir(parents=True)
            with self.assertRaises(ValueError):
                install(home, True)
