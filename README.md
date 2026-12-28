# Hotel concierge: server

Backend for the Thambili Bay Hotel concierge bot, a demo AI assistant for a fictional hotel. Python on Cloud Functions for Firebase. The web frontend lives in a separate repository.

## Xenia room tools and bookings

Xenia can list the rooms (type, price, features, times), find the rooms free for given dates, and book one. A booking is made only after the guest says yes to the exact room, dates and total (the `create_booking` tool needs `guest_has_confirmed`). It writes the booking to `bookings` and marks every night as booked in `availability` in **one Firestore transaction**: if two guests ask for the same room and nights at the same moment, Firestore retries the second, which then sees the nights taken and gets a "no longer available" answer. The same message cannot book twice (the booking id comes from the message, room and dates), a guest can hold at most 3 upcoming bookings, a stay is at most 14 nights and at most 365 days ahead. After a booking the server (not the model) sends a second message with the exact details and a reference like `TB-1A2B3C`.

Needs `firestore.indexes.json` deployed (`messages` by `conversationId` and `createdAt`); until the index is built Xenia answers from the current message alone. Admins can read `bookings` (rules). Not built yet: payment, cancelling or changing a booking, and a bookings screen in the admin site.

## Payments (Stripe, one-time)

After a booking Xenia's room is **reserved**, not confirmed. The server makes a Stripe Checkout Session (mode `payment`, one-time) for the booking's price, in LKR, and sends the guest a separate message with a **Pay now** button and the time the link expires (30 minutes, `PAYMENT_WINDOW` in `functions/payments/config.py`). Paying keeps the booking (`payment_pending` becomes `confirmed`, and the guest gets a receipt message and a confirmation email with Stripe's receipt PDF, see [Email](#email)). Not paying in time cancels it (`cancelled`), frees its nights and tells the guest.

How the money side is kept safe:

- Card details never reach us: the guest pays on a page hosted by Stripe.
- The API key and the webhook signing secret live in Secret Manager (`STRIPE_SECRET_KEY`, `STRIPE_CHECKOUT_WEBHOOK_KEY`), never in code or the web app.
- The price is worked out on the server from the room, never from the guest or the model; success and cancel addresses are fixed to our site.
- A booking becomes paid only through the `stripe_webhook` function, which checks Stripe's signature on the raw body (and rejects old, replayed requests) before reading anything, ignores events of the other mode (test events on a live key and the other way round), and processes each event id once. It also checks that the paid session is the one we made, for the booking's amount, in LKR.
- Stripe calls that change something use idempotency keys, so a retry never makes a second link or a second refund.
- Every state change is a Firestore transaction that checks the current state first, so a repeated webhook, the sweep and a payment at the last second cannot confirm or cancel twice. If a payment arrives after the booking was cancelled, it is refunded in full.
- `expire_unpaid_bookings` runs every 30 minutes as the backstop for the deadline (it expires the Stripe session first, so a link cannot be paid after the booking is cancelled). Stripe closes the session itself about 30 minutes after the booking (its minimum), and its `checkout.session.expired` event cancels the booking sooner than the sweep would. Each booking has a record in the `payments` collection (same id as the booking: Stripe session, payment intent, event and refund ids, the amount charged and the amount Stripe reports paid, currency, payer email, payment method type, `pending`/`paid`/`expired`/`refunded`/`mismatch`; no card data). A guest can hold at most 2 unpaid bookings.

Setup (test mode first):

1. In the Stripe dashboard (test mode) copy the secret key (`sk_test_...`) and run `firebase functions:secrets:set STRIPE_SECRET_KEY`.
2. Run `firebase functions:secrets:set STRIPE_CHECKOUT_WEBHOOK_KEY` with a placeholder, deploy the functions, and copy the URL of `stripe_webhook` from the deploy output.
3. In Stripe, Developers, Webhooks: add that URL as an endpoint with the events `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed` and `checkout.session.expired`. Copy its signing secret (`whsec_...`), set it with `firebase functions:secrets:set STRIPE_CHECKOUT_WEBHOOK_KEY` and redeploy `stripe_webhook`.
4. Pay with the test card `4242 4242 4242 4242`, any future expiry and any CVC.
5. For live: use the live keys and a live-mode endpoint with its own signing secret.

## Email

When a payment confirms a booking, the guest is emailed a confirmation with Stripe's receipt PDF attached (`Receipt-TB-1A2B3C.pdf`, "paid", with the card), sent to the email they paid with on Stripe. The PDF is downloaded from the charge's `receipt_url` with `/pdf` added to its path. Stripe doesn't document that link, and it only works for invoiced payments, so Checkout makes an invoice (`invoice_creation` in `functions/payments/checkout.py`), and Stripe charges its Invoicing fee for each paid invoice. The seller name and address on the receipt come from the Stripe account's public business details. If the receipt is missing or its download fails, the email still goes out, without the attachment. It goes out once, from the same transaction outcome as the chat receipt, so a repeated webhook never sends it twice. A failed email is logged and never undoes or delays the confirmation, and it is not retried. `functions/mail/sender.py` sends any plain-text email with attachments over SMTP, so other emails can reuse it.

Email goes through SMTP, by default [Brevo](https://www.brevo.com)'s free plan (300 emails a day, no domain needed). Without the secrets (emulator, tests) nothing is sent.

1. Sign up at Brevo, verify the sender address under Senders, and create an SMTP key (SMTP & API, SMTP).
2. Set the secrets: `firebase functions:secrets:set SMTP_LOGIN` (the SMTP login shown there), `SMTP_PASSWORD` (the SMTP key) and `MAIL_FROM` (exactly the verified sender address: Brevo rejects a `+` alias of it, after accepting it over SMTP).
3. Deploy `stripe_webhook` and `expire_unpaid_bookings`, which need these secrets to exist, and `answer`, which makes the Checkout sessions.

To use Gmail instead (500 a day): turn on 2-step verification, create an app password, set `SMTP_HOST = "smtp.gmail.com"` in `functions/mail/config.py`, and use the Gmail address as `SMTP_LOGIN` and `MAIL_FROM` and the app password as `SMTP_PASSWORD`.

## WhatsApp booking channel

Guests can message the hotel's WhatsApp number (+94 71 774 9582) to check rooms, prices, photos and amenities, and to book and pay. On WhatsApp Xenia has only the room and booking tools, plus the menu (`send_menu`, `list_menu_dishes`, sent as a PDF document) so guests can pick a meal plan before booking, but no dining orders, and a prompt section (`concierge/prompts/sections/whatsapp.md`) that declines anything else. The guest's account is their phone number: a Firebase Auth user with no email or password, and one conversation. Every WhatsApp message is saved in `messages` like a website message, with `channel: "whatsapp"`.

- `whatsapp_webhook` checks Meta's `X-Hub-Signature-256` on the raw body, saves the message (the WhatsApp message id makes repeats a no-op) and queues Xenia's answer as for the website.
- `whatsapp_send` runs on every new message and sends the conversation's unsent Xenia and staff messages to WhatsApp in order: text, or a **Pay now** / **Create login** button. The WhatsApp id, or the error, is stored on the message. It relies on `max_instances=1`.
- After payment the chat closes: the guest gets a one-time **Create login** link (`signup?invite=...`, only its SHA-256 is stored in `signupLinks`, valid until the end of check-out day). Sign-up with it needs the WhatsApp number and adds an email and password to the same account, so the website shows the WhatsApp messages in the same conversation. Later WhatsApp messages get a fixed reply with a fresh link, or the login link once registered.

Setup:

1. In the Meta app (WhatsApp, API Setup) copy the **Phone number ID** (not the phone number), a permanent system-user access token, and the App secret (App settings, Basic).
2. Make a verify token: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.
3. Set `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` with `firebase functions:secrets:set`, then deploy.
4. In Meta, WhatsApp, Configuration, Webhook: Callback URL `https://asia-south1-thambili-bay-concierge.cloudfunctions.net/whatsapp_webhook`, the verify token from step 2, Verify and save, then subscribe to **messages**.

Limits: WhatsApp refuses a reply more than 24 hours after the guest's last message (the error is stored on the message); staff replies are not sent to WhatsApp after the chat closes; a guest who already has a website login and books on WhatsApp gets a second account. Locally, the Cloud Tasks emulator returns task names the Admin SDK misreads, so `whatsapp_webhook` and `send_message` answer 500 after queueing; the task still runs.

## Menu items

The dishes of the à la carte menu live in the `menuItems` collection: one document per dish with its meal, category, course, name,
description, price in LKR, labels (vegetarian, vegan, spicy, seafood, gluten-free, dairy-free, contains-nuts), `available`
and `sortOrder`. Pictures are not stored. Load them once with `python scripts/seed_menu.py` (data in
`scripts/menu_items.json`); a dish that is already there only gets fields it lacks. Admins can read the collection; only the server writes it.

Dining requests are checked by `functions/messages/dining.py` (`validate_order`), never by the model: an order is for one meal
(breakfast, lunch or dinner), every dish must be on that meal's menu and available, and there is at most one dish per course
(starter, main course, side, dessert, drink). A dish of another meal is refused with the meal it belongs to. Breakfast has only
mains and drinks, so a breakfast order is one dish and one drink.

## Dining requests

Xenia takes a dining request in four steps, each checked by code (`messages/dining.py`, `messages/dining_request.py`), not by
the model: `list_menu_dishes` (names and prices), `check_dining_order` (one meal, only dishes on that menu, at most one dish per
course, and the guest must be inside their confirmed booking time: check-in time on the first day to check-out time on the last),
then the guest chooses **room** or **restaurant** and confirms, and `place_dining_request` saves the request in `diningRequests`.
A request holds the guest (`uid`, name), the booking and room (`roomId`, `roomNumber`; always the room on the guest's own booking),
the meal, `service` (room or restaurant), the dishes with their prices and each dish's `specialRequest` (what the guest asked for
that dish, like "less sugar"; one clean line of at most 120 characters, empty if none), `totalLKR` and `status: requested`. One request per guest
message, at most three waiting per guest. Admins can read the collection; staff screens and status changes come later.

## Stay context (Xenia's memory)

Only the last few chat messages go to the model, so it used to forget a room or dates mentioned earlier. `messages/stay.py`
reads the guest's own bookings on every reply and adds one line per booking to the prompt: reference, room, dates, nights,
total, check-in/out times and status (staying now, paid, waiting for payment). It covers confirmed and unpaid bookings that
have not ended, up to three, soonest first; cancelled, expired and past ones are left out, so it is always current and
nothing is copied or stored. No payment details or guest name are included. If the read fails Xenia answers without it.

The booking also records who is staying (adults and children), shown in this context. `create_booking` refuses until Xenia's own
previous message read the booking back (room, dates, party, total), and `check_dining_order` makes her ask who a one-person order is
for when the stay has more guests.

Beyond the bookings, Xenia decides what else is worth keeping: when a guest says something that helps us look after them
(a diet or allergy, an arrival time, an occasion) she calls `remember_guest_note` with one short sentence
(`messages/memory.py`, collection `guestMemory/{uid}`, admin-read only). The code only sets limits: 120 characters, 10 notes
per guest (the oldest goes first), no duplicates, nothing that looks like a card or phone number or a password, and notes
expire after a year. The notes go back into the prompt labelled as the guest's own words, below the bookings, which win if
they differ.

## Check-in day reminders

`send_checkin_day_reminders` runs daily at 7:00 AM Sri Lanka time (`0 7 * * *`, `Asia/Colombo`). It finds all `confirmed` bookings whose `checkIn` date is today, loads each room's live details (room name, type, number, amenities, check-in/out times, and any special notice), asks Gemini (`concierge/prompts/checkin_reminder.md`) to compose a warm plain-text arrival greeting, and sends it into the guest's Xenia chat with a deterministic document ID (`<bookingId>-checkin-reminder`) so a booking is never reminded twice. If Gemini is unavailable or omits key details, a warm deterministic fallback message with the exact room details is sent instead.

## Handing a conversation to staff

When Xenia cannot give the guest what they ask for (a question the tools do not answer, a request she cannot do, a complaint,
anything she is unsure of) she calls `escalate_to_staff` (`messages/escalation.py`). The conversation gets `needsAdmin`,
`escalationReason` and `escalatedAt`, and she stays quiet in it: `answer` skips a waiting conversation. The guest is only told
she will find out and come back in the chat, never that it was passed on, and Xenia no longer sends guests to reception.
An admin reply (`admin_send_message`) or `admin_hand_back` clears the flag and Xenia takes over again with the reply in her history.
The dashboard counts and lists the waiting conversations first.

## Layout

```
functions/
  main.py               entry point: exports every deployed function, defines none
  common.py             shared pieces: allowed browser origins, JSON replies
  health.py             the health check function
  users/
    register.py        the register function
    signup.py          sign-up rules: validation, rate limit, account, profile and conversation
  messages/
    send_message.py    the send_message function
    answer_message.py  the answer task: runs a few seconds after a message and saves Xenia's answer
    reply.py           the Gemini call
    hotel.py           the hotel details Xenia looks up
    tools.py           the four tools Xenia can call: hotel facts, room list, free rooms for dates, booking
    booking.py         room search and the booking transaction, and the confirmation text
    chat.py            saving messages: conversation lookup, text rules, message documents
  admin/
    guard.py           shared check for every admin function: POST only, size limit, admin token, JSON, errors
    endpoints.py       the admin functions (writes only; admins read from Firestore directly)
    rooms.py           saves rooms
    availability.py    sets room availability per night
    staff_message.py   saves a staff reply in a guest's conversation
  requirements.txt      runtime packages, pinned
  requirements-dev.txt  adds test tools
  tests/                pytest tests
firebase.json           tells the Firebase CLI what to deploy
firestore.rules         database rules: who may read what from a browser; admins may write rooms and availability
scripts/deploy.sh       production release: rules, then functions
scripts/make_admin.py   grants or revokes the admin claim for an account
scripts/seed_rooms.py   seeds one active room per canonical room type (001–801) with Storage photos
```

## Menu

Dining is à la carte, never a buffet. When a guest asks for the menu, Xenia calls `send_menu`; the server then saves a
separate message with the menu PDF (`document: {url, name}`) and a short text with the serving hours and preparation time
of each meal (`functions/messages/menu.py`). The PDF is in Storage under `menus/`, uploaded by staff; the link and the
times are in `menu.py` (placeholders: set the real ones). Xenia cannot take food orders: she points guests to reception.

## Spa menu

When a guest asks about the spa, its treatments or prices (on the website or WhatsApp), Xenia calls `send_spa_menu`; the
server then saves a separate message with the spa menu PDF and its opening hours (`functions/spa/`). Xenia does not know
the treatment prices and cannot book treatments: guests book them at reception. The link and the hours are in
`spa/constants.py`. Upload the PDF to Storage with the download token that link uses:

```bash
gcloud storage cp thambili-bay-spa-menu.pdf gs://thambili-bay-concierge.firebasestorage.app/menus/thambili-bay-spa-menu.pdf \
  --content-type=application/pdf --custom-metadata=firebaseStorageDownloadTokens=5a4f5479-e0e1-49e1-902f-a4c071ac8b83
```

A new PDF uploaded the same way keeps the same link.

## Room requests

What a guest wants ready in the room (an extra bed, a baby cot) is kept on the booking as `roomRequests`, up to 10 short texts. Two ways to add or remove one: admins and front desk on the Bookings page (`admin_change_room_request`), and Xenia with her `update_room_request` tool when the guest asks in the chat, also on WhatsApp. Room service staff see the requests of the guest who is staying and of the next paid booking, and must tick them when they clean the room. A request adds no charge. For an extra bed, Xenia also calls `escalate_to_staff`, so a person can agree the price.

## Room cleaning

Room service staff tick a checklist (`CleaningTask` in `core/enums.py`, also in the web app), film the room for 30 seconds to 2 minutes, and submit both. The browser uploads the video straight to Storage, to `cleaning/<uid>/<videoId>`; then `submit_cleaning` checks it and saves `roomCleanings/<videoId>`. There is no approval step: the record is kept as proof of how the room was left, and admins can watch the video if a guest complains.

- An admin can assign a room to one staff member (`admin_assign_cleaning`, saved as `cleaningAssignments/<roomId>`). It only decides whose list the room is on: anyone in room service may still clean it. Sending the cleaning ends the assignment.
- The record keeps the booking the room was made ready for (reference and guest name) and the guest's room requests, which must all be ticked. If a request is added while the room is being cleaned, `submit_cleaning` answers 409 and the page shows the new list.
- One video makes one record. Nobody can edit or delete a record from a browser.
- Only admins may view the videos (`storage.rules`), because they can show guests' belongings.
- The server checks that the file is a video of at most 50 MB. It cannot check how long the video is: `durationSeconds` is what the page measured, so the admin should look at the real length when watching.

Videos are deleted after 30 days by a rule on the bucket; the record stays. The release does not set that rule. Run this once, and again if the file changes (it replaces all delete rules on the bucket):

```bash
gcloud storage buckets update gs://thambili-bay-concierge.firebasestorage.app --lifecycle-file=storage.lifecycle.json
```

## Endpoints

Base URL: `https://asia-south1-thambili-bay-concierge.cloudfunctions.net`

| Endpoint | Purpose |
|---|---|
| `GET /health` | Health check |
| `POST /register` | Creates an account, its `users/{uid}` profile and its conversation. JSON body: `name`, `phone` (optional), `email`, `password` (8 to 128 characters). Limited to 5 sign-ups per hour per address and 50 per hour in total. |
| `POST /send_message` | Saves the signed-in user's message in their conversation. Needs the Firebase ID token as `Authorization: Bearer <token>`. JSON body: `text` (1 to 1000 characters). |
| `POST /admin_save_room` | Admin. Creates a room, or updates it when `id` is given. JSON body: `number` (1 to 10 letters, digits or dashes, unique), `type` (`Standard Room`, `Deluxe Room`, `Deluxe Suite`, `Premium Room`, `Premium Suite`, `Luxury Room`, `Luxury Suite`, `Family Suite` or `Villa`), `active` (optional, `true` or `false`, default `true`), `id` (optional, the room to update; 404 if it does not exist). |
| `POST /admin_set_availability` | Admin. Sets a room's status for a range of nights. JSON body: `roomId`, `from` and `to` (`YYYY-MM-DD`, `to` is the end date and is not included, at most 60 nights), `status` (`booked`, `blocked` or `free`), `note` (optional, up to 200 characters). |
| `POST /admin_send_message` | Admin. Saves a staff reply in a guest's conversation, which the guest's chat shows live. JSON body: `conversationId`, `text` (1 to 1000 characters). Saved with the role `staff`; 404 if the conversation does not exist. |
| `POST /submit_cleaning` | Room service staff or admin. Saves a cleaned room. JSON body: `roomId` (an active room), `videoId` (the uploaded file's name), `checklist` (every item), `durationSeconds` (30 to 120), and optionally `bookingId` (the stay the room is made ready for) with `requests` (that booking's room requests, all ticked). 409 if the video was already used, or if the booking or its requests changed. |
| `POST /admin_assign_cleaning` | Admin only. Gives a room's next cleaning to one staff member. JSON body: `roomId` (an active room), `uid` (someone in room service, or `null` for nobody). |
| `POST /admin_change_room_request` | Admin or `bookings.manage`. Adds or removes one room request on a booking. JSON body: `bookingId`, `request` (up to 80 characters), `add` (`true` or `false`). 409 if the booking is over or cancelled, or already has 10. |

The `admin_*` endpoints need the Firebase ID token of an admin account as `Authorization: Bearer <token>`. They answer 401 without a valid token and 403 for an account that is not an admin.

`send_message` also queues the `answer` task (Cloud Tasks) to run 2 to 6 seconds later. It sets `typing` on the conversation, asks Gemini (with the last 12 messages of the conversation and the tools in `messages/tools.py`) and saves the answer as a new message. The site listens to its own conversation and messages in Firestore, so the answer and the typing state arrive live.

Browsers can read active rooms (`active == true`) publicly for the hotel homepage, plus their own conversation and messages once signed in (`firestore.rules`). Admins (accounts with the `admin` claim) can additionally read all conversations, messages, users, rooms (including inactive ones) and availability, and write rooms and availability (valid documents only). Nothing else can be written from a browser.

The admin site reads those collections live from Firestore; only room, availability and staff-reply changes go through the `admin_*` endpoints. Deploy the rules before the site, or the site's reads are denied. Browsers can call the API only from the site's own addresses and from `localhost`.

## Make someone an admin

The account must already exist. The script uses Application Default Credentials (`gcloud auth application-default login`) for the `thambili-bay-concierge` project:

```bash
cd functions
venv/bin/python ../scripts/make_admin.py someone@example.com
venv/bin/python ../scripts/make_admin.py someone@example.com --revoke
venv/bin/python ../scripts/make_restaurant.py kitchen@example.com
venv/bin/python ../scripts/make_room_service.py roomservice@example.com
```

The person must sign out and sign in again for the change to apply. Removing admin (`--revoke`) stops the admin functions at once, but the person's browser can still read the dashboard data through the Firestore rules until their sign-in token expires, up to an hour, because rules cannot check revocation.

## Run the tests

Needs Python 3.13.

```bash
cd functions
python3.13 -m venv venv
./venv/bin/pip install -r requirements-dev.txt
./venv/bin/python -m pytest
```

## Run locally with the emulators

Runs Authentication, Firestore, Storage and the functions on your machine. Nothing touches the live project. Needs Java 21 or newer.

```bash
firebase emulators:start --project thambili-bay-concierge
```

On macOS, set these first or the function crashes when it creates an account:

```bash
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES NO_PROXY='*'
```

The endpoints are then at `http://127.0.0.1:5001/thambili-bay-concierge/asia-south1`.

## Deploy

Merging `master` into the `production` branch (through a pull request) runs the `release` workflow. It runs the tests, then `scripts/deploy.sh`, which deploys the Firestore rules first and the functions second.

To deploy by hand:

```bash
./scripts/deploy.sh
```

Functions run in `asia-south1` with at most one instance, to keep costs at zero. `firestore.rules` allows public reads of active rooms (`active == true`), lets a signed-in user read only their own conversation and messages, lets admins also read conversations, messages, users, all rooms and availability, and lets admins write rooms and availability; every other write is denied, so only this server writes the rest.

## Secrets

Secrets live in Google Secret Manager, never in this repository:

```bash
firebase functions:secrets:set SECRET_NAME --project thambili-bay-concierge
```

The Gemini key is the `GEMINI_API_KEY` secret. Enable the Secret Manager and Cloud Tasks APIs on the project before the first deploy. Locally the emulator reads secrets from `functions/.secret.local` (keep it out of git); without it Xenia answers with an apology.

## Workflow

- `master` is protected. Every change goes through a pull request.
- A pull request can be merged only after the owner adds the `approved` label.
- Branch names: `feat/server-0001`, `fix/server-0002`, `chore/server-0003`. The number increases by one for each change.

## License

No license. The source is public for review only. All rights reserved.

### Refund policy and cancelling

`functions/payments/policy.py` holds the policy (`TIERS`) and its text. Percent refunded by days before check-in: 30 or more days 100%, 21 to 29 days 90%, 14 to 20 days 75%, 7 to 13 days 50%, fewer than 7 days 25% (10%, 25%, 50% and 75% deducted). The text is in the payment message and in `get_hotel_info("cancellation_and_refunds")`, so Xenia quotes it when asked.

A guest cancels through Xenia: `check_cancellation` (no changes, gives the refund amount) then, after the guest says yes, `cancel_booking`. The booking becomes `cancelled`, only its nights are freed, and a partial Stripe refund of the policy amount goes to the original card (idempotency key `guest-refund-<bookingId>`). The booking and its `payments` record keep `refundLKR`, `refundPercent`, `refundStatus` (`done`/`failed`) and the Stripe refund id. If Stripe fails the cancellation stands, `refundStatus` is `failed` and the guest is told reception will send the refund: check bookings with `refundStatus == "failed"` by hand. A stay that has started cannot be cancelled by Xenia. Unpaid bookings cancel with nothing to refund.
