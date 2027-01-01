import json
import os
import stat

import pytest

from rowkite.cli import main


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_export_permissions_follow_umask(tmp_path):
    out = tmp_path / "a.json"
    old = os.umask(0o022)
    try:
        assert main(["--demo", "-o", str(out)]) == 0
        assert stat.S_IMODE(out.stat().st_mode) == 0o644
        out.chmod(0o640)
        assert main(["--demo", "-o", str(out), "--force"]) == 0
        assert stat.S_IMODE(out.stat().st_mode) == 0o640
    finally:
        os.umask(old)


def test_existing_file_needs_force(tmp_path, capsys):
    out = tmp_path / "a.json"
    out.write_text("keep")
    assert main(["--demo", "-o", str(out)]) == 2
    assert out.read_text() == "keep"
    assert "--force" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [out]


@pytest.mark.parametrize("name", ["a.json", "a.jsonl"])
def test_reviewed_reopens_json_and_json_lines(tmp_path, capsysbinary, name):
    path = tmp_path / name
    assert main(["--demo", "-o", str(path)]) == 0
    assert main(["--reviewed", str(path), "-f", "json"]) == 0
    assert len(json.loads(capsysbinary.readouterr().out)["tables"]) == 2


@pytest.mark.parametrize(
    "text, message",
    [
        ("[]", "schema 2"),
        ("nope", "not valid JSON"),
        ('{"schema_version": 2}', "no tables list"),
        ('{"schema_version": 2, "tables": [{}]}', "missing 'sources'"),
    ],
)
def test_bad_reviewed_files_are_explained(tmp_path, capsys, text, message):
    path = tmp_path / "bad.json"
    path.write_text(text)
    assert main(["--reviewed", str(path)]) == 2
    assert message in capsys.readouterr().err


def test_missing_folder(tmp_path, capsys):
    assert main(["--demo", "-o", str(tmp_path / "none" / "a.json")]) == 2
    assert "none does not exist" in capsys.readouterr().err


def test_password_messages(locked_pdf, capsys, monkeypatch):
    assert main([str(locked_pdf)]) == 2
    assert "--password-prompt" in capsys.readouterr().err
    monkeypatch.setattr("getpass.getpass", lambda prompt: "wrong")
    assert main([str(locked_pdf), "--password-prompt"]) == 2
    assert "Incorrect PDF password" in capsys.readouterr().err
    monkeypatch.setattr("getpass.getpass", lambda prompt: "secret")
    assert main([str(locked_pdf), "--password-prompt", "-f", "summary"]) == 0


def test_skip_errors(overlap_pdf, capsys):
    assert main([str(overlap_pdf), "-f", "summary"]) == 2
    capsys.readouterr()
    assert main([str(overlap_pdf), "-f", "summary", "--skip-errors"]) == 0
    result = capsys.readouterr()
    assert "Skipped page 1, table 1" in result.err
    assert "Pages 2" in result.out


def test_no_tables(capsys):
    assert main(["--demo", "--crop", "0,0,50,50"]) == 1
