import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from qa.__main__ import control
from qa.editor import Editor, EditorError


class EditorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.editor = Editor(self.root)
        self.editor.folder.mkdir(parents=True)
        for folder in ("Assets", "Tools/QA", "Packages", "ProjectSettings"):
            (self.root / folder).mkdir(parents=True)
        self.version = self.root / "ProjectSettings/ProjectVersion.txt"
        self.version.write_text("m_EditorVersion: 6000.0.0f1")
        self.manifest = self.root / "Packages/manifest.json"
        self.manifest.write_text(json.dumps({"dependencies": {"com.ramenvr.autopilot": "local"}}))
        (self.root / "Tools/QA/QaAdapter.cs").write_text("class QaAdapter {}")

    def test_upm_never_writes_assets(self):
        (self.root / "Tools/QA/QaAdapter.cs").unlink()
        package = "com.xinruan.game-qa"
        embedded = self.root / "Packages" / package
        embedded.mkdir()
        (embedded / "package.json").write_text(json.dumps({"name": package}))
        self.editor.install()
        (embedded / "package.json").unlink()
        self.manifest.write_text(json.dumps({"dependencies": {
            "com.ramenvr.autopilot": "local", package: "https://example.org/game-qa.git"}}))
        self.editor.install()
        self.assertFalse(any((self.root / "Assets").iterdir()))
        old = self.root / "Assets/GameQaGenerated"
        old.mkdir()
        (old / "QaAdapter.cs").write_text("user code")
        with self.assertRaisesRegex(EditorError, "重复编译"):
            self.editor.install()
        self.assertEqual((old / "QaAdapter.cs").read_text(), "user code")

    def test_install_in_place_and_skip_unchanged(self):
        self.editor.install()
        adapter = self.root / "Assets/GameQaGenerated/QaAdapter.cs"
        self.assertIn("#if UNITY_EDITOR", adapter.read_text())
        inode = adapter.stat().st_ino
        self.editor.install()
        self.assertEqual(inode, adapter.stat().st_ino)
        self.assertEqual(self.version.read_text(), "m_EditorVersion: 6000.0.0f1")
        adapter.write_text("user code")
        with self.assertRaises(EditorError):
            self.editor.install()
        self.assertEqual(adapter.read_text(), "user code")

    def test_missing_plugin_does_not_copy_or_modify_packages(self):
        self.manifest.write_text('{"dependencies": {}}')
        with self.assertRaisesRegex(EditorError, "Autopilot"):
            self.editor.install()
        self.assertFalse(any((self.root / "Assets").iterdir()))
        self.assertEqual(self.manifest.read_text(), '{"dependencies": {}}')

    @patch("qa.editor.subprocess.run")
    def test_only_reuse_matching_editor(self, run):
        (self.root / "Library/EditorInstance.json").write_text('{"process_id": 123}')
        command = "/Unity.app/Contents/MacOS/Unity -projectPath " + str(self.root)
        run.return_value.stdout = command + "_QA -other"
        self.assertIsNone(self.editor.find())
        run.return_value.stdout = command + " -other"
        self.assertEqual(self.editor.find(), 123)

    def test_clean_disabled(self):
        with self.assertRaisesRegex(SystemExit, "禁用 clean"):
            control(Namespace(action="clean", project=str(self.root)))
        self.assertTrue(self.version.is_file())
