"""modules/installer.py: the ExifTool download and what is taken over from the old installers."""

import builtins
import hashlib
import io
import os
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules import installer

NAME = "exiftool-13.71_64"


def _zip(*names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name in names:
            archive.writestr(name, "new")
    return data.getvalue()


@pytest.fixture
def program(tmp_path, monkeypatch):
    """An empty program folder and home folder; every question is an error unless the test answers it."""
    root = tmp_path / "Fotos [2024]" / "renamepy"
    menu = tmp_path / "share" / "applications"
    for folder in (root, menu, tmp_path / "share" / "icons"):
        folder.mkdir(parents=True)
    monkeypatch.setattr(installer, "ROOT", root)
    monkeypatch.setattr(installer, "DOWNLOAD", root / "temp_download")
    monkeypatch.setattr(installer, "OLD_ENVIRONMENT", root / "renamepy")
    monkeypatch.setattr(installer, "OLD_MENU_ENTRY", menu / "renamepy.desktop")
    monkeypatch.setattr(installer, "OLD_ICON", tmp_path / "share" / "icons" / "renamepy.png")
    monkeypatch.setattr(installer, "find_exiftool_path", lambda: "/usr/bin/exiftool")
    monkeypatch.delenv("LAUNCHER_YES", raising=False)
    _answer(monkeypatch)
    return root


def _answer(monkeypatch, *answers):
    """Answer the questions one after the other; an exception is raised instead."""
    remaining = list(answers)

    def fake_input(prompt):
        assert remaining, f"unexpected question: {prompt}"
        answer = remaining.pop(0)
        if isinstance(answer, type):
            raise answer
        return answer

    monkeypatch.setattr(builtins, "input", fake_input)
    return remaining


def _serve(monkeypatch, archive, checksum=None):
    """exiftool.org and SourceForge."""
    checksum = checksum or hashlib.sha256(archive).hexdigest()
    pages = {
        installer.CHECKSUMS: (
            f"SHA2-256(exiftool-13.71_32.zip)= {'0' * 64}\nSHA2-256({NAME}.zip)= {checksum}\nSHA1({NAME}.zip)= 1\n"
        ).encode(),
        installer.ARCHIVE.format(NAME): archive,
    }
    monkeypatch.setattr(installer, "_get", pages.__getitem__)


def _old_environment(root):
    (root / "renamepy").mkdir()
    (root / "renamepy" / "pyvenv.cfg").touch()
    return root / "renamepy"


class TestDownload:

    def test_replaces_what_an_interruption_has_left(self, program, monkeypatch):
        _serve(monkeypatch, _zip(f"{NAME}/exiftool(-k).exe", f"{NAME}/exiftool_files/lib"))
        for leftover in (program / NAME, program / "temp_download" / NAME):
            leftover.mkdir(parents=True)
            (leftover / "half").touch()

        installer.download_exiftool()

        assert sorted(p.name for p in (program / NAME).iterdir()) == ["exiftool(-k).exe", "exiftool_files"]
        assert not (program / "temp_download").exists()

    def test_wrong_checksum_is_not_unpacked(self, program, monkeypatch):
        _serve(monkeypatch, _zip(f"{NAME}/exiftool(-k).exe"), checksum="f" * 64)
        with pytest.raises(ValueError, match="checksum"):
            installer.download_exiftool()
        assert list(program.iterdir()) == []

    def test_missing_checksum(self, program, monkeypatch):
        monkeypatch.setattr(installer, "_get", lambda url: b"<html>moved</html>")
        with pytest.raises(ValueError, match="no checksum"):
            installer.download_exiftool()

    def test_nothing_is_written_outside_of_the_folder(self, program, tmp_path, monkeypatch):
        _serve(monkeypatch, _zip("../../evil", f"{tmp_path}/evil", f"{NAME}/exiftool(-k).exe"))
        installer.download_exiftool()
        assert not list(tmp_path.rglob("evil"))
        assert (program / NAME / "exiftool(-k).exe").exists()


class TestSetup:

    @pytest.fixture
    def windows_without_exiftool(self, program, monkeypatch):
        """Returns the list of downloads."""
        done = []
        # Not os.name itself, on which pathlib depends
        monkeypatch.setattr(installer, "os", type("os", (), {"name": "nt", "environ": os.environ}))
        monkeypatch.setattr(installer, "find_exiftool_path", lambda: "exiftool.exe" if done else None)
        monkeypatch.setattr(installer, "download_exiftool", lambda: done.append(1))
        return done

    @pytest.mark.parametrize("answer, downloads", [("", [1]), ("n", []), (EOFError, [])])
    def test_windows_asks_before_the_download(self, windows_without_exiftool, monkeypatch, capsys, answer, downloads):
        _answer(monkeypatch, answer)
        installer.setup()
        assert windows_without_exiftool == downloads
        assert ("[OK] ExifTool: exiftool.exe" in capsys.readouterr().out) == bool(downloads)

    def test_yes_asks_nothing(self, windows_without_exiftool, program, monkeypatch):
        old = _old_environment(program)
        monkeypatch.setenv("LAUNCHER_YES", "1")
        installer.setup()
        assert windows_without_exiftool == [1]
        assert not old.exists()

    def test_other_systems_get_a_hint(self, program, monkeypatch, capsys):
        monkeypatch.setattr(installer, "find_exiftool_path", lambda: None)
        monkeypatch.setattr(installer, "download_exiftool", lambda: pytest.fail("this is for Windows"))
        monkeypatch.setattr(installer, "os", type("os", (), {"name": "posix", "environ": os.environ}))
        installer.setup()
        assert "https://exiftool.org/install.html" in capsys.readouterr().out

    def test_old_menu_entry_gets_the_name_the_launcher_uses(self, program):
        installer.OLD_MENU_ENTRY.write_text(f"Name=RenamePy\nPath={program}\n")
        installer.setup()
        assert [p.name for p in installer.OLD_MENU_ENTRY.parent.iterdir()] == ["RenamePy.desktop"]

    def test_old_menu_entry_of_another_copy_keeps_its_name(self, program):
        installer.OLD_MENU_ENTRY.write_text(f"Path={program}-2\n")
        installer.setup()
        assert installer.OLD_MENU_ENTRY.exists()

    @pytest.mark.parametrize("answer, stays", [("maybe", False), ("n", True), (EOFError, True)])
    def test_old_environment(self, program, monkeypatch, answer, stays):
        old = _old_environment(program)
        remaining = _answer(monkeypatch, answer, "y")
        installer.setup()
        assert old.exists() == stays
        assert bool(remaining) == stays  # "maybe" is asked again

    def test_other_folder_called_renamepy_is_left_alone(self, program):
        (program / "renamepy").mkdir()
        installer.setup()
        assert (program / "renamepy").exists()


class TestUninstall:

    def test_removes_what_was_installed(self, program, monkeypatch):
        old = _old_environment(program)
        (program / NAME).mkdir()
        photo = program / "exiftool-photos"
        photo.mkdir()
        installer.OLD_MENU_ENTRY.write_text(f"Path={program}\n")
        installer.OLD_ICON.touch()
        _answer(monkeypatch, "y", "y")

        installer.uninstall()

        assert not old.exists() and not (program / NAME).exists()
        assert photo.exists()
        assert not installer.OLD_MENU_ENTRY.exists() and not installer.OLD_ICON.exists()

    @pytest.mark.parametrize("folder", ["/somewhere/else", "{program}-2"])
    def test_menu_entry_of_another_copy_stays(self, program, folder):
        installer.OLD_MENU_ENTRY.write_text(f"Path={folder.format(program=program)}\n")
        installer.OLD_ICON.touch()
        installer.uninstall()
        assert installer.OLD_MENU_ENTRY.exists() and installer.OLD_ICON.exists()

    def test_ctrl_c_at_the_last_question_deletes_nothing(self, program, monkeypatch):
        old = _old_environment(program)
        (program / NAME).mkdir()
        _answer(monkeypatch, "y", KeyboardInterrupt)
        monkeypatch.setattr(sys, "argv", ["installer", "uninstall"])
        assert installer.main() == 1
        assert old.exists() and (program / NAME).exists()


def test_errors_are_shown_without_a_traceback(program, monkeypatch, capsys):
    def offline():
        raise OSError("no connection")

    monkeypatch.setattr(installer, "setup", offline)
    monkeypatch.setattr(sys, "argv", ["installer", "setup"])
    assert installer.main() == 1
    assert "[!] That did not work: no connection" in capsys.readouterr().out


def test_exiftool_of_arch_linux_is_found_without_path(monkeypatch):
    from modules import exif_processor

    if not Path("/usr/bin/vendor_perl/exiftool").exists():
        pytest.skip("only on Arch Linux")
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setattr(exif_processor.glob, "glob", lambda pattern: [])
    assert exif_processor.find_exiftool_path() == "/usr/bin/vendor_perl/exiftool"
