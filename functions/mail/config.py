"""SMTP settings and secrets (Secret Manager): firebase functions:secrets:set <NAME>."""

from firebase_functions.params import SecretParam

# Gmail SMTP (500 emails/day). Set SMTP_LOGIN to the Gmail address and SMTP_PASSWORD to an app password.
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587  # STARTTLS
SMTP_TIMEOUT_SECONDS = 15
MAIL_FROM = "thambilibay@gmail.com"

SMTP_LOGIN = SecretParam("SMTP_LOGIN")
SMTP_PASSWORD = SecretParam("SMTP_PASSWORD")
SECRETS = [SMTP_LOGIN, SMTP_PASSWORD]
