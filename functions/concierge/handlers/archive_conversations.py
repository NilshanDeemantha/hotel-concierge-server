"""Scheduled 6:00 PM hotel-time Cloud Function that archives conversations 2 days after check-out."""

from firebase_admin import firestore
from firebase_functions import options, scheduler_fn

from concierge.constants import ARCHIVE_CONVERSATIONS_SCHEDULE, ARCHIVE_CONVERSATIONS_TIMEZONE
from concierge.runtime import archiving


@scheduler_fn.on_schedule(
    schedule=ARCHIVE_CONVERSATIONS_SCHEDULE,
    timezone=scheduler_fn.Timezone(ARCHIVE_CONVERSATIONS_TIMEZONE),
    retry_count=0,
    memory=options.MemoryOption.MB_256,
)
def archive_checked_out_conversations(event: scheduler_fn.ScheduledEvent) -> None:
    """Archives guest conversations whose confirmed stay checked out 2 days ago."""
    done = archiving.archive_checked_out_conversations(firestore.client())
    print(f"archive_checked_out_conversations: {done}")
