"""The committed deck must open in PowerPoint-compatible readers (it once shipped as an empty ZIP)."""
from pathlib import Path

from pptx import Presentation

DECK = Path(__file__).resolve().parent.parent / "docs" / "deck" / "llms-txt-deck.pptx"


def test_deck_opens_and_has_its_slides():
    prs = Presentation(str(DECK))
    texts = [" ".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame) for slide in prs.slides]
    assert len(prs.slides) >= 12
    assert any("Beyond the baseline: the agent test" in t for t in texts)
