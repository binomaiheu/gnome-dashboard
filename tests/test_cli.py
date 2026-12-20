import cairo

from gnome_dashboard import cli


def test_init_writes_a_valid_starter_and_refuses_to_overwrite(tmp_path, capsys):
    path = tmp_path / "conf" / "dashboard.yaml"
    assert cli.main(["init", "-c", str(path)]) == 0
    assert path.exists() and (path.parent / "plugins").is_dir()
    assert cli.main(["check", "-c", str(path)]) == 0
    assert "OK (5 sources, 5 widgets)" in capsys.readouterr().out
    path.write_text("mine")
    assert cli.main(["init", "-c", str(path)]) == 1
    assert path.read_text() == "mine"


def test_check_lists_every_problem_and_fails(write, capsys):
    path = write("bad.yaml", """
        sources:
          cpu: {type: cpuu}
        widgets:
          - {type: graph, source: cpu.total, colour: red}
    """)
    assert cli.main(["check", "-c", str(path)]) == 1
    err = capsys.readouterr().err
    assert "2 problem(s)" in err
    assert "unknown source type 'cpuu' (did you mean 'cpu'?)" in err
    assert "unknown option 'colour' (did you mean 'color'?)" in err


def test_check_probe_reports_published_keys_and_missing_ones(write, capsys):
    path = write("dashboard.yaml", """
        sources:
          mem: {type: memory}
          cmd: {type: command, params: {command: "exit 4"}}
        widgets:
          - {type: value, source: mem.percent}
          - {type: value, source: mem.percnt, offset: [0, 200]}
    """)
    assert cli.main(["check", "-c", str(path), "--probe", "--wait", "0.5"]) == 1
    out = capsys.readouterr().out
    assert "mem.percent" in out
    assert "ERROR  RuntimeError: exit status 4" in out
    assert "widgets[1]: key 'mem.percnt' is not published by source 'mem'" in out
    assert "2 problem(s)" in out


def test_missing_config_points_to_init(tmp_path, capsys):
    for command in (["run"], ["check"], ["render"], ["autostart", "enable"]):
        assert cli.main([*command, "-c", str(tmp_path / "none.yaml")]) == 1
        assert "gnome-dashboard init" in capsys.readouterr().err


def test_list_shows_types_and_details(tmp_path, capsys):
    config = ["-c", str(tmp_path / "none.yaml")]
    assert cli.main(["list", *config]) == 0
    out = capsys.readouterr().out
    assert "  cpu " in out and "  graph " in out and "column, row" in out
    assert cli.main(["list", *config, "http_json"]) == 0
    out = capsys.readouterr().out
    assert "http_json  (source, built-in)" in out and "url" in out and "REQUIRED" in out
    assert cli.main(["list", *config, "nope"]) == 1


def test_render_writes_a_png_of_the_requested_size(write, tmp_path, capsys):
    path = write("dashboard.yaml", """
        sources: {mem: memory}
        widgets:
          - {type: value, title: Memory, source: mem.percent, unit: "%"}
    """)
    output = tmp_path / "out.png"
    args = ["render", "-c", str(path), "-o", str(output), "--size", "400x200", "--wait", "0.3"]
    assert cli.main([*args, "--background", "none"]) == 0
    image = cairo.ImageSurface.create_from_png(str(output))
    assert (image.get_width(), image.get_height()) == (400, 200)
    pixels = bytes(image.get_data())
    assert any(pixels) and pixels[-4:] == b"\x00\x00\x00\x00"       # drawn, and transparent elsewhere
    assert cli.main([*args, "--size", "huge"]) == 1
    assert cli.main([*args, "--background", "notacolour"]) == 1


def test_autostart_enable_and_disable(write, tmp_path, monkeypatch, capsys):
    path = write("dashboard.yaml", "widgets: []\n")
    entry = tmp_path / "autostart" / "gnome-dashboard.desktop"
    monkeypatch.setattr(cli, "AUTOSTART_FILE", entry)
    assert cli.main(["autostart", "enable", "-c", str(path)]) == 0
    text = entry.read_text()
    assert f'-m gnome_dashboard run -c "{path}"' in text and "Type=Application" in text
    assert cli.main(["autostart", "disable"]) == 0
    assert not entry.exists()
    assert cli.main(["autostart", "disable"]) == 0                  # already off is fine
