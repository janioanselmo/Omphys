"""Remove the older interfaces as the window does, with a file of the user in one of them.

For the test of the Windows installer: the Python of the installed program runs it, with the
published versions installed beside it (.github/workflows/installer-windows.yml).

    python installer/constructor/smoke_remove_old.py <documents-folder>
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from omphys_gui.update import old_versions, uninstaller


def main() -> None:
    """Check what is found, remove it and check that only the program itself remains."""
    documents = Path(sys.argv[1])
    here = Path(sys.prefix)
    assert old_versions.interface_files(here) == (), old_versions.interface_files(here)[:20]
    # The version of a pull request is the last published one, which is to be removed too.
    found = old_versions.old_interfaces(old_versions.interfaces(), "999.0.0", here)
    print(*found, sep="\n")
    assert [item.version for item in found] == ["1.3.1", "1.4.0"]
    for item in found:
        start = time.monotonic()
        assert old_versions.interface_files(item.folder) == ()
        print(f"{item.version}: looked for files in {time.monotonic() - start:.0f} s")
        assert not old_versions.interface_in_use(item.folder)
    model = found[0].folder / "meus casos" / "simulação.yaml"
    model.parent.mkdir()
    model.write_text("name: mine", encoding="utf-8")

    # What a window leaves if it is killed as it starts the uninstaller: a process that never
    # runs. It holds the folder, and no removal could end.
    program = found[1].folder / old_versions.UNINSTALLER
    suspended = 0x4
    stuck = subprocess.Popen([program, "/S"], creationflags=suspended)
    time.sleep(uninstaller.NEVER_RAN_AFTER + 1)

    for item in found:
        start = time.monotonic()
        done = old_versions.remove_interface(item, documents)
        print(done, f"{time.monotonic() - start:.0f} s")
        assert done.kept is None
        assert not item.folder.exists()
        assert (done.copies is not None) == (item is found[0])
    assert stuck.poll() is not None
    copy = documents / "Omphys" / "from-1.3.1" / "meus casos" / "simulação.yaml"
    assert copy.read_text(encoding="utf-8") == "name: mine"
    rest = [item.folder for item in old_versions.interfaces()]
    assert rest == [here], rest


if __name__ == "__main__":
    main()
