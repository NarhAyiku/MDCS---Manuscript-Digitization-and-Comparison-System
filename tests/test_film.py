"""The microfilm frame steps (mdcs.film) on drawn pages whose gutter,
polarity, skew and density are known exactly."""

from __future__ import annotations

import unittest

import numpy as np
from PIL import Image, ImageDraw

from mdcs import film


def _page(width: int = 700, height: int = 1000, columns: int = 3, seed: int = 1) -> Image.Image:
    """A drawn newspaper page: ``columns`` columns of dark text-like bars on
    light paper, the bars broken into words so they look like type."""
    rng = np.random.RandomState(seed)
    image = Image.new("L", (width, height), 235)
    draw = ImageDraw.Draw(image)
    margin = int(width * 0.05)
    gap = int(width * 0.02)
    column_width = (width - 2 * margin - gap * (columns - 1)) // columns
    pitch = 14
    for column in range(columns):
        left = margin + column * (column_width + gap)
        y = int(height * 0.06)
        while y < height * 0.95:
            x = left
            reach = left + column_width - (rng.randint(0, column_width // 3) if rng.rand() < 0.2 else 0)
            while x < reach:
                word = rng.randint(12, 40)
                draw.rectangle((x, y, min(reach, x + word), y + 7), fill=20)
                x += word + 5
            y += pitch
    return image


class PolarityTest(unittest.TestCase):
    def test_a_printed_page_is_positive_and_its_inverse_negative(self) -> None:
        page = _page()
        self.assertFalse(film.is_negative(page))
        self.assertTrue(film.is_negative(film.invert(page)))

    def test_invert_is_its_own_inverse(self) -> None:
        page = _page()
        self.assertTrue(np.array_equal(np.asarray(film.invert(film.invert(page))), np.asarray(page)))


class DensityTest(unittest.TestCase):
    def test_the_reel_is_stretched_together_and_the_stretch_is_idempotent(self) -> None:
        thin = Image.fromarray((np.asarray(_page(seed=2)) * 0.5 + 60).astype(np.uint8))
        dense = Image.fromarray((np.asarray(_page(seed=3)) * 0.8).astype(np.uint8))
        once = film.normalise_density([thin, dense])
        pooled = np.concatenate([np.asarray(i).ravel() for i in once])
        self.assertLessEqual(int(np.percentile(pooled, 1)), 1)
        self.assertGreaterEqual(int(np.percentile(pooled, 99)), 254)
        twice = film.normalise_density(once)
        for a, b in zip(once, twice):
            self.assertLessEqual(int(np.abs(np.asarray(a).astype(int) - np.asarray(b).astype(int)).max()), 2)
        # The same stretch went to both: the thin page is still the lighter.
        self.assertGreater(np.asarray(once[0]).mean(), np.asarray(once[1]).mean())


class SplitTest(unittest.TestCase):
    def test_the_gutter_is_found_within_two_percent_of_the_width(self) -> None:
        for seed in (1, 2, 3):
            frame = film.degrade(_page(seed=seed), _page(seed=seed + 10), seed=seed)
            found, detail = film.gutter_column(frame.image)
            self.assertIsNotNone(found, detail)
            self.assertLessEqual(abs(found - frame.gutter_x), 0.02 * frame.image.width, (seed, found, frame.gutter_x))
            halves = film.split_two_up(frame.image)
            self.assertEqual(len(halves), 2)
            self.assertEqual(halves[0].width + halves[1].width, frame.image.width)

    def test_a_single_page_is_not_split(self) -> None:
        self.assertEqual(len(film.split_two_up(_page())), 1)
        self.assertEqual(len(film.split_two_up(film.invert(_page()))), 1)


class DeskewTest(unittest.TestCase):
    def test_a_turned_page_is_levelled_within_half_a_degree(self) -> None:
        page = _page()
        for applied in (-2.6, -1.0, 1.7, 2.9):
            turned = page.rotate(applied, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=0)
            levelled, correction = film.deskew(turned)
            self.assertLessEqual(abs(correction + applied), 0.5, (applied, correction))
            self.assertLessEqual(abs(film.skew_degrees(levelled)), 0.5)

    def test_a_level_page_is_left_alone(self) -> None:
        page = _page()
        levelled, correction = film.deskew(page)
        self.assertEqual(correction, 0.0)
        self.assertIs(levelled, page)


class CropTest(unittest.TestCase):
    def test_the_page_is_cut_from_its_black_surround(self) -> None:
        page = _page()
        frame = Image.new("L", (page.width + 200, page.height + 160), 0)
        frame.paste(page, (120, 70))
        cropped = film.crop_to_page(frame)
        self.assertLessEqual(abs(cropped.width - page.width), 0.03 * page.width)
        self.assertLessEqual(abs(cropped.height - page.height), 0.03 * page.height)
        bounds = film.page_bounds(frame)
        self.assertLessEqual(abs(bounds[0] - 120), 0.02 * page.width)
        self.assertLessEqual(abs(bounds[1] - 70), 0.02 * page.height)


class RecoverTest(unittest.TestCase):
    def test_the_whole_chain_recovers_two_level_positive_pages(self) -> None:
        a, b = _page(seed=5), _page(seed=6)
        frame = film.degrade(a, b, seed=7)
        self.assertTrue(film.is_negative(frame.image))
        pages, gutter = film.recover_pages(frame.image)
        self.assertEqual(len(pages), 2)
        self.assertLessEqual(abs(gutter - frame.gutter_x), 0.02 * frame.image.width)
        for page, applied in zip(pages, (frame.skew_a, frame.skew_b)):
            self.assertTrue(page.inverted)
            self.assertFalse(film.is_negative(page.image))
            self.assertLessEqual(abs(page.skew_correction + applied), 0.5)
            self.assertLessEqual(abs(page.image.width - a.width), 0.06 * a.width)

    def test_degrade_is_deterministic(self) -> None:
        a, b = _page(seed=5), _page(seed=6)
        one = film.degrade(a, b, seed=3)
        two = film.degrade(a, b, seed=3)
        self.assertEqual((one.skew_a, one.skew_b, one.gamma, one.blur), (two.skew_a, two.skew_b, two.gamma, two.blur))
        self.assertTrue(np.array_equal(np.asarray(one.image), np.asarray(two.image)))
        self.assertNotEqual(film.degrade(a, b, seed=4).skew_a, one.skew_a)


if __name__ == "__main__":
    unittest.main()
