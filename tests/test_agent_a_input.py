import agent_a


def test_main_rejects_blank_data_path(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _prompt: "")

    assert agent_a.main() == 2
    captured = capsys.readouterr()
    assert "数据路径不能为空" in captured.out + captured.err
