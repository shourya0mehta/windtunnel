from pathlib import Path

from windtunnel.cli import RECIPES, main


def test_every_recipe_validates(capsys):
    for p in sorted(RECIPES.glob("*.yaml")):
        assert main(["validate", str(p)]) == 0, p.name


def test_catalog_markdown(tmp_path):
    out = tmp_path / "blocks.md"
    assert main(["blocks", "--md", str(out)]) == 0
    text = out.read_text()
    assert "combine.pool" in text and "reason.analyst" in text and "| Param |" in text


def test_guides_match_the_skill_references():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for n in ("graph-spec", "reasoning", "method", "contributing"):
        a = (root / "windtunnel" / "guide" / f"{n}.md").read_text()
        b = (root / "skill" / "windtunnel" / "reference" / f"{n}.md").read_text()
        assert a == b, f"windtunnel/guide/{n}.md drifted from the skill's reference page; copy it over"


def test_guide_command(capsys):
    from windtunnel.cli import main
    assert main(["guide"]) == 0 and "graph-spec" in capsys.readouterr().out
    assert main(["guide", "method"]) == 0 and "# Method" in capsys.readouterr().out
    assert main(["guide", "blocks"]) == 0 and "# Block catalog" in capsys.readouterr().out
    assert main(["guide", "nope"]) == 2
