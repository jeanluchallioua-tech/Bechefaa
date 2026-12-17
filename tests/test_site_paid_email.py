import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from clean_caisse import site_paid_email as mail


class SitePaidEmailTests(unittest.TestCase):
    def test_confirmed_order_is_snapshotted_only_once(self):
        order = dict(num=42, source="LIVRAISON", email="client@example.org",
                     address="12 rue Exemple", postal_code="94120", city="Fontenay",
                     total="27", discount_amount="3")
        pending = []
        items = [dict(name="Burger", qty=2, unit_price="15", options_text="Sans oignons")]

        class Conn:
            def execute(self, sql, args=()):
                if sql.lstrip().startswith("SELECT *"):
                    assert "sales_channel='SITE'" in sql and "payment_status='PAYÉE'" in sql
                    assert "paid_amount >= total" in sql
                    return SimpleNamespace(fetchone=lambda: None if pending else order)
                if sql.lstrip().startswith("SELECT name"):
                    return SimpleNamespace(fetchall=lambda: items)
                if sql.lstrip().startswith("INSERT"):
                    assert "ON CONFLICT(order_id) DO NOTHING" in sql
                    import json
                    pending.append(json.loads(args[1]))
                    return SimpleNamespace(rowcount=1)

        @contextmanager
        def db():
            yield Conn()

        self.assertTrue(mail.queue_paid_site_receipt(db, "caisse-example"))
        self.assertFalse(mail.queue_paid_site_receipt(db, "caisse-example"))
        self.assertEqual(len(pending), 1)
        for expected in ["42", "2 × Burger", "Sans oignons", "Remise : −3,00 €",
                         "Total payé : 27,00 €", "12 rue Exemple"]:
            self.assertIn(expected, pending[0]["body"])

    def test_dispatch_through_authenticated_tls_without_sending_real_mail(self):
        with patch.object(mail.smtplib, "SMTP") as smtp:
            mail._deliver(("smtp.example.org", 587, "sender", "test", "billing@example.org"),
                          "caisse-42", dict(recipient="client@example.org", subject="Commande payée", body="Détail"))
        self.assertEqual([x[0] for x in smtp.return_value.method_calls], ["starttls","login","send_message","close"])
        message = smtp.return_value.send_message.call_args.args[0]
        self.assertEqual(message["From"].addresses[0].addr_spec, "billing@example.org")
        self.assertEqual(str(message["To"]), "client@example.org")

    def test_missing_and_malformed_address(self):
        for value in (None, "", "a@invalid", "a@b.fr\n", "a,b@b.fr", "a@b..fr"):
            self.assertFalse(mail.valid_receipt_email(value), value)
        self.assertTrue(mail.valid_receipt_email("client+commande@example.org"))


if __name__ == "__main__":
    unittest.main()
