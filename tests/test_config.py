import json

from bookgraph import config


def test_run_profile_overrides_stage_and_work_dir(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "alt.yaml").write_text("stages:\n  s1_extract:\n    models: [openrouter:x/y@z]\n", encoding="utf-8")
    monkeypatch.setattr(config, "RUNS_CONFIG_DIR", runs)
    monkeypatch.setattr(config, "WORK_DIR", tmp_path / "work")
    config._load_models.cache_clear()
    book = config.Book(id=1, slug="b", title="T", author="A")
    (book.base_dir).mkdir(parents=True)
    (book.base_dir / "book.json").write_text(json.dumps({"ok": 1}), encoding="utf-8")

    monkeypatch.delenv("BOOKGRAPH_RUN", raising=False)
    base = config.load_models()["stages"]["s1_extract"]
    assert book.work_dir == book.base_dir

    monkeypatch.setenv("BOOKGRAPH_RUN", "alt")
    st = config.load_models()["stages"]["s1_extract"]
    assert st["models"] == ["openrouter:x/y@z"]
    assert st["max_tokens"] == base["max_tokens"]  # settings not in the profile are kept
    d = book.work_dir
    assert d == book.base_dir / "runs" / "alt"
    assert json.loads((d / "book.json").read_text(encoding="utf-8")) == {"ok": 1}  # shared input
    assert book.run_dirs() == {"alt": d}
    config._load_models.cache_clear()
