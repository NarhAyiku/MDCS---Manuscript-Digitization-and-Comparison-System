"""The ALTO reader (mdcs.alto_reference) on a small hand-written ALTO v3 file."""

from __future__ import annotations

import unittest

from mdcs.alto_reference import parse_alto, reference_text, reference_words

ALTO = """<?xml version="1.0" encoding="UTF-8"?>
<alto xmlns="http://www.loc.gov/standards/alto/ns-v3#">
  <Description><MeasurementUnit>inch1200</MeasurementUnit></Description>
  <Layout>
    <Page WIDTH="2400" HEIGHT="3600" ID="page_0">
      <PrintSpace HPOS="0" VPOS="0" WIDTH="2400" HEIGHT="3600">
        <ComposedBlock ID="c0" HPOS="0" VPOS="0" WIDTH="2400" HEIGHT="600">
          <TextBlock ID="b1" HPOS="120" VPOS="240" WIDTH="960" HEIGHT="480">
            <TextLine ID="l1" HPOS="120" VPOS="240" WIDTH="960" HEIGHT="200">
              <String ID="s1" HPOS="120" VPOS="240" WIDTH="300" HEIGHT="200" WC="0.96" CONTENT="Quite"/>
              <SP WIDTH="40" VPOS="240" HPOS="420"/>
              <String ID="s2" HPOS="460" VPOS="240" WIDTH="100" HEIGHT="200" WC="0.40" CONTENT="a"/>
              <String ID="s3" HPOS="600" VPOS="240" WIDTH="400" HEIGHT="200" WC="0.95"
                      CONTENT="commo" SUBS_TYPE="HypPart1" SUBS_CONTENT="commotion"/>
              <HYP CONTENT="-"/>
            </TextLine>
            <TextLine ID="l2" HPOS="120" VPOS="480" WIDTH="960" HEIGHT="200">
              <String ID="s4" HPOS="120" VPOS="480" WIDTH="300" HEIGHT="200" WC="0.95"
                      CONTENT="tion" SUBS_TYPE="HypPart2" SUBS_CONTENT="commotion"/>
              <String ID="s5" HPOS="460" VPOS="480" WIDTH="300" HEIGHT="200" WC="0.99" CONTENT="was"/>
            </TextLine>
          </TextBlock>
        </ComposedBlock>
        <TextBlock ID="b2" HPOS="1320" VPOS="240" WIDTH="960" HEIGHT="480">
          <TextLine ID="l3" HPOS="1320" VPOS="240" WIDTH="960" HEIGHT="200">
            <String ID="s6" HPOS="1320" VPOS="240" WIDTH="300" HEIGHT="200" WC="0.91" CONTENT="caused."/>
          </TextLine>
        </TextBlock>
      </PrintSpace>
    </Page>
  </Layout>
</alto>
"""


class ParseAltoTest(unittest.TestCase):
    def test_blocks_and_words_are_scaled_to_the_image(self) -> None:
        # A 2400-unit page shown as a 1200-pixel image: half a pixel a unit.
        alto = parse_alto(ALTO, (1200, 1800))
        self.assertEqual(alto.alto_width, 2400)
        self.assertEqual(alto.scale, 0.5)
        self.assertEqual([b.id for b in alto.blocks], ["b1", "b2"])
        first = alto.blocks[0]
        self.assertEqual((first.box.x, first.box.y, first.box.width, first.box.height), (60, 120, 480, 240))
        self.assertEqual([w.text for w in first.words], ["Quite", "a", "commo", "tion", "was"])
        self.assertEqual(first.words[0].box.x, 60)
        self.assertEqual(first.words[1].confidence, 0.4)
        self.assertEqual(first.words[2].hyphen_part, "HypPart1")
        self.assertEqual(first.words[2].whole, "commotion")

    def test_reference_words_keep_confident_whole_words(self) -> None:
        alto = parse_alto(ALTO, (1200, 1800))
        # "a" is below 0.9 and goes; the hyphenated halves become one word.
        self.assertEqual(reference_words(alto), ["Quite", "commotion", "was", "caused."])
        self.assertEqual(reference_words(alto, min_wc=0.0), ["Quite", "a", "commotion", "was", "caused."])

    def test_reference_text_is_one_paragraph_a_block(self) -> None:
        alto = parse_alto(ALTO, (1200, 1800))
        self.assertEqual(reference_text(alto), "Quite a commotion was\n\ncaused.")

    def test_bytes_and_a_page_without_size_are_accepted(self) -> None:
        alto = parse_alto(ALTO.encode("utf-8"), (2400, 3600))
        self.assertEqual(alto.scale, 1.0)
        bare = parse_alto("<alto><Layout><TextBlock ID='x' HPOS='10' VPOS='10' WIDTH='5' HEIGHT='5'/></Layout></alto>", (100, 100))
        self.assertEqual(bare.scale, 1.0)
        self.assertEqual(bare.blocks[0].box.x, 10)


if __name__ == "__main__":
    unittest.main()
