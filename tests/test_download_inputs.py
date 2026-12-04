import json
import shutil
from pathlib import Path

import httpx
from click.testing import CliRunner

from gnps2mhd.commands.cli import cli

DATA = Path(__file__).parent / "gnps_dataset"
STUDY = "MSV000100766"
PMID = "34105588"


def _load(name: str):
    return json.loads((DATA / name).read_text())


class FakeResponse:
    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self):
        pass

    def json(self):
        return json.loads(self.text)


def _fake_get(calls: list, summary_ok: bool = True, pubmed_ok: bool = True):
    params_xml = (
        "<parameters>"
        + "".join(
            f'<parameter name="{k}">{v}</parameter>'
            for k, v in _load(f"{STUDY}.params.xml.json").items()
            if isinstance(v, str)
        )
        + "</parameters>"
    )

    def fake_get(url, params=None, timeout=None, **kwargs):
        calls.append(url)
        if "DownloadResultFile" in url:
            return FakeResponse(params_xml)
        if "QueryDatasets" in url:
            if not summary_ok:
                raise httpx.ConnectError("boom")
            return FakeResponse(
                json.dumps(
                    {"total_rows": 1, "row_data": [_load(f"{STUDY}.summary.json")]}
                )
            )
        if "esummary" in url:
            if not pubmed_ok:
                raise httpx.ConnectError("boom")
            return FakeResponse(
                json.dumps({"result": {PMID: _load(f"{STUDY}_pubmed_{PMID}.json")}})
            )
        raise AssertionError(url)

    return fake_get


def _download(tmp_path, *extra):
    return CliRunner().invoke(
        cli,
        ["download", "--massive-server-url", "http://massive.test",
         "mhd-converter-input", "--massive-study-id", STUDY,
         "--output-dir", str(tmp_path), *extra],
    )  # fmt: skip


def test_download_saves_params_summary_and_pubmed(tmp_path, monkeypatch):
    calls: list = []
    monkeypatch.setattr(httpx, "get", _fake_get(calls))
    result = _download(tmp_path)
    assert result.exit_code == 0, result.output
    assert any(c.startswith("http://massive.test/") for c in calls)
    assert {p.name for p in tmp_path.iterdir()} == {
        f"{STUDY}.params.xml.json",
        f"{STUDY}.summary.json",
        f"{STUDY}_pubmed_{PMID}.json",
    }


def test_download_custom_filename_keeps_convert_filenames(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "get", _fake_get([]))
    result = _download(tmp_path, "--output-filename", "custom.json")
    assert result.exit_code == 0, result.output
    assert (tmp_path / "custom.json").exists()
    assert (tmp_path / f"{STUDY}.params.xml.json").exists()
    assert (tmp_path / f"{STUDY}.summary.json").exists()


def test_download_summary_failure_exits_nonzero(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "get", _fake_get([], summary_ok=False))
    result = _download(tmp_path)
    assert result.exit_code != 0
    assert "summary" in result.output
    assert not (tmp_path / f"{STUDY}.summary.json").exists()


def test_download_pubmed_failure_only_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "get", _fake_get([], pubmed_ok=False))
    result = _download(tmp_path)
    assert result.exit_code == 0, result.output
    assert (tmp_path / f"{STUDY}.summary.json").exists()
    assert not (tmp_path / f"{STUDY}_pubmed_{PMID}.json").exists()


def _convert(input_dir, output_dir):
    return CliRunner().invoke(
        cli,
        ["convert", "to-mhd-legacy-file", "--massive-study-id", STUDY,
         "--input-dir", str(input_dir), "--output-dir", str(output_dir)],
    )  # fmt: skip


def _no_network(*args, **kwargs):
    raise AssertionError(f"unexpected network call: {args}")


def test_convert_complete_input_makes_no_network_calls(tmp_path, monkeypatch):
    inputs = tmp_path / "in"
    inputs.mkdir()
    for f in DATA.glob(f"{STUDY}*"):
        shutil.copy(f, inputs)
    before = {p.name: p.read_bytes() for p in inputs.iterdir()}
    monkeypatch.setattr(httpx, "get", _no_network)
    result = _convert(inputs, tmp_path / "out")
    assert result.exit_code == 0, result.output
    assert {p.name: p.read_bytes() for p in inputs.iterdir()} == before
    assert list((tmp_path / "out").glob("*.mhd.json"))


def test_convert_warns_when_fetching_missing_summary(tmp_path, monkeypatch):
    inputs = tmp_path / "in"
    inputs.mkdir()
    shutil.copy(DATA / f"{STUDY}.params.xml.json", inputs)
    monkeypatch.setattr(httpx, "get", _fake_get([]))
    _convert(inputs, tmp_path / "out")
    messages = (tmp_path / "out" / "conversion.log").read_text()
    assert "summary.json not found" in messages
    assert "PubMed summary" in messages
