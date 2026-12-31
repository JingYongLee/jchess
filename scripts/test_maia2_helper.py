#!/usr/bin/env python3
"""Unit tests for Maia-2 output tensor selection and validation in desktop_host_helper.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop_host_helper as helper


class Maia2OutputSelectionTests(unittest.TestCase):
    def test_selects_logits_maia_and_logits_value_not_side_info(self) -> None:
        avail = ["logits_maia", "logits_side_info", "logits_value"]
        self.assertEqual(helper._select_maia2_output_names(avail), ["logits_maia", "logits_value"])

    def test_missing_logits_maia_rejected(self) -> None:
        self.assertIsNone(helper._select_maia2_output_names(["logits_side_info", "logits_value"]))

    def test_formats_scalar_logits_value_and_rejects_wrong_shapes(self) -> None:
        logits = [0.0] * 1880
        out = helper._format_maia2_logits_output(["logits_maia", "logits_value"], [logits, [0.42]])
        self.assertTrue(out.startswith("MAIA2_LOGITS|1|0.420000|"))

        # Multi-element value tensor (e.g. mistakenly passing logits_side_info) must not set has_val=1
        bad_val = helper._format_maia2_logits_output(["logits_maia", "logits_value"], [logits, [0.1] * 2021])
        self.assertTrue(bad_val.startswith("MAIA2_LOGITS|0|0.0|"))

        # Wrong logits_maia length must return MAIA2_ERROR
        bad_logits = helper._format_maia2_logits_output(["logits_maia", "logits_value"], [[0.0] * 10, [0.42]])
        self.assertTrue(bad_logits.startswith("MAIA2_ERROR|unexpected logits_maia length"))


if __name__ == "__main__":
    unittest.main()
