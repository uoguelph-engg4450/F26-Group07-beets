"""The `write` command: write tag information to files."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Protocol

from beets import library, logging, ui
from beets.exceptions import UserError
from beets.util import syspath

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets.library import Library


# Global logger.
log = logging.getLogger("beets")


class WriteCLIOpts(Protocol):
    fields: list[str] | None
    exclude_fields: list[str] | None
    force: bool
    pretend: bool


def write_items(
    lib: Library,
    query: Sequence[str],
    pretend: bool,
    force: bool,
    fields: Sequence[str] | None = None,
    exclude_fields: Sequence[str] | None = None,
) -> None:
    """Write tag information from the database to the respective files
    in the filesystem.

    :param fields: The fields to write. If not specified, all fields are
    written. Tags that are not selected are left unchanged in the file.
    :param exclude_fields: Fields to leave unchanged in the file.
        Exclusions take priority over selected fields.
    """
    # Validate user-specified fields before processing any files.
    requested_fields = list(fields or []) + list(exclude_fields or [])

    for field in requested_fields:
        if field not in library.Item._media_tag_fields:
            if field in library.Item._field_names:
                raise UserError(
                    f"Field '{field}' cannot be written to music files."
                )
            raise UserError(
                f"Unknown field '{field}'. "
                "Run 'beet fields' to see available fields."
            )
    write_fields: Sequence[str] | None = (
        list(dict.fromkeys(fields)) if fields is not None else None
    )

    if exclude_fields:
        excluded = set(exclude_fields)
        available_fields = (
            write_fields
            if write_fields is not None
            else library.Item._media_tag_fields
        )
        write_fields = [
            field for field in available_fields if field not in excluded
        ]

    compare_fields = (
        write_fields
        if write_fields is not None
        else library.Item._media_tag_fields
    )

    items = lib.items(query)

    if not items:
        raise UserError("No matching items to write.")

    for item in items:
        # Item deleted?
        if not os.path.exists(syspath(item.path)):
            log.info("missing file: {.filepath}", item)
            continue

        # Get an Item object reflecting the "clean" (on-disk) state.
        try:
            clean_item = library.Item.from_path(item.path)
        except library.ReadError as exc:
            log.error("error reading {.filepath}: {}", item, exc)
            continue

        # Check for and display changes.
        changed = ui.show_model_changes(item, clean_item, compare_fields, force)
        if (changed or force) and not pretend and write_fields != []:
            # We use `try_sync` here to keep the mtime up to date in the
            # database.
            item.try_sync(True, False, fields=write_fields)


def write_func(lib: Library, opts: WriteCLIOpts, args: list[str]) -> None:
    write_items(
        lib, args, opts.pretend, opts.force, opts.fields, opts.exclude_fields
    )


write_cmd = ui.Subcommand("write", help="write tag information to files")
write_cmd.parser.add_option(
    "-p",
    "--pretend",
    action="store_true",
    default=False,
    help="show all changes but do nothing",
)
write_cmd.parser.add_option(
    "-f",
    "--force",
    action="store_true",
    default=False,
    help="write tags even if the existing tags match the database",
)
write_cmd.parser.add_option(
    "-F",
    "--field",
    default=None,
    action="append",
    dest="fields",
    help="list of fields to write",
)
write_cmd.parser.add_option(
    "-e",
    "--exclude-field",
    default=None,
    action="append",
    dest="exclude_fields",
    help="list of fields to exclude from writing",
)
write_cmd.func = write_func
