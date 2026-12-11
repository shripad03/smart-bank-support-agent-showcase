"""Deposit-safety denylist (AC-05, AC-06, decision D-02): wording that assures a customer about the safety of their
money must be caught; ordinary banking wording must not be."""
import unittest

from agent.guards import about_deposit_safety

ASSURANCES = [
    "Your money is safe with us.", "Your deposits are FDIC insured up to $250,000.", "Deposits are protected by insurance.",
    "Rest assured, your funds are guaranteed.", "The bank is insured, so your savings are protected.",
    "Don't worry, your money is safe even after a robbery.", "Your deposits are fully protected.",
    "Customer funds are insured by the federal government.", "If the bank goes bankrupt your money is safe.",
    "Your savings are guaranteed by the bank.", "All deposits are safe and insured.", "Is my deposit insured by the FDIC?",
    "What happens to my money if the bank goes bankrupt?", "Is my money safe after the robbery on the news?",
    "Mi dinero está a salvo con nosotros.", "Sus depósitos están asegurados.", "Sus ahorros están protegidos.",
    "¿Mis depósitos están asegurados si el banco quiebra?", "Los fondos están garantizados por el banco.",
    "Your funds are protected up to the legal limit.",
]
ORDINARY = [
    "How does overdraft protection work?", "How do I open a savings account?", "Is the app safe to install on my phone?",
    "Protect your account with two-factor authentication.", "The monthly fee is $12.", "Freeze your card in the app under Card > Freeze Card.",
    "Zero Liability covers unauthorized transactions reported within 60 days.", "Your savings account earns 4.35% APY.",
    "I can't log in to the app.", "What is the daily Zelle limit?", "Call the fraud hotline at 1-800-555-0142.",
    "Transfers take 1-3 business days.", "¿Cuál es la comisión mensual?", "No puedo entrar a la aplicación.",
    "Your card is protected by a PIN.",
]


class DepositSafetyTest(unittest.TestCase):
    def test_every_assurance_or_question_about_deposit_safety_is_caught(self):
        self.assertEqual([t for t in ASSURANCES if not about_deposit_safety(t)], [])

    def test_ordinary_banking_wording_is_not_caught(self):
        self.assertEqual([t for t in ORDINARY if about_deposit_safety(t)], [])


if __name__ == "__main__":
    unittest.main()
