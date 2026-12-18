import ast
import hmac
import json
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace


def payment_functions():
    path = Path(__file__).resolve().parents[1] / "clean_caisse/mollie_payments_isolated_phase6.py"
    tree = ast.parse(path.read_text())
    names = {"_payment_metadata", "_payment_order_id", "_receipt_access",
             "_paid_site_receipt", "_finalize_payment"}
    tree.body = [node for node in tree.body if getattr(node, "name", "") in names]
    env = {"hmac": hmac, "json": json}
    exec(compile(tree, str(path), "exec"), env)
    return env


class MollieSiteReceiptTest(unittest.TestCase):
    def test_only_confirmed_paid_and_dispatched_with_matching_token_gets_receipt(self):
        env = payment_functions()
        token = "A" * 43
        payment = {"id": "tr_example", "status": "paid",
                   "metadata": json.dumps({"order_id": "site-id", "receipt_token": token})}
        order = {"num": 42, "source": "LIVRAISON", "total": 29.5, "discount_amount": 2,
                 "phone": "private", "address": "private", "email": "private"}
        writes = []
        dispatch = []
        reads = []

        def execute(query, params):
            reads.append((query, params))
            return SimpleNamespace(
                fetchone=lambda: order,
                fetchall=lambda: [{"name": "Burger", "qty": 2, "options_text": "Sans oignons"}],
            )

        @contextmanager
        def db():
            yield SimpleNamespace(transaction=nullcontext, execute=execute)

        payment_state = {"payment_status": "PAYÉE"}

        def send(*args):
            dispatch.append(args)
            return {"ok": False, "status_code": 409, "status": "En préparation"}

        env.update(
            _mollie_key=lambda: "test-key", _mollie_request=lambda *a, **k: payment,
            _apply_paid_payment=lambda *args: writes.append(args) or payment_state,
            _send_paid_order_to_kitchen=send,
            _sync_mollie_refunds_for_payment=lambda *args: [],
        )

        def finalize(given):
            return env["_finalize_payment"](None, db, None, "tr_example", receipt_token=given)

        for given in (None, "B" * 43):
            self.assertNotIn("receipt", finalize(given))
        self.assertEqual(reads, [])
        out = finalize(token)
        self.assertEqual(out["receipt"]["items"], [{"name": "Burger", "qty": 2, "options": "Sans oignons"}])
        self.assertEqual(out["receipt"]["total"], 29.5)
        self.assertNotIn("private", json.dumps(out))
        self.assertEqual(reads[0][1], ("site-id",))
        self.assertTrue(out["kitchen"]["already_sent"])

        payment_state["payment_status"] = "PARTIELLEMENT PAYÉE"
        self.assertNotIn("receipt", finalize(token))
        self.assertEqual(len(dispatch), 3)
        payment["status"] = "open"
        self.assertNotIn("receipt", finalize(token))
        self.assertEqual(len(writes), 4)


if __name__ == "__main__":
    unittest.main()
