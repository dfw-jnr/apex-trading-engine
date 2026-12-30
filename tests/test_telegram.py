def test_a_locked_record_file_does_not_fail_the_signal(tmp_path, monkeypatch):
    import apex.telegram as tg

    t = tg.TelegramSignals(fetch=None, engine=None, risk=None, path=tmp_path / "telegram.json")
    t.state["sent"]["EURUSD"] = "2026-12-30T10:00:00+00:00"

    def locked(path, text):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(tg, "save_text", locked)
    t._save()  # no exception: the post was already sent
    assert t.state["sent"]["EURUSD"]
