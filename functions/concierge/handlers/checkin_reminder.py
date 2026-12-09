"""Scheduled 7:00 AM hotel-time Cloud Function that sends check-in day reminders via Xenia."""

from firebase_admin import firestore
from firebase_functions import options, scheduler_fn

from concierge.constants import CHECKIN_REMINDER_SCHEDULE, CHECKIN_REMINDER_TIMEZONE
from concierge.runtime import reminders
from concierge.runtime.reply import GEMINI_API_KEY


@scheduler_fn.on_schedule(
    schedule=CHECKIN_REMINDER_SCHEDULE,
    timezone=scheduler_fn.Timezone(CHECKIN_REMINDER_TIMEZONE),
    secrets=[GEMINI_API_KEY],
    retry_count=0,
    memory=options.MemoryOption.MB_256,
)
def send_checkin_day_reminders(event: scheduler_fn.ScheduledEvent) -> None:
    """Sends a warm AI-generated check-in morning reminder to guests arriving today."""
    done = reminders.send_checkin_reminders(firestore.client())
    print(f"send_checkin_day_reminders: {done}")
