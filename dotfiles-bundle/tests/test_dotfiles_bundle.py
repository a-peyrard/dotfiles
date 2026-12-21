"""
Tests for dotfiles-bundle

Run with: uv run pytest tests/test_dotfiles_bundle.py -v
"""

import json
import subprocess
import sys
import tarfile
import tempfile
import types
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pytest

# Add the script to path for importing
SCRIPT_PATH = Path(__file__).parent.parent / "src" / "dotfiles-bundle"


def load_dotfiles_bundle():
    """Load the dotfiles-bundle script as a proper module."""
    # Create a module object
    module = types.ModuleType("dotfiles_bundle")
    module.__file__ = str(SCRIPT_PATH)

    # Register it in sys.modules so dataclass can find it
    sys.modules["dotfiles_bundle"] = module

    # Read the script
    with open(SCRIPT_PATH) as f:
        code = f.read()

    # Replace the main guard to prevent execution
    code = code.replace('if __name__ == "__main__":', "if False:")

    # Execute in the module's namespace
    exec(compile(code, SCRIPT_PATH, "exec"), module.__dict__)

    return module


# Load the module
dotfiles_bundle = load_dotfiles_bundle()

# Extract classes and functions from the module
classify_changes = dotfiles_bundle.classify_changes
_classify_pullable = dotfiles_bundle._classify_pullable
_apply_pull_files = dotfiles_bundle._apply_pull_files
_place_new_file = dotfiles_bundle._place_new_file
_place_new_remote_files = dotfiles_bundle._place_new_remote_files
_prompt_new_file_placement = dotfiles_bundle._prompt_new_file_placement
glob_match = dotfiles_bundle.glob_match
deep_merge = dotfiles_bundle.deep_merge
format_size = dotfiles_bundle.format_size
read_last_sync = dotfiles_bundle.read_last_sync
bundle_sync_status = dotfiles_bundle.bundle_sync_status
filter_paths_by_only = dotfiles_bundle.filter_paths_by_only
compute_deploy_excludes = dotfiles_bundle.compute_deploy_excludes
load_destination_for_bundle = dotfiles_bundle.load_destination_for_bundle
BundleConfig = dotfiles_bundle.BundleConfig
BundleResolver = dotfiles_bundle.BundleResolver
FileResolver = dotfiles_bundle.FileResolver
OverrideManager = dotfiles_bundle.OverrideManager
PackageBuilder = dotfiles_bundle.PackageBuilder
ResolvedFile = dotfiles_bundle.ResolvedFile
FileProvenance = dotfiles_bundle.FileProvenance
Deployer = dotfiles_bundle.Deployer
Destination = dotfiles_bundle.Destination


# ============================================================================
# Fixtures
# ============================================================================


@dataclass
class MockDotfilesRepo:
    """Represents a mock dotfiles repository structure for testing."""

    root: Path
    bundles_dir: Path
    links_dir: Path
    links_in_depth_dir: Path
    util_dir: Path
    home_dir: Path

    def create_file(self, relative_path: str, content: str = "") -> Path:
        """Create a file in the links directory."""
        file_path = self.links_dir / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content)
        return file_path

    def create_in_depth_file(self, relative_path: str, content: str = "") -> Path:
        """Create a file in the links-in-depth directory."""
        file_path = self.links_in_depth_dir / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content)
        return file_path

    def create_bundle(self, name: str, content: str) -> Path:
        """Create a bundle directory with bundle.toml file."""
        bundle_dir = self.bundles_dir / name
        bundle_dir.mkdir(parents=True, exist_ok=True)
        bundle_path = bundle_dir / "bundle.toml"
        bundle_path.write_text(content)
        return bundle_path

    def create_override(self, bundle_name: str, relative_path: str, content: str, mode: str = "replace") -> Path:
        """Create an override file for a bundle.

        The relative_path is the target file (e.g., ".gitconfig").
        The mode is appended to create the override filename (e.g., ".gitconfig.replace").
        """
        # Build override filename: <target>.<mode> or <target>.<mode>.private
        if relative_path.endswith(".private"):
            base_path = relative_path[:-8]  # Remove .private
            override_filename = f"{base_path}.{mode}.private"
        else:
            override_filename = f"{relative_path}.{mode}"

        override_path = self.bundles_dir / bundle_name / override_filename
        override_path.parent.mkdir(parents=True, exist_ok=True)
        override_path.write_text(content)
        return override_path

    def create_addition(self, bundle_name: str, target_path: str, content: str | None = None, private: bool = False) -> Path:
        """Create a bundle-only file (.add suffix) or directory.

        Args:
            bundle_name: Name of the bundle
            target_path: Target path in the package (e.g., ".my-config" or ".config/my-tool/")
            content: Content for the file. If None, creates a directory.
            private: Whether this is a private addition
        """
        suffix = ".add.private" if private else ".add"

        if content is not None:
            # Create a file
            addition_path = self.bundles_dir / bundle_name / f"{target_path}{suffix}"
            addition_path.parent.mkdir(parents=True, exist_ok=True)
            addition_path.write_text(content)
        else:
            # Create a directory
            addition_path = self.bundles_dir / bundle_name / f"{target_path}{suffix}"
            addition_path.mkdir(parents=True, exist_ok=True)

        return addition_path

    def create_runtime_file(self, relative_path: str, content: str = "") -> Path:
        """Create a file in the mock home directory (for runtime files)."""
        file_path = self.home_dir / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content)
        return file_path

    def create_util(self) -> None:
        """Create minimal util directory structure."""
        common_sh = self.util_dir / "common.sh"
        common_sh.parent.mkdir(parents=True, exist_ok=True)
        common_sh.write_text("# Common utilities\n")

        detect_os = self.util_dir / "detect_os.sh"
        detect_os.write_text("# OS detection\n")


@pytest.fixture
def mock_repo(tmp_path: Path) -> MockDotfilesRepo:
    """Create a mock dotfiles repository structure."""
    repo = MockDotfilesRepo(
        root=tmp_path,
        bundles_dir=tmp_path / "bundles",
        links_dir=tmp_path / "links",
        links_in_depth_dir=tmp_path / "links-in-depth",
        util_dir=tmp_path / "util",
        home_dir=tmp_path / "home",
    )

    # Create directories
    repo.bundles_dir.mkdir(parents=True)
    repo.links_dir.mkdir(parents=True)
    repo.links_in_depth_dir.mkdir(parents=True)
    repo.util_dir.mkdir(parents=True)
    repo.home_dir.mkdir(parents=True)

    return repo


# ============================================================================
# Pure Function Tests: glob_match
# ============================================================================


class TestGlobMatch:
    """Tests for the glob_match function."""

    @pytest.mark.parametrize(
        "pattern,path,expected",
        [
            # Simple file patterns
            (".zshrc", ".zshrc", True),
            (".zshrc", ".bashrc", False),
            # Wildcard patterns
            ("*.txt", "file.txt", True),
            ("*.txt", "file.md", False),
            (".bin/*", ".bin/script.sh", True),
            (".bin/*", ".config/file", False),
            # Directory patterns (ending with /)
            (".config/", ".config", True),
            (".config/", ".config/nvim/init.lua", True),
            (".config/", ".other/file", False),
            # Double wildcard patterns
            ("**/.git/", ".git", True),
            ("**/.git/", "foo/.git", True),
            ("**/.git/", "foo/bar/.git", True),
            ("**/.git/", "foo/.gitignore", False),
        ],
    )
    def test_glob_match_should_match_patterns_correctly(
        self, pattern: str, path: str, expected: bool
    ):
        # GIVEN
        # Pattern and path from parametrize

        # WHEN
        result = glob_match(pattern, path)

        # THEN
        assert result == expected, f"glob_match({pattern!r}, {path!r}) should be {expected}"

    def test_glob_match_should_handle_complex_directory_pattern(self):
        # GIVEN
        pattern = ".env.d/common/"
        paths_that_should_match = [
            ".env.d/common",
            ".env.d/common/10_autojump.env",
            ".env.d/common/subdir/file.env",
        ]
        paths_that_should_not_match = [
            ".env.d/macos/file.env",
            ".env.d/commonfile",
        ]

        # WHEN/THEN
        for path in paths_that_should_match:
            assert glob_match(pattern, path), f"{path} should match {pattern}"

        for path in paths_that_should_not_match:
            assert not glob_match(pattern, path), f"{path} should not match {pattern}"


# ============================================================================
# Pure Function Tests: deep_merge
# ============================================================================


class TestDeepMerge:
    """Tests for the deep_merge function."""

    def test_deep_merge_should_merge_flat_dicts(self):
        # GIVEN
        base = {"a": 1, "b": 2}
        override = {"b": 3, "c": 4}

        # WHEN
        result = deep_merge(base, override)

        # THEN
        assert result == {"a": 1, "b": 3, "c": 4}

    def test_deep_merge_should_recursively_merge_nested_dicts(self):
        # GIVEN
        base = {
            "user": {"name": "John", "email": "john@example.com"},
            "settings": {"theme": "dark"},
        }
        override = {
            "user": {"email": "john@work.com"},
            "settings": {"font": "monospace"},
        }

        # WHEN
        result = deep_merge(base, override)

        # THEN
        assert result == {
            "user": {"name": "John", "email": "john@work.com"},
            "settings": {"theme": "dark", "font": "monospace"},
        }

    def test_deep_merge_should_replace_non_dict_values(self):
        # GIVEN
        base = {"items": [1, 2, 3], "count": 5}
        override = {"items": [4, 5], "count": 10}

        # WHEN
        result = deep_merge(base, override)

        # THEN
        assert result == {"items": [4, 5], "count": 10}

    def test_deep_merge_should_not_mutate_original_dicts(self):
        # GIVEN
        base = {"a": {"b": 1}}
        override = {"a": {"c": 2}}
        original_base = {"a": {"b": 1}}

        # WHEN
        result = deep_merge(base, override)

        # THEN
        assert base == original_base, "Original base dict should not be mutated"
        assert result is not base, "Result should be a new dict"


# ============================================================================
# Pure Function Tests: format_size
# ============================================================================


class TestFormatSize:
    """Tests for the format_size function."""

    @pytest.mark.parametrize(
        "size,expected",
        [
            (0, "0.0B"),
            (500, "500.0B"),
            (1024, "1.0KB"),
            (1536, "1.5KB"),
            (1048576, "1.0MB"),
            (1073741824, "1.0GB"),
        ],
    )
    def test_format_size_should_format_correctly(self, size: int, expected: str):
        # GIVEN
        # Size from parametrize

        # WHEN
        result = format_size(size)

        # THEN
        assert result == expected


# ============================================================================
# Integration Tests: BundleResolver
# ============================================================================


class TestBundleResolver:
    """Tests for bundle resolution with inheritance."""

    def test_bundle_resolver_should_parse_simple_bundle(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_bundle(
            "simple",
            """
[bundle]
name = "simple"
description = "A simple bundle"
target = "linux"

[files]
include = [".zshrc", ".gitconfig"]
exclude = [".bin/"]

[packages]
install = ["git", "vim"]
""",
        )
        resolver = BundleResolver(mock_repo.bundles_dir)

        # WHEN
        config = resolver.resolve("simple")

        # THEN
        assert config.name == "simple"
        assert config.description == "A simple bundle"
        assert config.target == "linux"
        assert config.files_include == [".zshrc", ".gitconfig"]
        assert config.files_exclude == [".bin/"]
        assert config.packages_install == ["git", "vim"]

    def test_bundle_resolver_should_resolve_inheritance(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_bundle(
            "base",
            """
[bundle]
name = "base"
description = "Base bundle"
target = "any"

[files]
include = [".zshrc", ".gitconfig"]

[packages]
install = ["git", "vim"]
""",
        )
        mock_repo.create_bundle(
            "server",
            """
[bundle]
name = "server"
extends = "base"
description = "Server bundle"
target = "linux"

[files]
include = [".vimrc"]
exclude = [".bin/"]

[packages]
install = ["tmux"]
""",
        )
        resolver = BundleResolver(mock_repo.bundles_dir)

        # WHEN
        config = resolver.resolve("server")

        # THEN
        assert config.name == "server"
        assert config.description == "Server bundle"
        assert config.target == "linux"
        assert config.files_include == [".zshrc", ".gitconfig", ".vimrc"]
        assert config.files_exclude == [".bin/"]
        assert config.packages_install == ["git", "vim", "tmux"]

    def test_bundle_resolver_should_add_the_private_bundle_lists(self, mock_repo: MockDotfilesRepo):
        # GIVEN a bundle whose private bundle.toml.private adds entries that name private things
        mock_repo.create_bundle(
            "server",
            """
[bundle]
name = "server"
target = "linux"

[runtime]
exclude = [".claude/projects/"]

[pull]
ignore = [".cache/"]
""",
        )
        (mock_repo.bundles_dir / "server" / "bundle.toml.private").write_text(
            """
[runtime]
exclude = [".claude/private-plugin/"]

[pull]
ignore = [".private-tool.log"]
"""
        )
        resolver = BundleResolver(mock_repo.bundles_dir)

        # WHEN
        config = resolver.resolve("server")

        # THEN its lists come after the public ones; the rest is the public file's
        assert config.name == "server"
        assert config.target == "linux"
        assert config.runtime_exclude == [".claude/projects/", ".claude/private-plugin/"]
        assert config.pull_ignore == [".cache/", ".private-tool.log"]

    def test_bundle_resolver_should_list_all_bundles(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_bundle("bundle1", '[bundle]\nname = "bundle1"')
        mock_repo.create_bundle("bundle2", '[bundle]\nname = "bundle2"')
        mock_repo.create_bundle("bundle3", '[bundle]\nname = "bundle3"')
        resolver = BundleResolver(mock_repo.bundles_dir)

        # WHEN
        bundles = resolver.list_bundles()

        # THEN
        names = [b.name for b in bundles]
        assert sorted(names) == ["bundle1", "bundle2", "bundle3"]


# ============================================================================
# Integration Tests: FileResolver
# ============================================================================


class TestFileResolver:
    """Tests for file resolution with patterns."""

    def test_file_resolver_should_resolve_exact_file(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".zshrc", "# zshrc content")
        mock_repo.create_file(".gitconfig", "# gitconfig content")
        config = BundleConfig(
            name="test",
            files_include=[".zshrc"],
        )
        resolver = FileResolver(
            links_dir=mock_repo.links_dir,
            links_in_depth_dir=mock_repo.links_in_depth_dir,
            home_dir=mock_repo.home_dir,
        )

        # WHEN
        files = resolver.resolve_bundle(config)

        # THEN
        paths = [f.relative_path for f in files]
        assert ".zshrc" in paths
        assert ".gitconfig" not in paths

    def test_file_resolver_should_resolve_directory_pattern(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".env.d/common/10_autojump.env", "# autojump")
        mock_repo.create_file(".env.d/common/20_fzf.env", "# fzf")
        mock_repo.create_file(".env.d/macos/30_brew.env", "# brew")
        config = BundleConfig(
            name="test",
            files_include=[".env.d/common/"],
        )
        resolver = FileResolver(
            links_dir=mock_repo.links_dir,
            links_in_depth_dir=mock_repo.links_in_depth_dir,
            home_dir=mock_repo.home_dir,
        )

        # WHEN
        files = resolver.resolve_bundle(config)

        # THEN
        paths = [f.relative_path for f in files]
        assert ".env.d/common/10_autojump.env" in paths
        assert ".env.d/common/20_fzf.env" in paths
        assert ".env.d/macos/30_brew.env" not in paths

    def test_file_resolver_should_apply_exclude_patterns(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".bin/script1.sh", "# script 1")
        mock_repo.create_file(".bin/script2.sh", "# script 2")
        mock_repo.create_file(".bin/toggle-app.sh", "# toggle")
        config = BundleConfig(
            name="test",
            files_include=[".bin/"],
            files_exclude=[".bin/toggle-*.sh"],
        )
        resolver = FileResolver(
            links_dir=mock_repo.links_dir,
            links_in_depth_dir=mock_repo.links_in_depth_dir,
            home_dir=mock_repo.home_dir,
        )

        # WHEN
        files = resolver.resolve_bundle(config)

        # THEN
        paths = [f.relative_path for f in files]
        assert ".bin/script1.sh" in paths
        assert ".bin/script2.sh" in paths
        assert ".bin/toggle-app.sh" not in paths

    def test_file_resolver_should_resolve_glob_pattern(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".bin/git-status.sh", "# git status")
        mock_repo.create_file(".bin/git-diff.sh", "# git diff")
        mock_repo.create_file(".bin/other.sh", "# other")
        config = BundleConfig(
            name="test",
            files_include=[".bin/git-*.sh"],
        )
        resolver = FileResolver(
            links_dir=mock_repo.links_dir,
            links_in_depth_dir=mock_repo.links_in_depth_dir,
            home_dir=mock_repo.home_dir,
        )

        # WHEN
        files = resolver.resolve_bundle(config)

        # THEN
        paths = [f.relative_path for f in files]
        assert ".bin/git-status.sh" in paths
        assert ".bin/git-diff.sh" in paths
        assert ".bin/other.sh" not in paths

    def test_file_resolver_should_include_platform_specific_files(
        self, mock_repo: MockDotfilesRepo
    ):
        # GIVEN - platform files are now just regular includes
        mock_repo.create_file(".zshrc", "# zshrc")
        mock_repo.create_file(".aerospace.toml", "# aerospace")
        mock_repo.create_file(".env.d/linux/30_apt.env", "# apt")
        config = BundleConfig(
            name="test",
            target="linux",
            files_include=[".zshrc", ".env.d/linux/"],
        )
        resolver = FileResolver(
            links_dir=mock_repo.links_dir,
            links_in_depth_dir=mock_repo.links_in_depth_dir,
            home_dir=mock_repo.home_dir,
        )

        # WHEN
        files = resolver.resolve_bundle(config)

        # THEN
        paths = [f.relative_path for f in files]
        assert ".zshrc" in paths
        assert ".env.d/linux/30_apt.env" in paths
        assert ".aerospace.toml" not in paths  # Not included because not in files_include

    def test_file_resolver_should_merge_links_and_links_in_depth(
        self, mock_repo: MockDotfilesRepo
    ):
        # GIVEN
        mock_repo.create_file(".config/nvim/init.lua", "# nvim init from links")
        mock_repo.create_in_depth_file(".config/starship.toml", "# starship from in-depth")
        config = BundleConfig(
            name="test",
            files_include=[".config/"],
        )
        resolver = FileResolver(
            links_dir=mock_repo.links_dir,
            links_in_depth_dir=mock_repo.links_in_depth_dir,
            home_dir=mock_repo.home_dir,
        )

        # WHEN
        files = resolver.resolve_bundle(config)

        # THEN
        paths = [f.relative_path for f in files]
        assert ".config/nvim/init.lua" in paths
        assert ".config/starship.toml" in paths


# ============================================================================
# Integration Tests: OverrideManager
# ============================================================================


class TestOverrideManager:
    """Tests for the override system."""

    def test_override_manager_should_find_public_override(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_override("server", ".gitconfig", "[user]\nemail = work@example.com")
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        overrides = manager.find_overrides("server", ".gitconfig")

        # THEN
        assert len(overrides) == 1
        assert overrides[0].target == ".gitconfig"
        assert overrides[0].mode == "replace"
        assert overrides[0].private is False

    def test_override_manager_should_find_private_override(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_override("server", ".gitconfig.private", "[user]\ntoken = secret")
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        overrides = manager.find_overrides("server", ".gitconfig")

        # THEN
        assert len(overrides) == 1
        assert overrides[0].target == ".gitconfig"
        assert overrides[0].mode == "replace"
        assert overrides[0].private is True

    def test_override_manager_should_find_both_public_and_private(
        self, mock_repo: MockDotfilesRepo
    ):
        # GIVEN
        mock_repo.create_override("server", ".gitconfig", "[user]\nemail = work@example.com")
        mock_repo.create_override("server", ".gitconfig.private", "[user]\ntoken = secret")
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        overrides = manager.find_overrides("server", ".gitconfig")

        # THEN
        assert len(overrides) == 2

    def test_override_manager_should_apply_replacement_for_non_structured_files(
        self, mock_repo: MockDotfilesRepo
    ):
        # GIVEN
        base_content = b"original content"
        override_path = mock_repo.create_override("server", ".zshrc", "override content")
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        result = manager.apply_override(base_content, override_path, ".zshrc")

        # THEN
        assert result == b"override content"

    def test_override_manager_should_deep_merge_json_files(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        base_content = json.dumps({"user": {"name": "John"}, "theme": "dark"}).encode()
        override_path = mock_repo.create_override(
            "server", "config.json", json.dumps({"user": {"email": "john@work.com"}})
        )
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        result = manager.apply_override(base_content, override_path, "config.json")

        # THEN
        result_dict = json.loads(result)
        assert result_dict == {
            "user": {"name": "John", "email": "john@work.com"},
            "theme": "dark",
        }

    def test_override_manager_should_find_nested_override(self, mock_repo: MockDotfilesRepo):
        # GIVEN - nested override in .config/nvim/
        bundle_dir = mock_repo.bundles_dir / "server"
        bundle_dir.mkdir(parents=True, exist_ok=True)
        nested_override = bundle_dir / ".config" / "nvim" / "init.lua.append"
        nested_override.parent.mkdir(parents=True, exist_ok=True)
        nested_override.write_text("-- appended content")
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        overrides = manager.find_overrides("server", ".config/nvim/init.lua")

        # THEN
        assert len(overrides) == 1
        assert overrides[0].target == ".config/nvim/init.lua"
        assert overrides[0].mode == "append"

    def test_override_manager_should_find_addition_file(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_addition("server", ".my-config", "config content")
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        additions = manager.find_additions("server")

        # THEN
        assert len(additions) == 1
        assert additions[0].target_path == ".my-config"
        assert additions[0].is_directory is False
        assert additions[0].private is False

    def test_override_manager_should_find_addition_directory(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        add_dir = mock_repo.create_addition("server", ".config/my-tool", content=None)
        # Add some files inside the directory
        (add_dir / "config.toml").write_text("# config")
        (add_dir / "themes" / "dark.toml").parent.mkdir(parents=True)
        (add_dir / "themes" / "dark.toml").write_text("# dark theme")
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        additions = manager.find_additions("server")

        # THEN
        assert len(additions) == 1
        assert additions[0].target_path == ".config/my-tool"
        assert additions[0].is_directory is True
        assert additions[0].private is False

    def test_override_manager_should_find_private_addition(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_addition("server", ".secrets", "secret content", private=True)
        manager = OverrideManager(mock_repo.bundles_dir)

        # WHEN
        additions = manager.find_additions("server")

        # THEN
        assert len(additions) == 1
        assert additions[0].target_path == ".secrets"
        assert additions[0].private is True


# ============================================================================
# Integration Tests: PackageBuilder
# ============================================================================


class TestPackageBuilder:
    """Tests for package building."""

    def test_package_builder_should_create_tarball(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".zshrc", "# zshrc content")
        mock_repo.create_file(".gitconfig", "# gitconfig content")
        mock_repo.create_util()

        config = BundleConfig(name="test", description="Test bundle")
        files = [
            ResolvedFile(
                source_path=mock_repo.links_dir / ".zshrc",
                relative_path=".zshrc",
                source_type="links",
            ),
            ResolvedFile(
                source_path=mock_repo.links_dir / ".gitconfig",
                relative_path=".gitconfig",
                source_type="links",
            ),
        ]
        builder = PackageBuilder(
            "test",
            config,
            bundles_dir=mock_repo.bundles_dir,
            util_dir=mock_repo.util_dir,
        )
        output_path = mock_repo.root / "output.tar.gz"

        # WHEN
        result = builder.build(files, output_path)

        # THEN
        assert result.exists()
        with tarfile.open(result, "r:gz") as tar:
            names = tar.getnames()
            assert any(".zshrc" in n for n in names)
            assert any(".gitconfig" in n for n in names)

    def test_package_builder_should_apply_overrides(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".gitconfig", "[user]\nemail = personal@example.com")
        mock_repo.create_override("test", ".gitconfig", "[user]\nemail = work@example.com")
        mock_repo.create_util()

        config = BundleConfig(name="test", packages_install=[])
        files = [
            ResolvedFile(
                source_path=mock_repo.links_dir / ".gitconfig",
                relative_path=".gitconfig",
                source_type="links",
            ),
        ]
        builder = PackageBuilder(
            "test",
            config,
            bundles_dir=mock_repo.bundles_dir,
            util_dir=mock_repo.util_dir,
        )
        output_path = mock_repo.root / "output.tar.gz"

        # WHEN
        builder.build(files, output_path)

        # THEN
        with tarfile.open(output_path, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name.endswith(".gitconfig"):
                    content = tar.extractfile(member).read().decode()
                    assert "work@example.com" in content
                    break
            else:
                pytest.fail(".gitconfig not found in tarball")

    def test_package_builder_should_include_install_script_when_packages_enabled(
        self, mock_repo: MockDotfilesRepo
    ):
        # GIVEN
        mock_repo.create_file(".zshrc", "# zshrc")
        mock_repo.create_util()

        config = BundleConfig(name="test", packages_install=["git", "vim"])
        files = [
            ResolvedFile(
                source_path=mock_repo.links_dir / ".zshrc",
                relative_path=".zshrc",
                source_type="links",
            ),
        ]
        builder = PackageBuilder(
            "test",
            config,
            bundles_dir=mock_repo.bundles_dir,
            util_dir=mock_repo.util_dir,
        )
        output_path = mock_repo.root / "output.tar.gz"

        # WHEN
        builder.build(files, output_path)

        # THEN
        with tarfile.open(output_path, "r:gz") as tar:
            names = tar.getnames()
            assert any("install-packages.sh" in n for n in names)
            assert any("README.md" in n for n in names)
            assert any("util" in n for n in names)

    def test_package_builder_should_copy_addition_files(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".zshrc", "# zshrc")
        mock_repo.create_addition("test", ".my-bundle-only-config", "bundle only content")
        mock_repo.create_util()

        config = BundleConfig(name="test", packages_install=[])
        files = [
            ResolvedFile(
                source_path=mock_repo.links_dir / ".zshrc",
                relative_path=".zshrc",
                source_type="links",
            ),
        ]
        builder = PackageBuilder(
            "test",
            config,
            bundles_dir=mock_repo.bundles_dir,
            util_dir=mock_repo.util_dir,
        )
        output_path = mock_repo.root / "output.tar.gz"

        # WHEN
        builder.build(files, output_path)

        # THEN
        with tarfile.open(output_path, "r:gz") as tar:
            names = tar.getnames()
            assert any(".my-bundle-only-config" in n for n in names)
            for member in tar.getmembers():
                if member.name.endswith(".my-bundle-only-config"):
                    content = tar.extractfile(member).read().decode()
                    assert "bundle only content" in content
                    break
            else:
                pytest.fail(".my-bundle-only-config not found in tarball")

    def test_package_builder_should_copy_addition_directories(self, mock_repo: MockDotfilesRepo):
        # GIVEN
        mock_repo.create_file(".zshrc", "# zshrc")
        add_dir = mock_repo.create_addition("test", ".config/my-tool", content=None)
        (add_dir / "config.toml").write_text("[settings]\nvalue = 1")
        (add_dir / "themes").mkdir()
        (add_dir / "themes" / "dark.toml").write_text("[theme]\nname = 'dark'")
        mock_repo.create_util()

        config = BundleConfig(name="test", packages_install=[])
        files = [
            ResolvedFile(
                source_path=mock_repo.links_dir / ".zshrc",
                relative_path=".zshrc",
                source_type="links",
            ),
        ]
        builder = PackageBuilder(
            "test",
            config,
            bundles_dir=mock_repo.bundles_dir,
            util_dir=mock_repo.util_dir,
        )
        output_path = mock_repo.root / "output.tar.gz"

        # WHEN
        builder.build(files, output_path)

        # THEN
        with tarfile.open(output_path, "r:gz") as tar:
            names = tar.getnames()
            # Check that directory contents are present with correct path (no .add suffix)
            assert any(".config/my-tool/config.toml" in n for n in names)
            assert any(".config/my-tool/themes/dark.toml" in n for n in names)
            # Verify .add is NOT in the extracted paths
            assert not any(".add" in n for n in names if "my-tool" in n)


# ============================================================================
# End-to-End Tests
# ============================================================================


class TestEndToEnd:
    """End-to-end tests simulating real usage."""

    def test_e2e_should_build_bundle_with_inheritance_and_overrides(
        self, mock_repo: MockDotfilesRepo
    ):
        # GIVEN
        # Create base files
        mock_repo.create_file(".zshrc", "# base zshrc")
        mock_repo.create_file(".gitconfig", "[user]\nemail = personal@example.com")
        mock_repo.create_file(".vimrc", "# vimrc")
        mock_repo.create_file(".bin/script.sh", "# script")
        mock_repo.create_util()

        # Create base bundle
        mock_repo.create_bundle(
            "base",
            """
[bundle]
name = "base"
description = "Base configuration"
target = "any"

[files]
include = [
    ".gitconfig",
    ".zshrc",
]

[packages]
include = true
""",
        )

        # Create server bundle extending base
        mock_repo.create_bundle(
            "server",
            """
[bundle]
name = "server"
description = "Server configuration"
extends = "base"
target = "linux"

[files]
include = [
    ".vimrc",
]
exclude = []

[packages]
include = false
""",
        )

        # Create override for server
        mock_repo.create_override("server", ".gitconfig", "[user]\nemail = server@example.com")

        # WHEN
        resolver = BundleResolver(mock_repo.bundles_dir)
        config = resolver.resolve("server")

        file_resolver = FileResolver(
            links_dir=mock_repo.links_dir,
            links_in_depth_dir=mock_repo.links_in_depth_dir,
            home_dir=mock_repo.home_dir,
        )
        files = file_resolver.resolve_bundle(config)

        builder = PackageBuilder(
            "server",
            config,
            bundles_dir=mock_repo.bundles_dir,
            util_dir=mock_repo.util_dir,
        )
        output_path = mock_repo.root / "server.tar.gz"
        builder.build(files, output_path)

        # THEN
        # Verify bundle config
        assert config.name == "server"
        assert config.target == "linux"
        assert ".zshrc" in config.files_include
        assert ".gitconfig" in config.files_include
        assert ".vimrc" in config.files_include

        # Verify files resolved
        paths = [f.relative_path for f in files]
        assert ".zshrc" in paths
        assert ".gitconfig" in paths
        assert ".vimrc" in paths

        # Verify tarball contents
        assert output_path.exists()
        with tarfile.open(output_path, "r:gz") as tar:
            names = tar.getnames()
            assert any(".zshrc" in n for n in names)
            assert any(".gitconfig" in n for n in names)
            assert any(".vimrc" in n for n in names)

            # Verify override was applied
            for member in tar.getmembers():
                if member.name.endswith(".gitconfig"):
                    content = tar.extractfile(member).read().decode()
                    assert "server@example.com" in content
                    break

            # Verify no install script (packages_install=[])
            assert not any("install-packages.sh" in n for n in names)


# ============================================================================
# Three-Way Classification Tests
# ============================================================================


class TestClassifyChanges:
    """Tests for classify_changes() three-way comparison using manifest as common ancestor."""

    def _setup_dirs(self, tmp_path):
        """Create local and remote dirs for testing."""
        local_dir = tmp_path / "local"
        remote_dir = tmp_path / "remote"
        local_dir.mkdir()
        remote_dir.mkdir()
        return local_dir, remote_dir

    def _write(self, base_dir, path, content):
        """Write a file with content."""
        f = base_dir / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content)

    def _make_manifest(self, files_dict):
        """Create a manifest dict from {path: content} mapping."""
        import hashlib
        manifest = {"files": {}}
        for path, content in files_dict.items():
            h = hashlib.sha256(content.encode()).hexdigest()
            manifest["files"][path] = {"hash": h}
        return manifest

    # --- Both sides exist, with manifest ---

    def test_classify_should_return_unchanged_when_all_three_match(self, tmp_path):
        # GIVEN
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "file.txt", "hello")
        self._write(remote_dir, "file.txt", "hello")
        manifest = self._make_manifest({"file.txt": "hello"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["file.txt"], manifest)

        # THEN
        assert result["file.txt"] == "unchanged"

    def test_classify_should_return_unchanged_when_local_equals_remote_without_manifest_entry(self, tmp_path):
        # GIVEN — file matches on both sides but isn't in manifest
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "file.txt", "same")
        self._write(remote_dir, "file.txt", "same")
        manifest = self._make_manifest({})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["file.txt"], manifest)

        # THEN
        assert result["file.txt"] == "unchanged"

    def test_classify_should_return_local_only_when_local_changed_and_remote_matches_manifest(self, tmp_path):
        # GIVEN
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "file.txt", "modified locally")
        self._write(remote_dir, "file.txt", "original")
        manifest = self._make_manifest({"file.txt": "original"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["file.txt"], manifest)

        # THEN
        assert result["file.txt"] == "local_only"

    def test_classify_should_return_remote_only_when_remote_changed_and_local_matches_manifest(self, tmp_path):
        # GIVEN
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "file.txt", "original")
        self._write(remote_dir, "file.txt", "modified on remote")
        manifest = self._make_manifest({"file.txt": "original"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["file.txt"], manifest)

        # THEN
        assert result["file.txt"] == "remote_only"

    def test_classify_should_return_both_when_both_sides_changed(self, tmp_path):
        # GIVEN
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "file.txt", "local version")
        self._write(remote_dir, "file.txt", "remote version")
        manifest = self._make_manifest({"file.txt": "original"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["file.txt"], manifest)

        # THEN
        assert result["file.txt"] == "both"

    # --- Both sides exist, without manifest ---

    def test_classify_should_return_no_manifest_when_manifest_is_none(self, tmp_path):
        # GIVEN
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "file.txt", "local")
        self._write(remote_dir, "file.txt", "remote")

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["file.txt"], None)

        # THEN
        assert result["file.txt"] == "no_manifest"

    def test_classify_should_return_no_manifest_when_file_not_in_manifest(self, tmp_path):
        # GIVEN — manifest exists but doesn't contain this file
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "file.txt", "local")
        self._write(remote_dir, "file.txt", "remote")
        manifest = self._make_manifest({"other.txt": "something"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["file.txt"], manifest)

        # THEN
        assert result["file.txt"] == "no_manifest"

    # --- One side missing, with manifest ---

    def test_classify_should_return_local_only_when_new_local_file_not_in_manifest(self, tmp_path):
        # GIVEN — file exists locally, not on remote, never deployed
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "new.txt", "new content")
        manifest = self._make_manifest({})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["new.txt"], manifest)

        # THEN
        assert result["new.txt"] == "local_only"

    def test_classify_should_return_remote_only_when_new_remote_file_not_in_manifest(self, tmp_path):
        # GIVEN — file exists on remote, not locally, never deployed
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(remote_dir, "new.txt", "new content")
        manifest = self._make_manifest({})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["new.txt"], manifest)

        # THEN
        assert result["new.txt"] == "remote_only"

    def test_classify_should_return_local_only_when_file_removed_from_local_but_still_on_remote(self, tmp_path):
        # GIVEN — file was deployed, then removed from local package (e.g., moved to different dir)
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(remote_dir, "old.txt", "original")
        manifest = self._make_manifest({"old.txt": "original"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["old.txt"], manifest)

        # THEN
        assert result["old.txt"] == "local_only"

    def test_classify_should_return_remote_only_when_file_deleted_on_remote_but_still_local(self, tmp_path):
        # GIVEN — file was deployed, then deleted on remote
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "old.txt", "original")
        manifest = self._make_manifest({"old.txt": "original"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["old.txt"], manifest)

        # THEN
        assert result["old.txt"] == "remote_only"

    def test_classify_should_return_local_only_when_file_removed_locally_and_remote_changed(self, tmp_path):
        # GIVEN — file was deployed, removed from local, AND modified on remote
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(remote_dir, "old.txt", "modified on remote")
        manifest = self._make_manifest({"old.txt": "original"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["old.txt"], manifest)

        # THEN — local deletion takes precedence (file is gone from package)
        assert result["old.txt"] == "local_only"

    # --- Neither side exists ---

    def test_classify_should_skip_file_when_neither_side_exists(self, tmp_path):
        # GIVEN — file in path list but doesn't exist anywhere
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        manifest = self._make_manifest({"ghost.txt": "old"})

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["ghost.txt"], manifest)

        # THEN — not included in results
        assert "ghost.txt" not in result

    # --- Mixed scenario ---

    def test_classify_should_handle_mixed_scenario_correctly(self, tmp_path):
        # GIVEN — multiple files with different states
        local_dir, remote_dir = self._setup_dirs(tmp_path)

        self._write(local_dir, "same.txt", "same")
        self._write(remote_dir, "same.txt", "same")

        self._write(local_dir, "local.txt", "modified")
        self._write(remote_dir, "local.txt", "original")

        self._write(local_dir, "remote.txt", "original")
        self._write(remote_dir, "remote.txt", "modified")

        self._write(local_dir, "conflict.txt", "local ver")
        self._write(remote_dir, "conflict.txt", "remote ver")

        self._write(local_dir, "new_local.txt", "new")

        self._write(remote_dir, "deleted_local.txt", "old")

        manifest = self._make_manifest({
            "same.txt": "same",
            "local.txt": "original",
            "remote.txt": "original",
            "conflict.txt": "original",
            "deleted_local.txt": "old",
        })

        files = ["same.txt", "local.txt", "remote.txt", "conflict.txt",
                 "new_local.txt", "deleted_local.txt"]

        # WHEN
        result = classify_changes(local_dir, remote_dir, files, manifest)

        # THEN
        assert result["same.txt"] == "unchanged"
        assert result["local.txt"] == "local_only"
        assert result["remote.txt"] == "remote_only"
        assert result["conflict.txt"] == "both"
        assert result["new_local.txt"] == "local_only"
        assert result["deleted_local.txt"] == "local_only"

    # --- Edge cases ---

    def test_classify_should_handle_empty_file_list(self, tmp_path):
        # GIVEN
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        manifest = self._make_manifest({})

        # WHEN
        result = classify_changes(local_dir, remote_dir, [], manifest)

        # THEN
        assert result == {}

    def test_classify_should_handle_binary_files(self, tmp_path):
        # GIVEN — binary content that differs
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        (local_dir / "bin.dat").write_bytes(b"\x00\x01\x02")
        (remote_dir / "bin.dat").write_bytes(b"\x00\x01\x03")
        manifest = self._make_manifest({})  # not in manifest
        # Manifest uses content-based hash, so we need to set it from bytes
        import hashlib
        manifest["files"]["bin.dat"] = {
            "hash": hashlib.sha256(b"\x00\x01\x02").hexdigest()
        }

        # WHEN
        result = classify_changes(local_dir, remote_dir, ["bin.dat"], manifest)

        # THEN — local matches manifest, remote differs
        assert result["bin.dat"] == "remote_only"

    def test_classify_should_handle_nested_paths(self, tmp_path):
        # GIVEN — deeply nested file path
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, ".config/nvim/lua/plugins/lsp.lua", "local")
        self._write(remote_dir, ".config/nvim/lua/plugins/lsp.lua", "remote")
        manifest = self._make_manifest({".config/nvim/lua/plugins/lsp.lua": "local"})

        # WHEN
        result = classify_changes(
            local_dir, remote_dir,
            [".config/nvim/lua/plugins/lsp.lua"], manifest,
        )

        # THEN
        assert result[".config/nvim/lua/plugins/lsp.lua"] == "remote_only"

    def test_no_manifest_files_should_not_be_pull_candidates(self, tmp_path):
        # GIVEN — file exists locally but not on remote and has no manifest entry
        # (e.g., a new local script that was never deployed)
        local_dir, remote_dir = self._setup_dirs(tmp_path)
        self._write(local_dir, "local-only.sh", "#!/bin/bash\necho hi")
        self._write(local_dir, "deployed.txt", "original")
        self._write(remote_dir, "deployed.txt", "modified on remote")
        manifest = self._make_manifest({"deployed.txt": "original"})

        # WHEN
        result = classify_changes(
            local_dir, remote_dir,
            ["local-only.sh", "deployed.txt"], manifest,
        )
        remote_only = [f for f, c in result.items() if c == "remote_only"]
        no_manifest = [f for f, c in result.items() if c == "no_manifest"]
        # Pull candidates should only include remote_only + conflict, never no_manifest
        changed_files = remote_only

        # THEN — local-only.sh must not be a pull candidate
        assert "local-only.sh" not in changed_files
        assert "deployed.txt" in changed_files


# ============================================================================
# Pull Helper Tests
# ============================================================================


class TestClassifyPullable:
    """Tests for _classify_pullable() helper."""

    def _make_provenance(self, fp, has_overrides=False, source_path=None):
        return FileProvenance(
            deployed_path=fp,
            source_type="links",
            source_path=source_path or Path(f"/fake/{fp}"),
            has_overrides=has_overrides,
            override_mode=None,
        )

    def test_simple_file_should_be_pullable(self):
        # GIVEN
        provenance = {"file.txt": self._make_provenance("file.txt")}
        # WHEN
        can, cannot = _classify_pullable(["file.txt"], [], provenance, {})
        # THEN
        assert can == ["file.txt"]
        assert cannot == []

    def test_conflict_file_should_not_be_pullable(self):
        # GIVEN
        provenance = {"file.txt": self._make_provenance("file.txt")}
        # WHEN
        can, cannot = _classify_pullable(["file.txt"], ["file.txt"], provenance, {})
        # THEN
        assert can == []
        assert cannot == ["file.txt"]

    def test_composite_with_unchanged_components_should_be_pullable(self, tmp_path):
        # GIVEN
        import hashlib
        source = tmp_path / "base.conf"
        source.write_text("original content")
        content_hash = hashlib.sha256(b"original content").hexdigest()

        provenance = {"app.conf": self._make_provenance("app.conf", has_overrides=True, source_path=source)}
        manifest_files = {
            "app.conf": {
                "components": [{"source": str(source), "hash": content_hash, "mode": "base"}]
            }
        }
        # Temporarily patch REPO_ROOT
        import dotfiles_bundle
        old_root = dotfiles_bundle.REPO_ROOT
        dotfiles_bundle.REPO_ROOT = Path("/")  # so REPO_ROOT / source == source
        try:
            can, cannot = _classify_pullable(["app.conf"], [], provenance, manifest_files)
        finally:
            dotfiles_bundle.REPO_ROOT = old_root
        # THEN
        assert can == ["app.conf"]

    def test_file_without_provenance_should_not_be_pullable(self):
        # GIVEN — file not in provenance
        # WHEN
        can, cannot = _classify_pullable(["unknown.txt"], [], {}, {})
        # THEN
        assert can == []
        assert cannot == ["unknown.txt"]


class TestApplyPullFiles:
    """Tests for _apply_pull_files() helper."""

    def _make_provenance(self, fp, source_path):
        return FileProvenance(
            deployed_path=fp,
            source_type="links",
            source_path=source_path,
            has_overrides=False,
            override_mode=None,
        )

    def test_should_apply_simple_file(self, tmp_path):
        # GIVEN
        remote_dir = tmp_path / "remote"
        remote_dir.mkdir()
        (remote_dir / "file.txt").write_text("remote content")

        local_dir = tmp_path / "local"
        local_dir.mkdir()
        (local_dir / "file.txt").write_text("local content")

        target = tmp_path / "source" / "file.txt"
        target.parent.mkdir(parents=True)
        target.write_text("local content")

        provenance = {"file.txt": self._make_provenance("file.txt", target)}

        # WHEN
        applied, pull_applied = _apply_pull_files(["file.txt"], provenance, remote_dir, local_dir, {})

        # THEN
        assert applied == 1
        assert "file.txt" in pull_applied
        assert target.read_text() == "remote content"

    def test_should_skip_deleted_remote_file(self, tmp_path):
        # GIVEN
        remote_dir = tmp_path / "remote"
        remote_dir.mkdir()
        # file.txt does NOT exist in remote_dir

        local_dir = tmp_path / "local"
        local_dir.mkdir()

        target = tmp_path / "source" / "file.txt"
        target.parent.mkdir(parents=True)
        target.write_text("local content")

        provenance = {"file.txt": self._make_provenance("file.txt", target)}

        # WHEN
        applied, pull_applied = _apply_pull_files(["file.txt"], provenance, remote_dir, local_dir, {})

        # THEN
        assert applied == 0
        assert target.read_text() == "local content"

    def test_should_apply_multiple_files(self, tmp_path):
        # GIVEN
        remote_dir = tmp_path / "remote"
        remote_dir.mkdir()
        (remote_dir / "a.txt").write_text("remote a")
        (remote_dir / "b.txt").write_text("remote b")

        local_dir = tmp_path / "local"
        local_dir.mkdir()

        target_a = tmp_path / "source" / "a.txt"
        target_b = tmp_path / "source" / "b.txt"
        target_a.parent.mkdir(parents=True)
        target_a.write_text("old a")
        target_b.write_text("old b")

        provenance = {
            "a.txt": self._make_provenance("a.txt", target_a),
            "b.txt": self._make_provenance("b.txt", target_b),
        }

        # WHEN
        applied, pull_applied = _apply_pull_files(["a.txt", "b.txt"], provenance, remote_dir, local_dir, {})

        # THEN
        assert applied == 2
        assert target_a.read_text() == "remote a"
        assert target_b.read_text() == "remote b"


# ============================================================================
# Place New File Tests
# ============================================================================


class TestPlaceNewFile:
    """Tests for _place_new_file() — placing new remote files into the repo."""

    def _patch_globals(self, monkeypatch, repo_root, private_dir=None):
        """Patch module globals to point at temp directories."""
        monkeypatch.setattr(dotfiles_bundle, "REPO_ROOT", repo_root)
        monkeypatch.setattr(dotfiles_bundle, "LINKS_DIR", repo_root / "links")
        if private_dir:
            monkeypatch.setenv("DOTFILES_PRIVATE", str(private_dir))
        else:
            monkeypatch.delenv("DOTFILES_PRIVATE", raising=False)

    def test_should_place_file_as_public_addition(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        (repo_root / "bundles" / "dev-server").mkdir(parents=True)
        self._patch_globals(monkeypatch, repo_root)

        # WHEN
        result = _place_new_file(
            ".local/bin/my-script", b"#!/bin/bash\necho hi", "public", "dev-server", mode=0o755
        )

        # THEN
        assert result is True
        placed = repo_root / "bundles" / "dev-server" / ".local/bin/my-script.add"
        assert placed.exists()
        assert placed.read_bytes() == b"#!/bin/bash\necho hi"
        assert placed.stat().st_mode & 0o755 == 0o755

    def test_should_place_file_as_private_addition(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        private_dir = tmp_path / "dotfiles-private"
        (repo_root / "bundles" / "dev-server").mkdir(parents=True)
        private_dir.mkdir()
        self._patch_globals(monkeypatch, repo_root, private_dir)

        # WHEN
        result = _place_new_file(
            ".local/bin/my-script", b"#!/bin/bash\necho hi", "private", "dev-server", mode=0o755
        )

        # THEN
        assert result is True
        private_path = private_dir / "bundles" / "dev-server" / ".local/bin/my-script.add.private"
        assert private_path.exists()
        assert private_path.read_bytes() == b"#!/bin/bash\necho hi"
        symlink = repo_root / "bundles" / "dev-server" / ".local/bin/my-script.add.private"
        assert symlink.is_symlink()
        assert symlink.resolve() == private_path.resolve()

    def test_should_place_file_as_base_public(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        (repo_root / "links").mkdir(parents=True)
        self._patch_globals(monkeypatch, repo_root)

        # WHEN
        result = _place_new_file(
            ".local/bin/my-script", b"#!/bin/bash\necho hi", "base", "dev-server", mode=0o755
        )

        # THEN
        assert result is True
        placed = repo_root / "links" / ".local/bin/my-script"
        assert placed.exists()
        assert placed.read_bytes() == b"#!/bin/bash\necho hi"

    def test_should_place_file_as_base_private(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        private_dir = tmp_path / "dotfiles-private"
        (repo_root / "links").mkdir(parents=True)
        private_dir.mkdir()
        self._patch_globals(monkeypatch, repo_root, private_dir)

        # WHEN
        result = _place_new_file(
            ".claude/memory/feedback.md", b"some feedback", "base_private", "dev-server"
        )

        # THEN
        assert result is True
        private_path = private_dir / "links" / ".claude/memory/feedback.md"
        assert private_path.exists()
        assert private_path.read_bytes() == b"some feedback"
        symlink = repo_root / "links" / ".claude/memory/feedback.md"
        assert symlink.is_symlink()
        assert symlink.resolve() == private_path.resolve()

    def test_should_fail_base_private_when_private_dir_missing(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        repo_root.mkdir()
        nonexistent = tmp_path / "no-such-dir"
        self._patch_globals(monkeypatch, repo_root, nonexistent)

        # WHEN
        result = _place_new_file(".claude/memory/feedback.md", b"content", "base_private", "dev-server")

        # THEN
        assert result is False

    def test_should_replace_existing_symlink_for_base_private(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        private_dir = tmp_path / "dotfiles-private"
        private_dir.mkdir()
        self._patch_globals(monkeypatch, repo_root, private_dir)
        symlink_path = repo_root / "links" / ".claude/memory/feedback.md"
        symlink_path.parent.mkdir(parents=True)
        symlink_path.symlink_to("/nonexistent")

        # WHEN
        result = _place_new_file(".claude/memory/feedback.md", b"new content", "base_private", "dev-server")

        # THEN
        assert result is True
        private_path = private_dir / "links" / ".claude/memory/feedback.md"
        assert private_path.read_bytes() == b"new content"
        assert symlink_path.resolve() == private_path.resolve()

    def test_should_return_false_for_skip(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        repo_root.mkdir()
        self._patch_globals(monkeypatch, repo_root)

        # WHEN
        result = _place_new_file(".bin/script", b"content", "skip", "dev-server")

        # THEN
        assert result is False

    def test_should_fail_when_private_dir_missing(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        repo_root.mkdir()
        nonexistent = tmp_path / "no-such-dir"
        self._patch_globals(monkeypatch, repo_root, nonexistent)

        # WHEN
        result = _place_new_file(".bin/script", b"content", "private", "dev-server")

        # THEN
        assert result is False

    def test_should_preserve_file_mode(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        (repo_root / "bundles" / "dev-server").mkdir(parents=True)
        self._patch_globals(monkeypatch, repo_root)

        # WHEN
        _place_new_file(".bin/script", b"content", "public", "dev-server", mode=0o644)

        # THEN
        placed = repo_root / "bundles" / "dev-server" / ".bin/script.add"
        assert placed.stat().st_mode & 0o777 == 0o644

    def test_should_replace_existing_symlink_for_private(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        private_dir = tmp_path / "dotfiles-private"
        private_dir.mkdir()
        self._patch_globals(monkeypatch, repo_root, private_dir)
        # Create a stale symlink
        symlink_path = repo_root / "bundles" / "dev-server" / ".bin/script.add.private"
        symlink_path.parent.mkdir(parents=True)
        symlink_path.symlink_to("/nonexistent")

        # WHEN
        result = _place_new_file(".bin/script", b"new content", "private", "dev-server")

        # THEN
        assert result is True
        assert not symlink_path.is_symlink() or symlink_path.resolve() != Path("/nonexistent")
        private_path = private_dir / "bundles" / "dev-server" / ".bin/script.add.private"
        assert private_path.read_bytes() == b"new content"


class TestPromptNewFilePlacement:
    """Tests for _prompt_new_file_placement() — interactive menu."""

    def test_should_return_private_for_choice_1(self, monkeypatch):
        # GIVEN
        monkeypatch.setattr("builtins.input", lambda _: "1")

        # WHEN
        result = _prompt_new_file_placement(".bin/script", "dev-server")

        # THEN
        assert result == "private"

    def test_should_default_to_private_on_empty_input(self, monkeypatch):
        # GIVEN
        monkeypatch.setattr("builtins.input", lambda _: "")

        # WHEN
        result = _prompt_new_file_placement(".bin/script", "dev-server")

        # THEN
        assert result == "private"

    def test_should_return_public_for_choice_2(self, monkeypatch):
        # GIVEN
        monkeypatch.setattr("builtins.input", lambda _: "2")

        # WHEN
        result = _prompt_new_file_placement(".bin/script", "dev-server")

        # THEN
        assert result == "public"

    def test_should_return_base_for_choice_3(self, monkeypatch):
        # GIVEN
        monkeypatch.setattr("builtins.input", lambda _: "3")

        # WHEN
        result = _prompt_new_file_placement(".bin/script", "dev-server")

        # THEN
        assert result == "base"

    def test_should_return_base_private_for_choice_4(self, monkeypatch):
        # GIVEN
        monkeypatch.setattr("builtins.input", lambda _: "4")

        # WHEN
        result = _prompt_new_file_placement(".claude/memory/feedback.md", "dev-server")

        # THEN
        assert result == "base_private"

    def test_should_return_skip_for_choice_s(self, monkeypatch):
        # GIVEN
        monkeypatch.setattr("builtins.input", lambda _: "s")

        # WHEN
        result = _prompt_new_file_placement(".bin/script", "dev-server")

        # THEN
        assert result == "skip"

    def test_should_retry_on_invalid_then_accept_valid(self, monkeypatch):
        # GIVEN
        inputs = iter(["x", "9", "2"])
        monkeypatch.setattr("builtins.input", lambda _: next(inputs))

        # WHEN
        result = _prompt_new_file_placement(".bin/script", "dev-server")

        # THEN
        assert result == "public"


# ============================================================================
# Place New Remote Files (shared helper) Tests
# ============================================================================


class TestPlaceNewRemoteFiles:
    """Tests for _place_new_remote_files() — the shared orchestrator used by both pull and sync."""

    def _patch_globals(self, monkeypatch, repo_root):
        monkeypatch.setattr(dotfiles_bundle, "REPO_ROOT", repo_root)
        monkeypatch.setattr(dotfiles_bundle, "LINKS_DIR", repo_root / "links")
        monkeypatch.delenv("DOTFILES_PRIVATE", raising=False)

    def test_should_place_files_interactively(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        (repo_root / "bundles" / "dev-server").mkdir(parents=True)
        self._patch_globals(monkeypatch, repo_root)

        remote_dir = tmp_path / "remote"
        remote_dir.mkdir()
        (remote_dir / ".bin" / "new-script").parent.mkdir(parents=True)
        (remote_dir / ".bin" / "new-script").write_bytes(b"#!/bin/bash\necho hi")
        (remote_dir / ".bin" / "new-script").chmod(0o755)

        monkeypatch.setattr("builtins.input", lambda _: "2")

        # WHEN
        placed = _place_new_remote_files(
            [".bin/new-script"], remote_dir, "dev-server", auto_yes=False
        )

        # THEN
        assert ".bin/new-script" in placed
        assert placed[".bin/new-script"] == "public"
        assert (repo_root / "bundles" / "dev-server" / ".bin/new-script.add").exists()

    def test_should_skip_all_with_auto_yes(self, tmp_path, monkeypatch):
        # GIVEN
        remote_dir = tmp_path / "remote"
        remote_dir.mkdir()
        (remote_dir / "file.txt").write_text("content")

        # WHEN
        placed = _place_new_remote_files(
            ["file.txt"], remote_dir, "dev-server", auto_yes=True
        )

        # THEN
        assert placed == {}

    def test_should_return_empty_for_no_files(self):
        # GIVEN / WHEN
        placed = _place_new_remote_files([], Path("/fake"), "dev-server", auto_yes=False)

        # THEN
        assert placed == {}

    def test_should_skip_individual_files(self, tmp_path, monkeypatch):
        # GIVEN
        repo_root = tmp_path / "dotfiles"
        (repo_root / "bundles" / "dev-server").mkdir(parents=True)
        self._patch_globals(monkeypatch, repo_root)

        remote_dir = tmp_path / "remote"
        remote_dir.mkdir()
        (remote_dir / "a.txt").write_text("content a")
        (remote_dir / "b.txt").write_text("content b")

        inputs = iter(["s", "2"])
        monkeypatch.setattr("builtins.input", lambda _: next(inputs))

        # WHEN
        placed = _place_new_remote_files(
            ["a.txt", "b.txt"], remote_dir, "dev-server", auto_yes=False
        )

        # THEN — a.txt skipped, b.txt placed
        assert "a.txt" not in placed
        assert "b.txt" in placed


# ============================================================================
# Sync Status
# ============================================================================


class TestReadLastSync:
    """Tests for reading the last entry of a bundle's deploy/pull log."""

    def _write_log(self, bundles_dir: Path, bundle: str, content: str) -> None:
        bundle_dir = bundles_dir / bundle
        bundle_dir.mkdir(parents=True, exist_ok=True)
        (bundle_dir / ".deploy.log").write_text(content)

    def test_read_last_sync_should_return_none_when_log_missing(self, mock_repo):
        # GIVEN a bundle directory with no deploy log
        (mock_repo.bundles_dir / "dev-server").mkdir(parents=True, exist_ok=True)

        # WHEN
        result = read_last_sync("dev-server", bundles_dir=mock_repo.bundles_dir)

        # THEN
        assert result is None

    def test_read_last_sync_should_return_none_when_log_empty(self, mock_repo):
        # GIVEN an empty deploy log
        self._write_log(mock_repo.bundles_dir, "dev-server", "")

        # WHEN
        result = read_last_sync("dev-server", bundles_dir=mock_repo.bundles_dir)

        # THEN
        assert result is None

    def test_read_last_sync_should_return_timestamp_and_action_of_last_entry(self, mock_repo):
        # GIVEN a log with several entries
        self._write_log(
            mock_repo.bundles_dir,
            "dev-server",
            "2026-05-18 04:14:30  deploy    1 file(s) synced\n"
            "2026-06-01 18:46:46  sync      11 pulled, 8 new file(s) placed\n",
        )

        # WHEN
        result = read_last_sync("dev-server", bundles_dir=mock_repo.bundles_dir)

        # THEN
        assert result is not None
        when, action = result
        assert when.strftime("%Y-%m-%d %H:%M:%S") == "2026-06-01 18:46:46"
        assert action == "sync"

    def test_read_last_sync_should_skip_malformed_trailing_lines(self, mock_repo):
        # GIVEN a log whose final lines are blank or unparseable
        self._write_log(
            mock_repo.bundles_dir,
            "dev-server",
            "2026-06-01 18:46:46  sync      11 pulled\n"
            "not-a-timestamp  garbage\n"
            "\n",
        )

        # WHEN
        result = read_last_sync("dev-server", bundles_dir=mock_repo.bundles_dir)

        # THEN the last *parseable* entry wins
        assert result is not None
        when, action = result
        assert when.strftime("%Y-%m-%d") == "2026-06-01"
        assert action == "sync"


class TestBundleSyncStatus:
    """Tests for computing sync freshness of a bundle."""

    def _write_log(self, bundles_dir: Path, bundle: str, content: str) -> None:
        bundle_dir = bundles_dir / bundle
        bundle_dir.mkdir(parents=True, exist_ok=True)
        (bundle_dir / ".deploy.log").write_text(content)

    def test_bundle_sync_status_should_report_days_since_last_sync(self, mock_repo):
        # GIVEN a sync 121 days before "now"
        self._write_log(
            mock_repo.bundles_dir, "dev-server", "2026-06-01 18:46:46  sync      11 pulled\n"
        )
        now = datetime(2026, 9, 30, 18, 46, 46, tzinfo=timezone.utc)

        # WHEN
        status = bundle_sync_status("dev-server", bundles_dir=mock_repo.bundles_dir, now=now)

        # THEN
        assert status.days_ago == 121
        assert status.action == "sync"

    def test_bundle_sync_status_should_flag_stale_when_beyond_threshold(self, mock_repo):
        # GIVEN a sync older than the staleness threshold
        self._write_log(
            mock_repo.bundles_dir, "dev-server", "2026-06-01 00:00:00  sync      11 pulled\n"
        )
        now = datetime(2026, 6, 20, 0, 0, 0, tzinfo=timezone.utc)

        # WHEN
        status = bundle_sync_status(
            "dev-server", bundles_dir=mock_repo.bundles_dir, now=now, stale_after_days=14
        )

        # THEN
        assert status.stale is True

    def test_bundle_sync_status_should_not_flag_fresh_sync_as_stale(self, mock_repo):
        # GIVEN a sync well inside the threshold
        self._write_log(
            mock_repo.bundles_dir, "dev-server", "2026-06-01 00:00:00  sync      11 pulled\n"
        )
        now = datetime(2026, 6, 3, 0, 0, 0, tzinfo=timezone.utc)

        # WHEN
        status = bundle_sync_status(
            "dev-server", bundles_dir=mock_repo.bundles_dir, now=now, stale_after_days=14
        )

        # THEN
        assert status.stale is False
        assert status.days_ago == 2

    def test_bundle_sync_status_should_report_never_synced_when_log_missing(self, mock_repo):
        # GIVEN a bundle that has never been deployed
        (mock_repo.bundles_dir / "nas").mkdir(parents=True, exist_ok=True)
        now = datetime(2026, 9, 30, tzinfo=timezone.utc)

        # WHEN
        status = bundle_sync_status("nas", bundles_dir=mock_repo.bundles_dir, now=now)

        # THEN
        assert status.last_sync is None
        assert status.days_ago is None
        assert status.stale is True


class TestFilterPathsByOnly:
    """Tests for restricting a pull to paths matching --only patterns."""

    def test_filter_paths_by_only_should_return_all_paths_when_no_patterns(self):
        # GIVEN no --only patterns
        paths = [".local/bin/nvc", ".config/nvim/init.lua", ".zshrc"]

        # WHEN
        result = filter_paths_by_only(paths, [])

        # THEN
        assert result == paths

    def test_filter_paths_by_only_should_keep_only_matching_paths(self):
        # GIVEN a mix of paths and one pattern
        paths = [".local/bin/nvc", ".config/nvim/init.lua", ".zshrc"]

        # WHEN
        result = filter_paths_by_only(paths, [".local/bin/*"])

        # THEN
        assert result == [".local/bin/nvc"]

    def test_filter_paths_by_only_should_match_directory_patterns_recursively(self):
        # GIVEN a trailing-slash directory pattern
        paths = [
            ".config/nvim/init.lua",
            ".config/nvim/lua/plugins/review.lua",
            ".config/starship.toml",
        ]

        # WHEN
        result = filter_paths_by_only(paths, [".config/nvim/"])

        # THEN nested files are included too
        assert result == [".config/nvim/init.lua", ".config/nvim/lua/plugins/review.lua"]

    def test_filter_paths_by_only_should_accept_multiple_patterns(self):
        # GIVEN two patterns
        paths = [".local/bin/nvc", ".config/nvim/init.lua", ".zshrc"]

        # WHEN
        result = filter_paths_by_only(paths, [".local/bin/*", ".zshrc"])

        # THEN
        assert result == [".local/bin/nvc", ".zshrc"]

    def test_filter_paths_by_only_should_return_empty_when_nothing_matches(self):
        # GIVEN a pattern matching none of the paths
        paths = [".local/bin/nvc", ".zshrc"]

        # WHEN
        result = filter_paths_by_only(paths, [".config/ghostty/*"])

        # THEN
        assert result == []

    def test_filter_paths_by_only_should_preserve_input_order(self):
        # GIVEN paths in a deliberate order
        paths = [".local/bin/zzz", ".local/bin/aaa", ".local/bin/mmm"]

        # WHEN
        result = filter_paths_by_only(paths, [".local/bin/"])

        # THEN order is unchanged, not sorted
        assert result == [".local/bin/zzz", ".local/bin/aaa", ".local/bin/mmm"]


class TestComputeDeployExcludes:
    """Tests for which files are held back from the push phase of a sync."""

    def test_compute_deploy_excludes_should_hold_back_remote_changed_files(self):
        # GIVEN files that changed on the remote, conflict, or have no manifest
        remote_only = [".zshrc"]
        conflicts = [".tmux.conf"]
        no_manifest = [".vimrc"]

        # WHEN not forcing
        result = compute_deploy_excludes(remote_only, conflicts, no_manifest, push_force=False)

        # THEN all three are held back so the push cannot clobber them
        assert sorted(result) == [".tmux.conf", ".vimrc", ".zshrc"]

    def test_compute_deploy_excludes_should_return_empty_when_forcing(self):
        # GIVEN the same remote-changed files
        remote_only = [".zshrc"]
        conflicts = [".tmux.conf"]
        no_manifest = [".vimrc"]

        # WHEN forcing the push
        result = compute_deploy_excludes(remote_only, conflicts, no_manifest, push_force=True)

        # THEN nothing is held back
        assert result == []

    def test_compute_deploy_excludes_should_be_empty_when_nothing_changed_remotely(self):
        # GIVEN no remote-side changes
        # WHEN
        result = compute_deploy_excludes([], [], [], push_force=False)

        # THEN
        assert result == []

    def test_compute_deploy_excludes_should_hold_back_every_file_outside_only(self):
        # GIVEN a sync restricted to one file, the remote-changed lists narrowed to it (2026-12-03:
        # the push then sent the whole package, 80 files over newer remote copies)
        package = [".zshrc", ".local/bin/agent-notify", ".config/agent-sessions/jump-link"]

        # WHEN
        result = compute_deploy_excludes(
            [], [], [], push_force=False, package_files=package, only=[".config/agent-sessions/jump-link"]
        )

        # THEN only that file can go out
        assert sorted(result) == [".local/bin/agent-notify", ".zshrc"]

    def test_compute_deploy_excludes_should_hold_back_files_outside_only_even_when_forcing(self):
        # GIVEN a forced push restricted to .local/bin/
        package = [".zshrc", ".local/bin/agent-notify"]

        # WHEN
        result = compute_deploy_excludes(
            [".local/bin/agent-notify"], [], [], push_force=True, package_files=package, only=[".local/bin/"]
        )

        # THEN forcing overwrites within --only, never outside it
        assert result == [".zshrc"]


# ============================================================================
# Deployer: riding an SSH master opened outside the sync
# ============================================================================


RIDDEN = "/tmp/ssh-ctrl-me@host.example"


class FakeRun:
    """Stands in for subprocess.run: records each command, answers with `returncode`."""

    def __init__(self, returncode: int = 0):
        self.returncode = returncode
        self.calls: List[List[str]] = []

    def __call__(self, cmd: List[str], **kwargs) -> subprocess.CompletedProcess:
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, self.returncode, "", "")


class TestDeployerControlPath:
    """Tests for `control_path`: the sync rides a master it didn't open (tmux-remote's)."""

    def test_start_multiplexing_should_ride_the_master_when_it_is_alive(self, monkeypatch):
        # GIVEN a destination with a control path, and a live master there
        run = FakeRun(returncode=0)
        monkeypatch.setattr(dotfiles_bundle.subprocess, "run", run)
        deployer = Deployer(Destination(name="d", target="me@host.example:~", control_path=RIDDEN))

        # WHEN
        started = deployer.start_multiplexing()

        # THEN it only checks that master, and every later ssh call rides it without prompting
        assert started
        assert run.calls == [["ssh", "-O", "check", "-o", f"ControlPath={RIDDEN}", "me@host.example"]]
        assert deployer._ssh_opts() == [
            "-o", f"ControlPath={RIDDEN}", "-o", "ControlMaster=no", "-o", "BatchMode=yes",
        ]

    def test_start_multiplexing_should_stop_with_how_to_open_it_when_the_master_is_down(
        self, monkeypatch, capsys
    ):
        # GIVEN no live master at the control path
        run = FakeRun(returncode=255)
        monkeypatch.setattr(dotfiles_bundle.subprocess, "run", run)
        deployer = Deployer(Destination(name="d", target="me@host.example:~", control_path=RIDDEN))

        # WHEN
        with pytest.raises(SystemExit):
            deployer.start_multiplexing()

        # THEN it says how to open it, and opened no connection of its own
        err = capsys.readouterr().err
        assert RIDDEN in err
        assert "Open it first" in err
        assert len(run.calls) == 1

    def test_stop_multiplexing_should_leave_a_ridden_master_open(self, monkeypatch):
        # GIVEN a sync riding a live master
        run = FakeRun(returncode=0)
        monkeypatch.setattr(dotfiles_bundle.subprocess, "run", run)
        deployer = Deployer(Destination(name="d", target="me@host.example:~", control_path=RIDDEN))
        deployer.start_multiplexing()
        run.calls.clear()

        # WHEN
        deployer.stop_multiplexing()

        # THEN the master stays up for its owner
        assert run.calls == []

    def test_start_multiplexing_should_open_its_own_master_without_a_control_path(self, monkeypatch):
        # GIVEN a destination without a control path
        run = FakeRun(returncode=0)
        monkeypatch.setattr(dotfiles_bundle.subprocess, "run", run)
        deployer = Deployer(Destination(name="d", target="me@host.example:~"))

        # WHEN
        deployer.start_multiplexing()

        # THEN it opens its own master, as before
        assert run.calls[0][:2] == ["ssh", "-fNM"]

    def test_load_destination_should_read_the_control_path(self, tmp_path):
        # GIVEN a destination file with a control path
        (tmp_path / "b").mkdir()
        (tmp_path / "b" / "destination.private").write_text(
            f'target = "me@host.example:~"\ncontrol_path = "{RIDDEN}"\n'
        )

        # WHEN
        dest = load_destination_for_bundle("b", bundles_dir=tmp_path)

        # THEN
        assert dest.control_path == RIDDEN
