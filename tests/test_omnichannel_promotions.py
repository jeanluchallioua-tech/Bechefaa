import unittest
from clean_caisse.omnichannel_promotions import validate_promotion


def draft(**changes):
    return dict(name="Offre burger", kind="BOGO",
                channels=["SITE", "RESTO", "UBER_EATS", "DELIVEROO"],
                starts_at="2026-12-01T11:30:00+01:00",
                ends_at="2026-12-15T22:30:00+01:00",
                product_ids=["burger"], **{}) | changes


class PromotionValidationTests(unittest.TestCase):
    def test_all_channels_start_unpublished(self):
        result = validate_promotion(draft())
        self.assertEqual(result["state"], "draft")
        self.assertEqual(set(result["channel_states"]), {"RESTO", "SITE", "UBER_EATS", "DELIVEROO"})
        self.assertEqual(set(result["channel_states"].values()), {"not_published"})

    def test_supported_types(self):
        for kind, extras in [
            ("BOGO", {}), ("SECOND_HALF", {}),
            ("PERCENT", {"value": 10}), ("AMOUNT", {"value": 5}),
            ("GIFT_MINIMUM", {"minimum_order": 25}),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(validate_promotion(draft(kind=kind, **extras))["kind"], kind)

    def test_invalid_channels(self):
        for channels in ([], ["UNKNOWN"], ["SITE", "SITE"], "SITE", [None]):
            with self.subTest(channels=channels):
                with self.assertRaises(ValueError):
                    validate_promotion(draft(channels=channels))

    def test_invalid_period(self):
        for changes in ({"starts_at": "2026-12-16T00:00:00+01:00"},
                        {"starts_at": "2026-12-01T00:00:00"},
                        {"ends_at": None}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    validate_promotion(draft(**changes))

    def test_invalid_percentage(self):
        for value in (0, -1, 101, "NaN", "Infinity", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_promotion(draft(kind="PERCENT", value=value))

    def test_products_required(self):
        for kind in ("BOGO", "SECOND_HALF", "GIFT_MINIMUM"):
            with self.subTest(kind=kind):
                with self.assertRaises(ValueError):
                    validate_promotion(draft(kind=kind, product_ids=[]))

    def test_gift_requires_one_product_and_positive_minimum(self):
        for changes in ({"minimum_order": 0}, {"minimum_order": 25, "product_ids": ["a", "b"]}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    validate_promotion(draft(kind="GIFT_MINIMUM", **changes))

    def test_client_cannot_force_active_state(self):
        result = validate_promotion(draft(state="active", channel_states={"SITE": "published"}))
        self.assertEqual(result["state"], "draft")
        self.assertEqual(result["channel_states"]["SITE"], "not_published")


if __name__ == "__main__":
    unittest.main()
