"""Gemini toolset for the spa menu PDF."""

from concierge.tools.guarded import ToolContext


def build_spa_tools(ctx: ToolContext) -> list:
    """Builds the spa menu tool bound to `ctx`."""

    def send_spa_menu() -> dict:
        """Sends the guest the spa menu as a PDF in the chat: every massage and treatment with how long it takes and its
        price in LKR, and the opening hours. Call it whenever the guest asks about the spa, its treatments, massages or
        their prices. The PDF is sent automatically: never write links or prices yourself. You cannot book treatments:
        guests book them at reception.
        """
        ctx.effects.spa_menu = True
        return {
            "sent": True,
            "note": "The spa menu PDF is sent as a separate message. Say in one short sentence that you are sending it.",
        }

    return [send_spa_menu]
