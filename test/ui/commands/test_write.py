import os
from unittest.mock import Mock

import pytest
from mediafile import MediaFile

from beets.exceptions import UserError
from beets.test.helper import BeetsTestCase, IOMixin, PluginTestCase
from beets.ui.commands import write as write_command
from beets.ui.commands.write import write_cmd


class WriteTest(IOMixin, BeetsTestCase):
    def write_cmd(self, *args):
        return self.run_with_output("write", *args)

    def test_update_mtime(self):
        item = self.add_item_fixture()
        item["title"] = "a new title"
        item.store()

        item = self.lib.items().get()
        assert item.mtime == 0

        self.write_cmd()
        item = self.lib.items().get()
        assert item.mtime == item.current_mtime()

    def test_non_metadata_field_unchanged(self):
        """Changing a non-"tag" field like `bitrate` and writing should
        have no effect.
        """
        # An item that starts out "clean".
        item = self.add_item_fixture()
        item.read()

        # ... but with a mismatched bitrate.
        item.bitrate = 123
        item.store()

        output = self.write_cmd()

        assert output == ""

    def test_write_metadata_field(self):
        item = self.add_item_fixture()
        item.read()
        old_title = item.title

        item.title = "new title"
        item.store()

        output = self.write_cmd()

        assert f"{old_title} -> new title" in output


# Values every test item starts with, in both the library and the file.
ORIGINAL = {
    "title": "old title",
    "artist": "old artist",
    "year": 2001,
    "comments": "my own comments",
}

# New values that are changed in the library only, so the file is out of
# date for all of these fields at the start of each test.
CHANGED = {
    "title": "new title",
    "artist": "new artist",
    "year": 2020,
    "comments": "comments from beets",
}

OLD_MTIME = 1_000_000_000


class SelectiveWriteHelper(IOMixin):
    """Shared setup for the selective write tests (issue #3720)."""

    def write_cmd(self, *args):
        return self.run_with_output("write", *args)

    def add_synced_item(self, **values):
        """Add an item whose file tags match the library exactly."""
        item = self.add_item_fixture(**{**ORIGINAL, **values})
        item.write()
        item.store()
        # Give the file an old mtime so we can tell if it is rewritten.
        os.utime(item.filepath, (OLD_MTIME, OLD_MTIME))
        return item

    def change_in_library(self, item, **values):
        """Change values in the library without touching the file."""
        for key, value in values.items():
            item[key] = value
        item.store()

    def file_tags(self, item):
        mf = MediaFile(item.filepath)
        return {field: getattr(mf, field) for field in ORIGINAL}

    def file_was_written(self, item):
        return os.path.getmtime(item.filepath) != OLD_MTIME

    @staticmethod
    def changed_fields(output):
        """Field names listed in the change output, e.g. `  year: 2001 ->
        2020` gives `year`.
        """
        return {
            line.strip().split(":", 1)[0]
            for line in output.splitlines()
            if line.startswith("  ") and "->" in line
        }


class WriteSelectedFieldsTest(SelectiveWriteHelper, BeetsTestCase):
    """Functionality 1: `beet write -F FIELD` writes only chosen fields."""

    def test_write_one_field(self):
        """FR1, AT1: only the selected field is written to the file."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-F", "year")

        assert self.file_tags(item) == {**ORIGINAL, "year": 2020}

    def test_long_option(self):
        """FR1: `--field` works the same as `-F`."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("--field", "year")

        assert self.file_tags(item) == {**ORIGINAL, "year": 2020}

    def test_write_several_fields(self):
        """FR1: `-F` can be repeated to select several fields."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-F", "year", "-F", "title")

        assert self.file_tags(item) == {
            **ORIGINAL,
            "year": 2020,
            "title": "new title",
        }

    def test_repeated_field_listed_once(self):
        """Naming the same field twice only shows and writes it once."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        output = self.write_cmd("-F", "year", "-F", "year")

        assert output.count("year:") == 1
        assert self.file_tags(item) == {**ORIGINAL, "year": 2020}

    def test_library_keeps_all_values(self):
        """G3: the library keeps the full metadata after a selective write."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-F", "year")

        stored = self.lib.items().get()
        assert {field: stored[field] for field in CHANGED} == CHANGED

    def test_output_lists_only_selected_fields(self):
        """The change list only mentions the selected fields."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        output = self.write_cmd("-F", "year")

        assert self.changed_fields(output) == {"year"}

    def test_pretend_shows_selected_fields_only(self):
        """FR6, AT3: `-p` lists the selected fields and writes nothing."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        output = self.write_cmd("-F", "year", "-p")

        assert self.changed_fields(output) == {"year"}
        assert self.file_tags(item) == ORIGINAL
        assert not self.file_was_written(item)

    def test_skip_when_selected_field_matches(self):
        """FR7, AT6, QR5: a file is not rewritten when only unselected
        fields differ.
        """
        item = self.add_synced_item()
        self.change_in_library(item, title="new title")

        output = self.write_cmd("-F", "year")

        assert output == ""
        assert not self.file_was_written(item)

    def test_force_writes_selected_field(self):
        """FR7, UC5: `-f` rewrites the selected field even with no change,
        and still leaves the other fields alone.
        """
        item = self.add_synced_item()
        self.change_in_library(item, title="new title")

        self.write_cmd("-F", "year", "-f")

        assert self.file_was_written(item)
        assert self.file_tags(item) == ORIGINAL

    def test_updates_library_mtime(self):
        """The library's mtime matches the file after a selective write."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-F", "year")

        stored = self.lib.items().get()
        assert stored.mtime == stored.current_mtime()

    def test_query_limits_items(self):
        """FR8: a query targets only the matching items."""
        first = self.add_synced_item(album="first album")
        second = self.add_synced_item(album="second album")
        self.change_in_library(first, **CHANGED)
        self.change_in_library(second, **CHANGED)

        self.write_cmd("-F", "year", "album:first album")

        assert self.file_tags(first) == {**ORIGINAL, "year": 2020}
        assert self.file_tags(second) == ORIGINAL

    def test_no_matching_items(self):
        """UC1 E2: an empty query result gives an error."""
        self.add_synced_item()

        with pytest.raises(UserError, match="No matching items to write"):
            self.write_cmd("-F", "year", "title:nothing matches")

    def test_missing_file_is_skipped(self):
        """UC1 E3: a missing file is skipped and other items still write."""
        missing = self.add_synced_item(album="missing")
        present = self.add_synced_item(album="present")
        self.change_in_library(missing, **CHANGED)
        self.change_in_library(present, **CHANGED)
        os.remove(missing.filepath)

        self.write_cmd("-F", "year")

        assert self.file_tags(present) == {**ORIGINAL, "year": 2020}

    def test_unreadable_file_is_skipped(self):
        """UC1 E3: a file that cannot be read is skipped and other items
        still write.
        """
        broken = self.add_synced_item(album="broken")
        present = self.add_synced_item(album="present")
        self.change_in_library(broken, **CHANGED)
        self.change_in_library(present, **CHANGED)
        with open(broken.filepath, "wb") as f:
            f.write(b"not an audio file")

        self.write_cmd("-F", "year")

        assert self.file_tags(present) == {**ORIGINAL, "year": 2020}

    def test_without_option_writes_all_fields(self):
        """FR4, AT5, QR3: without `-F`, every field is written as before."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd()

        assert self.file_tags(item) == CHANGED


class WriteSelectedFieldsPluginTest(SelectiveWriteHelper, PluginTestCase):
    """QR1: a plugin listening to `write` cannot change unselected tags."""

    plugin = "zero"
    preload_plugin = False

    def test_zero_plugin_does_not_clear_unselected_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, year=2020)

        with self.configure_plugin({"fields": ["comments"]}):
            self.write_cmd("-F", "year")

        assert self.file_tags(item) == {**ORIGINAL, "year": 2020}

    def test_zero_plugin_still_clears_selected_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, year=2020)

        with self.configure_plugin({"fields": ["comments"]}):
            self.write_cmd("-F", "year", "-F", "comments", "-f")

        assert self.file_tags(item) == {
            **ORIGINAL,
            "year": 2020,
            "comments": None,
        }


@pytest.mark.skipif(
    not write_cmd.parser.has_option("--exclude-field"),
    reason="Functionality 2 (-e/--exclude-field) is not merged yet",
)
class WriteExcludeFieldsTest(SelectiveWriteHelper, BeetsTestCase):
    """Functionality 2: `beet write -e FIELD` skips chosen fields."""

    def test_exclude_one_field(self):
        """FR2, AT2: every field is written except the excluded one."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-e", "comments")

        assert self.file_tags(item) == {
            **CHANGED,
            "comments": ORIGINAL["comments"],
        }

    def test_long_option(self):
        """FR2: `--exclude-field` works the same as `-e`."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("--exclude-field", "comments")

        assert self.file_tags(item) == {
            **CHANGED,
            "comments": ORIGINAL["comments"],
        }

    def test_exclude_several_fields(self):
        """FR2: `-e` can be repeated."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-e", "comments", "-e", "artist")

        assert self.file_tags(item) == {
            **CHANGED,
            "comments": ORIGINAL["comments"],
            "artist": ORIGINAL["artist"],
        }

    def test_combine_with_field(self):
        """FR3: `-F` fields minus `-e` fields are written."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-F", "year", "-F", "title", "-e", "title")

        assert self.file_tags(item) == {**ORIGINAL, "year": 2020}

    def test_skip_when_only_excluded_field_changed(self):
        """FR7: a file is not rewritten if only excluded fields differ."""
        item = self.add_synced_item()
        self.change_in_library(item, comments="comments from beets")

        output = self.write_cmd("-e", "comments")

        assert output == ""
        assert not self.file_was_written(item)

    def test_pretend_hides_excluded_field(self):
        """FR6: `-p` does not list excluded fields and writes nothing."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        output = self.write_cmd("-e", "comments", "-p")

        assert self.changed_fields(output) == {"title", "artist", "year"}
        assert self.file_tags(item) == ORIGINAL
        assert not self.file_was_written(item)

    def test_library_keeps_excluded_value(self):
        """G3: the library keeps the excluded value."""
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-e", "comments")

        stored = self.lib.items().get()
        assert stored.comments == CHANGED["comments"]

    def test_repeated_excluded_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-e", "comments", "-e", "comments")

        assert self.file_tags(item) == {
            **CHANGED,
            "comments": ORIGINAL["comments"],
        }

    def test_all_selected_fields_excluded(self):
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-F", "year", "-e", "year", "-f")

        assert self.file_tags(item) == ORIGINAL
        assert not self.file_was_written(item)

    def test_force_preserves_excluded_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        self.write_cmd("-e", "comments", "-f")

        assert self.file_tags(item) == {
            **CHANGED,
            "comments": ORIGINAL["comments"],
        }
        assert self.file_was_written(item)


class WriteFieldValidationTest(SelectiveWriteHelper, BeetsTestCase):
    """FR5, UC6: reject invalid fields before modifying music files."""

    def test_unknown_selected_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        with pytest.raises(UserError, match="Unknown field 'yaer'"):
            self.write_cmd("-F", "yaer")

        assert self.file_tags(item) == ORIGINAL
        assert not self.file_was_written(item)

    def test_library_only_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        with pytest.raises(UserError, match="Field 'path' cannot be written"):
            self.write_cmd("-F", "path")

        assert self.file_tags(item) == ORIGINAL
        assert not self.file_was_written(item)

    def test_unknown_excluded_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        with pytest.raises(UserError, match="Unknown field 'yaer'"):
            self.write_cmd("-e", "yaer")

        assert self.file_tags(item) == ORIGINAL
        assert not self.file_was_written(item)

    def test_invalid_field_with_valid_field(self):
        item = self.add_synced_item()
        self.change_in_library(item, **CHANGED)

        with pytest.raises(UserError, match="Unknown field 'yaer'"):
            self.write_cmd("-F", "year", "-F", "yaer")

        assert self.file_tags(item) == ORIGINAL
        assert not self.file_was_written(item)


def setup_write(monkeypatch, *, changed=True):
    item = Mock(path="track.mp3", filepath="track.mp3")
    clean_item = Mock()
    lib = Mock()
    lib.items.return_value = [item]
    show_changes = Mock(return_value=changed)

    monkeypatch.setattr(write_command.os.path, "exists", lambda _: True)
    monkeypatch.setattr(
        write_command.library.Item,
        "from_path",
        Mock(return_value=clean_item),
    )
    monkeypatch.setattr(write_command.ui, "show_model_changes", show_changes)
    return lib, item, clean_item, show_changes


def test_write_items_deduplicates_fields_and_applies_exclusions(monkeypatch):
    lib, item, clean_item, show_changes = setup_write(monkeypatch)

    write_command.write_items(
        lib,
        ["title:track"],
        pretend=False,
        force=False,
        fields=["title", "year", "title"],
        exclude_fields=["title"],
    )

    show_changes.assert_called_once_with(item, clean_item, ["year"], False)
    item.try_sync.assert_called_once_with(True, False, fields=["year"])


@pytest.mark.parametrize(
    "changed,force,pretend,should_write",
    [
        (True, False, False, True),
        (True, False, True, False),
        (False, False, False, False),
        (False, True, False, True),
    ],
)
def test_write_items_only_writes_when_needed(
    monkeypatch, changed, force, pretend, should_write
):
    lib, item, clean_item, show_changes = setup_write(
        monkeypatch, changed=changed
    )

    write_command.write_items(
        lib, [], pretend=pretend, force=force, fields=["title"]
    )

    show_changes.assert_called_once_with(item, clean_item, ["title"], force)
    if should_write:
        item.try_sync.assert_called_once_with(True, False, fields=["title"])
    else:
        item.try_sync.assert_not_called()


def test_write_items_does_not_write_when_all_fields_are_excluded(monkeypatch):
    lib, item, clean_item, show_changes = setup_write(monkeypatch)

    write_command.write_items(
        lib,
        [],
        pretend=False,
        force=True,
        fields=["title"],
        exclude_fields=["title"],
    )

    show_changes.assert_called_once_with(item, clean_item, [], True)
    item.try_sync.assert_not_called()


def test_write_items_rejects_invalid_fields_before_querying_library():
    lib = Mock()

    with pytest.raises(UserError, match="Field 'path' cannot be written"):
        write_command.write_items(lib, [], False, False, fields=["path"])

    lib.items.assert_not_called()


def test_write_items_rejects_empty_query_results():
    lib = Mock()
    lib.items.return_value = []

    with pytest.raises(UserError, match="No matching items to write"):
        write_command.write_items(lib, [], False, False)
