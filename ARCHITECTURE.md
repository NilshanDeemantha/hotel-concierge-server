# Server Architecture Guide

This document describes the layered Python architecture, dependency boundaries, and module conventions for `hotel-concierge-server` (Firebase Cloud Functions on Python 3.13, Firestore, Cloud Tasks, Gemini, and Stripe).

---

## 1. Layered Dependency Model

Dependencies flow strictly downward from entry points to pure foundation layers. Lower layers never import from higher layers, eliminating circular dependencies and keeping business logic fast and testable.

```
Layer 4  functions/main.py            Firebase CLI entry point exporting all deployed Cloud Functions
         functions/health.py          GET /health endpoint
Layer 3  Domain packages              users/ · admin/ · cleaning/ · bookings/ · dining/ · spa/ · payments/ · concierge/ · whatsapp/ · mail/
Layer 2  functions/repositories/      Firestore collection queries, transactions, and atomic batch writers
Layer 1  functions/utils/             Pure framework-independent utilities (datetime, text, formatting, rate_limit)
Layer 0  functions/core/              Shared configuration, StrEnums, unified error hierarchy, and HTTP/auth helpers
```

---

## 2. Package Layout

| Package | Responsibility |
| --- | --- |
| `core/` | Single source of truth for region, timezone, Storage URL prefixes, CORS, query caps (`config.py`), centralized `BaseStrEnum` definitions (`enums.py`), unified exception hierarchy (`errors.py`), and shared HTTP guards/Bearer auth (`http.py`). |
| `utils/` | Pure, testable helper modules: `datetime_utils.py` (Sri Lanka clock, ISO dates, night ranges, formatting), `text_utils.py` (normalization, sanitization, fuzzy matching, stable IDs), `formatting.py` (LKR currency, pluralization), and `rate_limit.py` (`SlidingWindowRateLimiter`). |
| `repositories/` | Collection-scoped Firestore persistence: `availability_repo.py`, `rooms_repo.py`, `bookings_repo.py`, `menu_repo.py`, `messages_repo.py`, and `users_repo.py`. |
| `users/` | Guest registration split into `constants.py` (regexes & rate-limit caps), `validation.py`, `service.py` (rate limit + atomic Auth/Firestore provisioning with rollback), and thin `register.py` HTTP endpoint. |
| `admin/` | Staff dashboard write API: `constants.py` (limits, regexes, enum-derived action arrays), `guard.py` (revocation-checked admin Bearer guard), `room_validation.py`, `rooms.py`, `availability.py`, `staff_message.py`, `hand_back.py`, `room_requests.py`, and thin `endpoints.py`. |
| `cleaning/` | Room cleaning evidence: `constants.py` (video length and size limits), `service.py` (assigns a room to a staff member; checks and saves the record of a cleaned room), and `handlers.py` (`submit_cleaning`). The admin endpoints are in `admin/endpoints.py`. |
| `bookings/` | Room discovery & reservation domain: `constants.py` (stay limits & photo caps), `validation.py` (stay rules), `catalog.py` (room list, free-room search, unseen photos), `service.py` (transactional `book_room`), `room_requests.py` (what a guest wants ready in the room), and `messages.py` (deterministic confirmation text). |
| `dining/` | À la carte dining domain: `constants.py` (menu PDF metadata, enum-derived meal/course/service maps & limits), `menu.py` (PDF & meal hours), `validation.py` (fuzzy dish matching & one-per-course rules), `service.py` (in-stay check & idempotent request creation), and `messages.py`. |
| `spa/` | Spa menu: `constants.py` (spa menu PDF link & opening hours) and `menu.py` (the idempotent PDF message). |
| `payments/` | One-time Stripe Checkout domain: `constants.py` (Stripe windows, webhook event groups, refund tiers & policy text), `config.py`, `policy.py`, `checkout.py`, `transactions.py` (atomic confirm/cancel Firestore transactions), `lifecycle.py` (paid/late-refund/overdue sweep), `refunds.py`, `notices.py`, `receipt.py` (confirmation email with Stripe's receipt PDF), and `webhook.py`. |
| `concierge/` | Xenia AI concierge & guest chat, cleanly split by AI concern: `constants.py` (model config, delays, reminder schedule, regexes, enum tuples), `prompts/` (`sections/*.md` Markdown prompt templates, `checkin_reminder.md`, `knowledge.py` static hotel facts, `builder.py`), `context/` (`stay.py`, `memory.py`, `escalation.py`), `tools/` (`guarded.py`, `hotel_tools.py`, `room_tools.py`, `booking_tools.py`, `dining_tools.py`, `spa_tools.py`, `guest_tools.py`, `registry.py`), `runtime/` (`effects.py`, `chat.py`, `reply.py`, `reminders.py`), and `handlers/` (`send_message.py`, `answer_message.py`, `checkin_reminder.py`). |
| `whatsapp/` | WhatsApp Cloud API booking channel: `constants.py`, `config.py` (secrets), `client.py` (Graph send), `inbound.py` (signature check, rate limit, save the guest's message, queue Xenia), `guests.py` (phone-number account and conversation, close after payment), `outbound.py` (sends new Xenia/staff messages as text or a CTA button, in order), and `handlers.py` (`whatsapp_webhook`, `whatsapp_send` Firestore trigger). One-time sign-up links live in `users/signup_links.py`. |
| `mail/` | Transactional guest email over SMTP (Brevo free plan by default): `config.py` (host, secrets) and `sender.py` (one plain-text email with attachments; skipped when not configured). |

---

## 3. Architectural Principles

- **Small, single-responsibility files**: Separate constants, validation, persistence, business orchestration, message copy, and HTTP/task decorators into small modules (~25–90 lines) rather than multi-hundred-line files.
- **Enum-backed constants & per-folder `constants.py`**: Shared categorical domains (Firestore collection names, room types, amenities, statuses, cancel reasons, meals, courses, roles, webhook events, hotel topics) live as `BaseStrEnum` subclasses in `core/enums.py` with `.values()` / `.value_list()` helpers so arrays and lookup maps derive from a single source of truth. Each domain folder owns a dedicated `constants.py` for its local limits, regexes, labels, and enum-derived collections.
- **Modular Markdown prompts**: Xenia's system prompt is authored as focused Markdown templates under `concierge/prompts/sections/` (`persona.md`, `booking.md`, `dining.md`, `guardrails.md`), ordered by `PromptSection` in `core/enums.py` and rendered by `concierge/prompts/builder.py` with live hotel facts and refund policy injected via `string.Template`.
- **Typed side-effect accumulation**: AI tool calls record follow-up notices (booking confirmations, payment links, menu PDFs, dining receipts, cancellations) in a structured `ReplyEffects` dataclass (`concierge/runtime/effects.py`) instead of passing mutable list out-parameters through multiple layers.
- **Unified error contract**: Endpoints catch `HttpError` (`SignupError`, `AdminError`, `ChatError`); AI tool wrappers catch `DomainError` (`BookingError`, `DiningError`, `PaymentError`) so Gemini never receives unhandled stack traces.
- **Repository boundary**: All Firestore transaction patterns (availability month reads, booking night release, batched message + conversation updates) live in `repositories/` so domains never cross-import private helpers from sibling domains.
- **Server-authoritative notices & pricing**: Prices, confirmation messages, payment links, refund calculations, menu PDFs, and dining receipts are always computed and written deterministically by server code—never by the LLM.

---

## 4. Scaling Playbook

- **Adding a new HTTP endpoint**:
  1. Add input validation in `<domain>/validation.py` and orchestration in `<domain>/service.py`.
  2. Expose a thin `@https_fn.on_request(cors=POST_ONLY_CORS)` handler using `core.http.run_post_endpoint` (or `admin.guard.run` for staff endpoints).
  3. Re-export the function in `functions/main.py` (`__all__`) so Firebase CLI deploys it.
- **Adding or editing Xenia prompt instructions**:
  1. Edit the relevant section template under `concierge/prompts/sections/` (or add a new section file + `PromptSection` enum member in `core/enums.py`).
  2. Add/update assertions in `functions/tests/` to cover the rule.
- **Adding a new Xenia AI tool**:
  1. Implement the domain rule and Firestore access under its domain package and `repositories/`.
  2. Add the tool function to the relevant file under `concierge/tools/` (or a new `<domain>_tools.py`) wrapped in `guarded(...)`, using `ToolContext` and `ReplyEffects`.
  3. Register it in `concierge/tools/registry.py` and add unit tests under `functions/tests/`.
