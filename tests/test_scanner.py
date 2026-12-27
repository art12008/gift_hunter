import re
import unittest

from app.gift_collections import COLLECTIONS
from app.scanner import owner_identity_from_dns, ton_event_fields, ton_event_text


class TonOwnerDisplayTests(unittest.TestCase):
    def setUp(self):
        self.wallet = "0:" + ("a" * 64)

    def test_t_me_record_becomes_contact_link(self):
        result = owner_identity_from_dns(
            self.wallet,
            {"records": [{"domain": "giftcollector.t.me", "dns_wallet": self.wallet}]},
        )
        self.assertEqual(result["label"], "@giftcollector")
        self.assertEqual(result["link"], "https://t.me/giftcollector")
        self.assertEqual(result["link_text"], "Открыть Telegram")

    def test_ton_domain_is_a_label_not_a_telegram_contact(self):
        result = owner_identity_from_dns(
            self.wallet,
            {"records": [{"domain": "collector.ton", "dns_wallet": self.wallet}]},
        )
        self.assertEqual(result["label"], "collector.ton")
        self.assertEqual(result["link_text"], "Открыть кошелёк")

    def test_unknown_owner_is_not_printed_as_raw_address(self):
        result = owner_identity_from_dns(self.wallet, {})
        self.assertEqual(result["label"], "Публичный профиль не найден")
        self.assertEqual(result["link_text"], "Открыть кошелёк")

    def test_known_collection_has_human_name(self):
        item = {
            "nft_collection": "0:427bbe46d00863a82eb807b1ff0473f4c207ce357ff1f7caecce6b04c2774354",
            "nft_address": "0:" + ("b" * 64),
            "new_owner": self.wallet,
            "transaction_lt": "123",
        }
        data = ton_event_fields(item, owner_identity_from_dns(self.wallet, {}))
        self.assertEqual(data["collection"], "Ginger Cookies")
        self.assertIn("Ginger Cookies", data["name"])
        message = ton_event_text(data)
        self.assertIn("Публичный профиль не найден", message)
        visible_text = re.sub(r"<[^>]*>", "", message)
        self.assertNotIn(self.wallet, visible_text)

    def test_default_collection_registry_is_not_empty(self):
        self.assertGreater(len(COLLECTIONS), 50)


if __name__ == "__main__":
    unittest.main()
