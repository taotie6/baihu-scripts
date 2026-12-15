from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_all", ROOT / "build-all.py")
assert SPEC is not None and SPEC.loader is not None
BUILD_ALL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD_ALL)


class ManifestSourceTests(unittest.TestCase):
    def write_manifest(self, source: str) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        manifest = Path(temporary.name) / "apps" / "example" / "app.yaml"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            "\n".join(
                [
                    'spec_version: "v1"',
                    'id: "example"',
                    'name: "Example"',
                    'version: "1.0.0"',
                    'author: "tester"',
                    'category: "test"',
                    'last_commit: "2026-10-21T00:00:00+08:00"',
                    "sources:",
                    source,
                    "",
                ]
            ),
            encoding="utf-8",
        )
        return manifest

    def test_self_repo_requires_app_sparse_path(self) -> None:
        manifest = self.write_manifest(
            '\n'.join(
                [
                    '  - id: "repo"',
                    '    source_type: "git"',
                    '    source_url: "https://github.com/taotie6/baihu-scripts.git"',
                ]
            )
        )

        with self.assertRaisesRegex(ValueError, "必须设置 path"):
            BUILD_ALL.load_manifest(manifest, "taotie6", "baihu-scripts", "main")

    def test_self_repo_accepts_app_sparse_path(self) -> None:
        manifest = self.write_manifest(
            '\n'.join(
                [
                    '  - id: "repo"',
                    '    source_type: "git"',
                    '    source_url: "https://github.com/taotie6/baihu-scripts.git"',
                    '    path: "apps/example/main"',
                ]
            )
        )

        metadata, _ = BUILD_ALL.load_manifest(
            manifest, "taotie6", "baihu-scripts", "main"
        )

        self.assertEqual(metadata["id"], "example")

    def test_external_repo_does_not_require_sparse_path(self) -> None:
        manifest = self.write_manifest(
            '\n'.join(
                [
                    '  - id: "repo"',
                    '    source_type: "git"',
                    '    source_url: "https://github.com/example/project.git"',
                ]
            )
        )

        metadata, _ = BUILD_ALL.load_manifest(
            manifest, "taotie6", "baihu-scripts", "main"
        )

        self.assertEqual(metadata["id"], "example")


class ManifestNotificationTests(unittest.TestCase):
    def test_all_notification_content_templates_start_with_task_name(self) -> None:
        root = Path(__file__).resolve().parents[1]
        checked = 0
        for manifest in sorted((root / "apps").glob("*/app.yaml")):
            document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
            rules = (document.get("notifications") or {}).get("rules") or []
            for rule in rules:
                checked += 1
                content = rule.get("content_template") or ""
                self.assertTrue(
                    content.startswith("{{task_name}}\n"),
                    f"{manifest}:{rule.get('id')} content_template 必须以 task_name 开头",
                )
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
