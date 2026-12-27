import hashlib
import hmac
import json
import time
import unittest
from urllib.parse import urlencode

from app.webapp import verify_init_data


class MiniAppAuthTests(unittest.TestCase):
    def test_official_secret_key_vector(self):
        token = "5768337691:AAH5YkoiEuPk8-FZa32hStHTqXiLPtAEhx8"
        result = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).hexdigest()
        self.assertEqual(
            result,
            "a5c609aa52f63cb5e6d8ceb6e4138726ea82bbc36bb786d64482d445ea38ee5f",
        )

    def test_valid_init_data(self):
        token = "123456:secret"
        fields = {
            "auth_date": str(int(time.time())),
            "query_id": "test-query",
            "user": json.dumps({"id": 12345, "first_name": "Test"}, separators=(",", ":")),
        }
        check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        self.assertEqual(verify_init_data(urlencode(fields), token), 12345)

    def test_invalid_hash(self):
        self.assertIsNone(verify_init_data("auth_date=1&hash=bad", "123456:secret"))


if __name__ == "__main__":
    unittest.main()
