"""WhatsApp Cloud API secrets (Secret Manager): firebase functions:secrets:set <NAME>."""

from firebase_functions.params import SecretParam

WHATSAPP_ACCESS_TOKEN = SecretParam("WHATSAPP_ACCESS_TOKEN")
WHATSAPP_APP_SECRET = SecretParam("WHATSAPP_APP_SECRET")
WHATSAPP_VERIFY_TOKEN = SecretParam("WHATSAPP_VERIFY_TOKEN")
WHATSAPP_PHONE_NUMBER_ID = SecretParam("WHATSAPP_PHONE_NUMBER_ID")
