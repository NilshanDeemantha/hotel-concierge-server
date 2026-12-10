"""Unified exception hierarchy for HTTP endpoints and guest-facing domain rules."""


class AppError(Exception):
    """Base error carrying a clean, user-safe message."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class HttpError(AppError):
    """Error mapped directly to an HTTP status code and JSON error response."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class DomainError(AppError):
    """Business-rule refusal meant to be relayed to the guest in plain words."""


class SignupError(HttpError):
    """Validation, rate-limit, or duplicate-account error during sign-up."""


class AdminError(HttpError):
    """Authorization, validation, or conflict error on admin endpoints."""


class ChatError(HttpError):
    """Authentication or message validation error on guest chat endpoints."""


class ReviewError(HttpError):
    """Authentication, ownership, validation, or duplicate error on review submission."""


class BookingError(DomainError):
    """Room search, availability, booking, or cancellation refusal."""


class DiningError(DomainError):
    """Menu validation or dining request refusal."""


class PaymentError(DomainError):
    """Stripe checkout link creation or payment window refusal."""
