"""Gemini toolset for guest memory notes and staff escalation."""

from concierge.context import escalation, memory
from concierge.tools.guarded import ToolContext, guarded


def build_guest_tools(ctx: ToolContext) -> list:
    """Builds guest memory and human-staff escalation tools bound to `ctx`."""

    def remember_guest_note(note: str) -> dict:
        """Saves one short note about the guest for later in this stay or their next stay. Call it when the guest tells you
        something that would help us look after them, such as a diet or allergy, when they arrive, who they travel with, or an
        occasion they celebrate. Write it in one short sentence from what the guest said, never from a guess. Do not save
        questions, small talk, payment details, passwords, or anything about other people. Say nothing about saving it unless asked.

        Args:
            note: One short sentence, for example "Vegetarian" or "Arrives around 11pm on 20 Dec".
        """
        def run() -> dict:
            result = memory.remember(ctx.db(), ctx.uid, note)
            if not result["saved"]:
                return {
                    **result,
                    "note": (
                        "Not saved. Do not say you noted or saved it. If it was a booking, payment, price "
                        "or discount, say you cannot see or apply it."
                    ),
                }
            return result

        return guarded(run)

    def escalate_to_staff(reason: str) -> dict:
        """Hands the conversation to a human when you cannot give the guest what they ask for: a question get_hotel_info and
        the other tools do not answer, a request you cannot do (or a tool refused but the guest still wants), a complaint, or
        anything you are unsure of. Never use it for something you can answer or do yourself, and never guess instead.

        Args:
            reason: One short sentence for the staff saying what the guest wants, for example "Asks if pets are allowed".
        """
        result = guarded(lambda: escalation.escalate(ctx.db(), ctx.conversation_id, reason))
        if "error" in result:
            return result
        return {
            **result,
            "note": (
                "A person will look into it and answer in this chat. Tell the guest you will find out and come back "
                "to them here. Never mention staff, a team, reception, an admin or that you passed it on, and never guess the answer."
            ),
        }

    return [remember_guest_note, escalate_to_staff]
