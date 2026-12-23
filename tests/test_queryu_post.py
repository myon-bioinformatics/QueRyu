"""抽出後の並べ替え・絞り込み。パターン表と検出は BlueProbe に聞く。"""

import ast, json
from pathlib import Path

import pytest

import blueprobe
import queryu as pattern_postprocess
from queryu import (
    arrange_table,
    arrange_text,
    repeat_text,
    filter_table,
    filter_text,
    _post_main as main,
    pattern_for_html,
    _post_process as process,
    sort_table,
    sort_text,
)

_QUERYU = (Path(__file__).resolve().parents[1] / "queryu.py").read_text(encoding="utf-8")
# 抽出後の加工（post）の節だけを見る
SOURCE = _QUERYU[_QUERYU.index("# ──── post "):_QUERYU.index("# ──── tools:")]


def test_module_calls_blueprobe_without_a_local_pattern_table():
    tree = ast.parse(SOURCE)
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.setdefault(node.module, []).extend(alias.name for alias in node.names)
        if isinstance(node, ast.Import):
            assert all(alias.name == "blueprobe" or "." not in alias.name for alias in node.names)
    assert set(imported["blueprobe"]) == {"detect_pattern", "get_pattern"}  # 遅延 import
    assert {module for module in imported if "." in module} == {"probelib.npb_patterns"}
    assert "dom_patterns" not in SOURCE
    assert "load_source" not in SOURCE
    assert "DOM_PATTERNS" not in SOURCE
    handlers = [handler.type for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler) for handler in [node]]
    assert all(handler is not None for handler in handlers)
    for handler in handlers:
        name = ast.unparse(handler)
        assert name != "Exception"
        assert not name.startswith("Exception")
    assert not hasattr(pattern_postprocess, "extract_from_har")
    assert not hasattr(pattern_postprocess, "extract_pattern")


def test_sort_text_alphabetical_is_stable_under_casefold():
    assert sort_text(["b", "A", "c"], "alphabetical") == ["A", "b", "c"]
    assert sort_text(["b", "B"], "alphabetical") == ["b", "B"]
    assert sort_text(["B", "b"], "alphabetical") == ["B", "b"]
    assert sort_text(["10", "2", "1"], "alphabetical") == ["1", "10", "2"]


def test_sort_text_numeric_orders_values_and_rejects_non_numbers():
    assert sort_text(["10", "2", "1", "1.5", "-3"], "numeric") == ["-3", "1", "1.5", "2", "10"]
    assert sort_text(["１０", "２"], "numeric") == ["２", "１０"]
    with pytest.raises(ValueError, match="数値として並べられません"):
        sort_text(["R"], "numeric")
    with pytest.raises(ValueError, match="数値として並べられません"):
        sort_text(["NaN"], "numeric")
    with pytest.raises(ValueError, match="未知の並べ替え"):
        sort_text(["1"], "locale")


def test_null_text_is_an_error_not_an_attribute_failure():
    with pytest.raises(ValueError, match="null"):
        sort_text([None], "alphabetical")
    with pytest.raises(ValueError, match="null"):
        sort_table([["ヘッダ"], [None]], column=0, mode="alphabetical")


def test_filter_text_conditions():
    values = ["ドラゴンズ", "タイガース", "ab", "A"]
    assert filter_text(values, [{"op": "contains", "value": "ドラゴン"}]) == ["ドラゴンズ"]
    assert filter_text(["A", "a"], [{"op": "equals", "value": "A"}]) == ["A"]
    assert filter_text(["Readme", "OTHER"], [{"op": "contains", "value": "readme", "casefold": True}]) == ["Readme"]
    assert filter_text(["ab", "a", "b"], [
        {"op": "contains", "value": "a"},
        {"op": "contains", "value": "b"},
    ]) == ["ab"]
    assert filter_text(["1回", "2回", "x"], [{"op": "regex", "value": r"^\d"}]) == ["1回", "2回"]
    assert filter_text(["keep", "drop"], [{"op": "not_contains", "value": "drop"}]) == ["keep"]
    assert filter_text(["ab", "a"], []) == ["ab", "a"]
    with pytest.raises(ValueError, match="正規表現が不正"):
        filter_text(["a"], [{"op": "regex", "value": "(["}])
    with pytest.raises(ValueError, match="未知の絞り込み"):
        filter_text(["a"], [{"op": "glob", "value": "*"}])


def test_sort_and_filter_table_keep_header():
    rows = [["チーム", "得点"], ["ドラゴンズ", "10"], ["タイガース", "2"], ["カープ", "10"]]
    assert sort_table(rows, column=1, mode="numeric") == [
        ["チーム", "得点"],
        ["タイガース", "2"],
        ["ドラゴンズ", "10"],
        ["カープ", "10"],
    ]
    assert filter_table(rows, column=0, conditions=[{"op": "contains", "value": "ドラゴン"}]) == [
        ["チーム", "得点"],
        ["ドラゴンズ", "10"],
    ]
    assert sort_table([["2"], ["10"], ["1"]], column=0, mode="numeric", header=False) == [["1"], ["2"], ["10"]]
    with pytest.raises(ValueError, match="範囲外"):
        sort_table([["のみ"], ["値"]], column=3, mode="alphabetical")
    original = [["2"], ["10"]]
    sort_table(original, column=0, mode="numeric", header=False)
    assert original == [["2"], ["10"]]


def test_pattern_for_html_uses_blueprobe_and_surfaces_misses():
    found = pattern_for_html('<article class="markdown-body"><h1>Auto README</h1></article>')
    assert found["pattern_key"] == "github_readme"
    assert "markdown-body" in found["selector"]
    explicit = pattern_for_html("<div>unused</div>", pattern_key=" npb_linescore ")
    assert explicit["pattern_key"] == "npb_linescore"
    assert explicit["selector"].startswith("table.score_table")
    with pytest.raises(ValueError, match="一致しません"):
        pattern_for_html("<div><span>no pattern</span></div>")
    with pytest.raises(ValueError, match="unknown pattern key"):
        pattern_for_html("<main>x</main>", pattern_key="not_a_pattern")


def test_detection_errors_propagate(monkeypatch):
    def boom(html):
        raise RuntimeError("detector failed")

    monkeypatch.setattr(blueprobe, "detect_pattern", boom)
    with pytest.raises(RuntimeError, match="detector failed"):
        pattern_for_html("<main>x</main>")


def test_process_filters_then_sorts_without_mutating_input():
    payload = {
        "text": ["b", "a", "c"],
        "tables": [[["名前"], ["b"], ["a"]]],
        "pattern_key": "generic_main",
    }
    result = process(
        payload,
        sort="alphabetical",
        conditions=[{"op": "not_contains", "value": "c"}],
    )
    assert result["schema"] == "queryu-pattern-postprocess/1"
    assert result["text"] == ["a", "b"]
    assert result["tables"] == [[["名前"], ["a"], ["b"]]]
    assert result["pattern"]["pattern_key"] == "generic_main"
    assert payload["text"] == ["b", "a", "c"]


def test_cli_sort_filter_and_pattern(tmp_path):
    source = tmp_path / "in.json"
    out = tmp_path / "nested" / "out.json"
    html = tmp_path / "page.html"
    source.write_text(json.dumps({
        "text": ["10", "2", "11"],
        "tables": [[["得点"], ["10"], ["2"]]],
    }), encoding="utf-8")
    html.write_text('<article class="markdown-body"><h1>CLI</h1></article>', encoding="utf-8")
    code = main([
        "--input", str(source), "--out", str(out), "--sort", "numeric",
        "--filter", "regex=^1", "--html", str(html),
    ])
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["text"] == ["10", "11"]
    assert data["tables"] == [[["得点"], ["10"]]]
    assert data["pattern"]["pattern_key"] == "github_readme"


def test_cli_invalid_json_does_not_succeed(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["--input", str(path), "--sort", "alphabetical"])
    assert exc.value.code == 2


def test_cli_reads_and_writes_toon(tmp_path, capsys):
    """📜 A TOON input gives the same result as its JSON spelling; --format toon writes it back as TOON."""
    import random
    from queryu import dump_json_or_toon, read_json_or_toon
    rng = random.Random()
    values = [f"{rng.randint(1, 999)}e-{rng.randint(1, 12)}" for _ in range(rng.randint(3, 7))]
    payload = {"text": values, "tables": [[["値"], *[[v] for v in values]]]}
    (tmp_path / "in.json").write_text(json.dumps(payload), encoding="utf-8")
    (tmp_path / "in.toon").write_text(dump_json_or_toon(payload, "toon"), encoding="utf-8")
    assert main(["--input", str(tmp_path / "in.json"), "--sort", "numeric"]) == 0
    expected = json.loads(capsys.readouterr().out)
    assert expected["text"] == sorted(values, key=float)
    assert main(["--input", str(tmp_path / "in.toon"), "--sort", "numeric", "--format", "toon"]) == 0
    written = capsys.readouterr().out
    assert not written.lstrip().startswith("{") and read_json_or_toon(written) == expected
    (tmp_path / "bad.toon").write_text("text[2]: a", encoding="utf-8")  # declared 2, gave 1
    with pytest.raises(SystemExit) as exc:
        main(["--input", str(tmp_path / "bad.toon")])
    assert exc.value.code == 2


def test_cli_numeric_failure_is_nonzero(tmp_path, capsys):
    path = tmp_path / "in.json"
    path.write_text(json.dumps({"text": ["得点"]}), encoding="utf-8")
    assert main(["--input", str(path), "--sort", "numeric"]) == 1
    assert "数値として並べられません" in capsys.readouterr().err


@pytest.mark.parametrize("key", ["npb_calendar", " npb_linescore "])
@pytest.mark.parametrize("html", [None, '<table class="score_table"><tr><td>1</td></tr></table>'])
def test_explicit_research_key_is_scoped_and_metadata_only(key, html):
    import blueprobe
    before = blueprobe.detect_pattern('<table class="score_table"><tr><td>1</td></tr></table>')
    payload = {"pattern_key": key, "text": ["keep"]}
    if html is not None:
        payload["html"] = html
    result = process(payload)
    assert result["pattern"]["pattern_key"] == key.strip()
    assert result["pattern"]["matched_nodes"] is None
    assert result["text"] == ["keep"]
    assert blueprobe.detect_pattern('<table class="score_table"><tr><td>1</td></tr></table>') == before
    assert pattern_for_html('<article class="markdown-body">generic</article>')["pattern_key"] == "github_readme"


def test_optional_research_metadata_is_copied():
    first = pattern_postprocess._requested_pattern("npb_calendar")
    first["example_sites"].append("mutation")
    assert "mutation" not in pattern_postprocess._requested_pattern("npb_calendar")["example_sites"]


def test_unknown_research_key_stays_an_error():
    with pytest.raises(ValueError):
        process({"pattern_key": "npb_missing"})


def test_generic_lookup_does_not_import_optional_research(monkeypatch):
    import builtins
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name == "probelib.npb_patterns":
            raise AssertionError("generic path must not import optional research")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    assert process({"pattern_key": "github_readme"})["pattern"]["pattern_key"] == "github_readme"
    assert pattern_for_html('<article class="markdown-body">generic</article>')["pattern_key"] == "github_readme"



@pytest.mark.parametrize('missing', ['probelib', 'probelib.npb_patterns', 'nested_dependency'])
def test_optional_import_preserves_original_or_nested_error(monkeypatch, missing):
    import builtins
    original = ValueError('original unknown key')
    failure = ModuleNotFoundError('missing', name=missing)
    def lookup(key):
        raise original
    real_import = builtins.__import__
    def importing(name, *args, **kwargs):
        if name == 'probelib.npb_patterns':
            raise failure
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(blueprobe, 'get_pattern', lookup)
    monkeypatch.setattr(builtins, '__import__', importing)
    expected = original if missing in {'probelib', 'probelib.npb_patterns'} else failure
    with pytest.raises(type(expected)) as caught:
        pattern_postprocess._requested_pattern('npb_missing')
    assert caught.value is expected



def test_arrange_table_puts_named_rows_in_the_asked_order():
    rows = [["name", "x"], ["Verse", "I", "V"], ["Chorus", "vi"]]
    assert arrange_table(rows, ["Chorus", "Verse", "Chorus"]) == [["name", "x"], ["Chorus", "vi"], ["Verse", "I", "V"], ["Chorus", "vi"]]
    assert arrange_table(rows[1:], ["Verse"], header=False) == [["Verse", "I", "V"]]          # 名指しされない行は並ばない
    assert arrange_table(rows, []) == [["name", "x"]] and arrange_table([], []) == []
    assert arrange_table([["1", "b"], ["2", "a"]], ["a", "b", "a"], column=1, header=False) == [["2", "a"], ["1", "b"], ["2", "a"]]
    twice = arrange_table(rows, ["Chorus", "Chorus"])
    twice[1].append("changed")
    assert twice[2] == ["Chorus", "vi"] and rows[2] == ["Chorus", "vi"]                       # 行は写して返す
    for bad_rows, order, error, says in [(rows, ["Bridge"], ValueError, "並び順の名前を確認してください: Bridge"),
                                         (rows + [["Verse", "IV"]], ["Verse"], ValueError, "同じ名前の行があります: Verse"),
                                         (rows, [None], ValueError, "null"), (rows, [3], TypeError, "文字列"),
                                         (rows + [[]], ["Verse"], ValueError, "範囲外"), (rows + ["Verse"], [], TypeError, "配列")]:
        with pytest.raises(error, match=says):
            arrange_table(bad_rows, order)


def test_arrange_text_reads_named_lines_and_an_order():
    assert arrange_text("Verse = I V\nChorus = vi", "Chorus Verse Chorus") == [["Chorus", "vi"], ["Verse", "I", "V"], ["Chorus", "vi"]]
    assert arrange_text("  Aメロ =  I   V7 \n\nサビ=vi", "サビ  Aメロ") == [["サビ", "vi"], ["Aメロ", "I", "V7"]]
    assert arrange_text("A = 1", "") == [] and arrange_text("", "  ") == []
    for definitions, order, says in [("A = I", "B", "並び順の名前を確認してください: B"), ("A = I\nA = V", "A", "同じ名前の行があります: A"),
                                     ("A I", "A", "「名前 = 値 …」の形で入力してください: A I"), ("A = ", "A", "名前 = 値"),
                                     ("A = I = V", "A", "名前 = 値"), ("= I", "A", "名前 = 値")]:
        with pytest.raises(ValueError, match=says):
            arrange_text(definitions, order)
    with pytest.raises(TypeError, match="文字列"):
        arrange_text("A = 1", 3)
    with pytest.raises(ValueError, match="null"):
        arrange_text(None, "A")


def test_repeat_text_opens_counted_groups():
    assert repeat_text("a (b c)*2") == "a b c b c" and repeat_text("(a)*1") == "a" and repeat_text("x") == "x" and repeat_text("") == ""
    assert repeat_text("((a)*2 b)*2 c") == "a a b a a b c"                                   # 入れ子は内側から
    assert repeat_text("( I  V7 ) * 3,IV") == "I  V7 I  V7 I  V7 ,IV"                          # 中身と前後はそのまま、間は空白 1 つ
    assert repeat_text("A\n(B\nC)*2\nD").split() == ["A", "B", "C", "B", "C", "D"]             # 行をまたいでもよい
    assert repeat_text("()*3 a") == "a" and repeat_text("(a)*64").split() == ["a"] * 64
    assert repeat_text("(ab)*4", limit=11) == "ab ab ab ab"
    for bad, says in [("(a)*0", "1〜64 回"), ("(a)*65", "1〜64 回"), ("(a b", "回数"), ("a)*2", "回数"), ("(a)", "回数"), ("(a)*x", "回数"),
                      ("(a)2", "回数"), ("(ab)*4", "10 文字を超えます")]:
        with pytest.raises(ValueError, match=says):
            repeat_text(bad, limit=10 if "文字" in says else 8192)
    with pytest.raises(TypeError, match="文字列"):
        repeat_text(["a"])
    import random
    rng = random.Random(909)
    for _ in range(200):                                     # 開いた並び = 手で数えた並び
        head, inner, count = ([rng.choice("abc") for _ in range(rng.randrange(0, 3))] for _ in range(2)), None, rng.randrange(1, 6)
        head, inner = head
        assert repeat_text(f"{' '.join(head)} ({' '.join(inner)})*{count} z").split() == [*head, *inner * count, "z"]
    # arrange_text は値の並びと順番の両方で開く
    assert arrange_text("A = (I V)*2 vi\nB = IV", "(A B)*2 B") == [["A", "I", "V", "I", "V", "vi"], ["B", "IV"]] * 2 + [["B", "IV"]]
    for definitions, order, says in [("A = (I", "A", "回数"), ("A = I", "(A)*0", "1〜64 回"), ("A = ()*2", "A", "名前 = 値"), ("A = I", "(A", "回数")]:
        with pytest.raises(ValueError, match=says):
            arrange_text(definitions, order)


def test_arrange_any_order_of_any_named_rows():
    import random
    rng = random.Random(336)
    for _ in range(200):
        names = rng.sample(["Aメロ", "Bメロ", "サビ", "Bridge", "Outro"], rng.randrange(1, 5))
        written = {name: [rng.choice(["I", "ii", "V7", "vi", "vii°7"]) for _ in range(rng.randrange(1, 5))] for name in names}
        order = [rng.choice(names) for _ in range(rng.randrange(0, 7))]
        text = "\n".join(f"{name} = {' '.join(row)}" for name, row in written.items())
        assert arrange_text(text, " ".join(order)) == [[name, *written[name]] for name in order]
