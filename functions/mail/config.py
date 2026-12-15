"""SMTP settings and secrets (Secret Manager): firebase functions:secrets:set <NAME>."""

from firebase_functions.params import SecretParam

# Brevo's free plan sends 300 emails a day. For Gmail use smtp.gmail.com with an app password instead.
SMTP_HOST = "smtp-relay.brevo.com"
SMTP_PORT = 587  # STARTTLS
SMTP_TIMEOUT_SECONDS = 15

SMTP_LOGIN = SecretParam("SMTP_LOGIN")
SMTP_PASSWORD = SecretParam("SMTP_PASSWORD")
MAIL_FROM = SecretParam("MAIL_FROM")  # A sender address the provider has verified.
SECRETS = [SMTP_LOGIN, SMTP_PASSWORD, MAIL_FROM]
