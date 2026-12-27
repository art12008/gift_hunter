import os
import tempfile
import unittest

from app.database import Database
from app.gift_collections import COLLECTIONS


class CollectionPreferenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.temp_dir.name, "test.sqlite3"))
        await self.db.init()
        self.user_id = 123456
        await self.db.add_user(self.user_id)
        self.first, self.second = list(COLLECTIONS)[:2]

    async def asyncTearDown(self):
        self.temp_dir.cleanup()

    async def test_default_is_all_collections(self):
        settings = await self.db.get_user(self.user_id)
        self.assertEqual(settings["collection_mode"], "all")
        self.assertEqual(settings["collection_addresses"], [])
        self.assertEqual(set(await self.db.get_active_collection_scopes()), set(COLLECTIONS))

    async def test_selected_collections_are_saved_and_used_for_scanning(self):
        settings = await self.db.set_collection_preferences(
            self.user_id, "selected", [self.first.upper()]
        )
        self.assertEqual(settings["collection_mode"], "selected")
        self.assertEqual(settings["collection_addresses"], [self.first])
        self.assertEqual(await self.db.get_active_collection_scopes(), [self.first])

        users = await self.db.get_users()
        self.assertEqual(len(users), 1)
        self.assertEqual(users[0][0], self.user_id)
        self.assertEqual(users[0][2], "selected")
        self.assertEqual(users[0][3], {self.first})

    async def test_unknown_collection_is_rejected(self):
        with self.assertRaises(ValueError):
            await self.db.set_collection_preferences(
                self.user_id, "selected", ["0:" + ("f" * 64)]
            )

    async def test_selected_mode_requires_one_collection(self):
        with self.assertRaises(ValueError):
            await self.db.set_collection_preferences(self.user_id, "selected", [])

    async def test_indexed_gifts_only_show_for_public_telegram_wallets(self):
        wallet = "0:" + ("a" * 64)
        await self.db.upsert_gift_item({
            "nft_address": "0:" + ("b" * 64),
            "collection_address": self.first,
            "collection_name": COLLECTIONS[self.first],
            "item_index": "42",
            "gift_name": "Test Gift #42",
            "image_url": "https://example.com/gift.jpg",
            "owner_address": wallet,
        })

        self.assertEqual(await self.db.get_found_gift_items(self.user_id), [])
        self.assertEqual(await self.db.get_next_unchecked_wallet(), wallet)

        await self.db.set_wallet_identity(
            wallet, "giftcollector", "giftcollector.t.me", "https://t.me/giftcollector"
        )
        results = await self.db.get_found_gift_items(self.user_id)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["username"], "giftcollector")
        self.assertEqual(results[0]["gift_name"], "Test Gift #42")
        self.assertEqual(results[0]["owner_link"], "https://t.me/giftcollector")
        self.assertIsNone(await self.db.get_next_unchecked_wallet())
        status = await self.db.get_holder_index_status(self.user_id)
        self.assertEqual(status["indexed_items"], 1)
        self.assertEqual(status["wallets_checked"], 1)
        self.assertEqual(status["profiles_found"], 1)

        await self.db.set_collection_preferences(self.user_id, "selected", [self.second])
        self.assertEqual(await self.db.get_found_gift_items(self.user_id), [])

    async def test_dashboard_events_follow_selected_collections(self):
        await self.db.add_event(
            {
                "event_type": "nft_transfer",
                "name": "First gift",
                "collection": COLLECTIONS[self.first],
                "collection_address": self.first,
                "owner": "@holder",
                "link": "https://tonviewer.com/first",
            },
            event_key="first-event",
        )
        await self.db.add_event(
            {
                "event_type": "nft_transfer",
                "name": "Second gift",
                "collection": COLLECTIONS[self.second],
                "collection_address": self.second,
                "owner": "@holder2",
                "link": "https://tonviewer.com/second",
            },
            event_key="second-event",
        )

        self.assertEqual(len(await self.db.get_events(20, self.user_id)), 2)
        await self.db.set_collection_preferences(self.user_id, "selected", [self.first])
        events = await self.db.get_events(20, self.user_id)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["name"], "First gift")


if __name__ == "__main__":
    unittest.main()
