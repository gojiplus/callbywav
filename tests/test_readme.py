from pathlib import Path


def test_quickstart(capsys, tmp_path, monkeypatch):
    readme = Path("README.md").read_text()
    examples = [block.split("```")[0] for block in readme.split("```python\n")[1:]]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "examples").symlink_to(Path(__file__).resolve().parents[1] / "examples")
    exec(examples.pop(0), {})
    assert capsys.readouterr().out.strip() == "{'result': True}"
    server = {}
    exec(examples[0], server)
    assert capsys.readouterr().out.strip() == "{'label': 'practice', 'samples': 11330}"
    server["app"].publish("measure.json")
    client = {}
    exec(examples[1], client)
    assert client["call"].wav == server["call"].wav
