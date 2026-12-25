"""Real-page typesetting and cut-out options: opt-in, reproducible, labels untouched."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import ImageChops

from synthocr.config import PRINT_FIELDS, Generation, validate_augmentation
from synthocr.fonts import Font
from synthocr.pipeline import generate
from synthocr.render import (
    ALEF,
    JOINS_NEXT,
    JOINS_PREVIOUS,
    KASHIDA,
    LAM,
    MIN_LOW_RESOLUTION_HEIGHT,
    Renderer,
)
from synthocr.verify import verify

ROOT = Path(__file__).resolve().parents[1]
NASKH = Font(str(ROOT / "fonts/open/notonaskharabic/NotoNaskhArabic[wght].ttf"))
TEXT = "پەرلەمانی کوردستان لە هەولێر"


def render(text=TEXT, seed=3, **changes):
    return Renderer(replace(Generation(augmentation=0), **changes), 2).render(
        text, NASKH, seed, "ckb"
    )


def ink(image):
    return ImageChops.invert(image.convert("L")).point(lambda value: 255 * (value > 60)).getbbox()


@pytest.mark.parametrize("name", PRINT_FIELDS)
def test_options_are_off_by_default_reproducible_and_recorded(name):
    plain, plain_info = render()
    image, info = render(**{name: 1.0})
    repeated, repeated_info = render(**{name: 1.0})
    assert "print_effects" not in plain_info
    assert set(info["print_effects"]) == {name}
    assert info == repeated_info
    assert ImageChops.difference(image, repeated).getbbox() is None
    assert image.tobytes() != plain.tobytes()


@pytest.mark.parametrize("name", PRINT_FIELDS)
@pytest.mark.parametrize("value", [-0.1, 1.1, float("nan"), "1", True])
def test_shares_outside_zero_to_one_are_refused(name, value):
    with pytest.raises(ValueError, match=name):
        validate_augmentation(replace(Generation(), **{name: value}))


def test_wide_spaces_only_widen_gaps_between_words():
    assert render(wide_spaces=1)[0].width > render()[0].width
    assert "print_effects" not in render("کوردستان", wide_spaces=1)[1]


@pytest.mark.parametrize("seed", range(40))
def test_kashida_joins_letters_and_never_splits_lam_alef(seed):
    text = "لاوە ڵا باڵا سڵاو کتێب"
    renderer = Renderer(replace(Generation(augmentation=0), kashida=1), 2)
    drawn, _, effects = renderer._typeset(text, NASKH, seed)
    assert drawn.replace(KASHIDA, "") == text
    assert effects["kashida"] == drawn.count(KASHIDA) > 0
    letters = [part for part in drawn.split(KASHIDA) if part]
    for before, after in zip(letters, letters[1:], strict=False):
        assert before[-1] in JOINS_NEXT and after[0] in JOINS_PREVIOUS
        assert not (before[-1] in LAM and after[0] in ALEF)


def test_kashida_leaves_other_scripts_alone():
    assert "print_effects" not in render("Library Road 12", kashida=1)[1]


def test_bold_adds_ink_without_changing_the_type_size():
    plain, plain_info = render()
    bold, info = render(bold=1)
    assert info["font_size"] == plain_info["font_size"]
    dark = [sum(image.convert("L").histogram()[:128]) for image in (plain, bold)]
    assert dark[1] > dark[0]


@pytest.mark.parametrize("augmentation", [0, 1])
@pytest.mark.parametrize("seed", range(12))
def test_cut_and_shrunk_images_keep_all_ink_inside_the_recorded_box(augmentation, seed):
    image, info = render(
        seed=seed, augmentation=augmentation, background="plain", tight_crop=1, low_resolution=1
    )
    left, top, right, bottom = info["bbox"]
    assert image.size == (info["width"], info["height"])
    assert 0 <= left < right <= image.width and 0 <= top < bottom <= image.height
    assert image.height >= MIN_LOW_RESOLUTION_HEIGHT
    if not augmentation:
        found = ink(image)
        assert found[0] >= left - 2 and found[1] >= top - 2
        assert found[2] <= right + 2 and found[3] <= bottom + 2


def test_dataset_with_every_option_verifies_and_keeps_labels(config):
    shares = dict.fromkeys(PRINT_FIELDS, 1.0)
    config = replace(
        config,
        generation=replace(config.generation, output="real", augmentation=0.5, **shares),
    )
    generate(config)
    output = config.root / "real"
    rows = [
        json.loads(line) for line in (output / "manifest.jsonl").read_text("utf-8").splitlines()
    ]
    assert verify(output)["records"] == len(rows) > 0
    originals = (config.root / "raw/sample.jsonl").read_text("utf-8")
    labels = {json.loads(line)["text"] for line in originals.splitlines()}
    assert all(row["text"] in labels and KASHIDA not in row["text"] for row in rows)
    assert all(row["print_effects"]["tight_crop"] for row in rows)
