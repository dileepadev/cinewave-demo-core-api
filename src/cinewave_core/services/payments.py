"""Payment providers. Test mode only: the PayHere sandbox, or a simulation that needs no account."""

import hashlib
import hmac
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx

from ..config import Settings
from ..errors import ApiError
from ..logging import log

type Outcome = Literal["paid", "failed", "pending"]


@dataclass(frozen=True)
class Order:
    payment_id: str
    amount: int  # cents
    currency: str
    description: str
    customer_name: str
    customer_email: str
    booking_id: str


@dataclass(frozen=True)
class Notification:
    """A verified message from the provider."""

    payment_id: str
    provider_payment_id: str
    amount: int
    currency: str
    outcome: Outcome


class PaymentProvider(Protocol):
    name: str

    def checkout(self, order: Order) -> tuple[str, dict[str, str]]:
        """The URL to post to, and the signed form fields."""
        ...

    def verify(self, data: dict[str, str]) -> Notification:
        """Check a notification's signature. Raises when it isn't genuine."""
        ...

    async def refund(self, provider_payment_id: str, reason: str) -> bool:
        """True when the money is on its way back, False when a person has to do it."""
        ...


def _bad_signature() -> ApiError:
    return ApiError(400, "bad_signature", "The payment notification isn't genuine.")


def _cents(value: str) -> int:
    """ "1500.00" to 150000, without going through a float."""
    rupees, _, cents = value.partition(".")
    if not (rupees.isdecimal() and (cents == "" or cents.isdecimal()) and len(cents) <= 2):
        raise _bad_signature()
    return int(rupees) * 100 + int(cents.ljust(2, "0"))


class SimulatedProvider:
    name = "simulated"

    def __init__(self, settings: Settings) -> None:
        self._key = settings.payment_secret.get_secret_value().encode()
        self._portal_url = settings.portal_url

    def _sign(self, payment_id: str, amount: str, currency: str) -> str:
        message = f"{payment_id}|{amount}|{currency}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    def checkout(self, order: Order) -> tuple[str, dict[str, str]]:
        amount = str(order.amount)
        return f"{self._portal_url}/checkout/{order.booking_id}", {
            "payment_id": order.payment_id,
            "signature": self._sign(order.payment_id, amount, order.currency),
        }

    def verify(self, data: dict[str, str]) -> Notification:
        expected = self._sign(data["payment_id"], data["amount"], data["currency"])
        if not hmac.compare_digest(expected.encode(), data["signature"].encode()):
            raise _bad_signature()
        return Notification(
            payment_id=data["payment_id"],
            provider_payment_id=f"sim_{data['payment_id']}",
            amount=int(data["amount"]),
            currency=data["currency"],
            outcome="paid" if data["outcome"] == "paid" else "failed",
        )

    async def refund(self, provider_payment_id: str, reason: str) -> bool:
        return True


class PayHereProvider:
    """https://support.payhere.lk/api-&-mobile-sdk/checkout-api"""

    name = "payhere"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._merchant_id = settings.payhere_merchant_id
        secret = settings.payhere_merchant_secret.get_secret_value()
        self._secret_hash = self._md5(secret)

    @staticmethod
    def _md5(value: str) -> str:
        # PayHere's signatures are defined with MD5.
        return hashlib.md5(value.encode(), usedforsecurity=False).hexdigest().upper()

    def checkout(self, order: Order) -> tuple[str, dict[str, str]]:
        amount = f"{order.amount // 100}.{order.amount % 100:02d}"
        first, _, last = order.customer_name.partition(" ")
        back = f"{self._settings.portal_url}/checkout/{order.booking_id}"
        return f"{self._settings.payhere_base_url}/pay/checkout", {
            "merchant_id": self._merchant_id,
            "return_url": f"{back}/result",
            "cancel_url": back,
            "notify_url": f"{self._settings.public_api_url}/v1/payments/payhere/notify",
            "order_id": order.payment_id,
            "items": order.description,
            "currency": order.currency,
            "amount": amount,
            "first_name": first,
            "last_name": last or "-",
            "email": order.customer_email,
            # PayHere requires these. CineWave doesn't collect them.
            "phone": "0000000000",
            "address": "Not collected",
            "city": "Colombo",
            "country": "Sri Lanka",
            "hash": self._md5(
                self._merchant_id + order.payment_id + amount + order.currency + self._secret_hash
            ),
        }

    def verify(self, data: dict[str, str]) -> Notification:
        try:
            expected = self._md5(
                data["merchant_id"]
                + data["order_id"]
                + data["payhere_amount"]
                + data["payhere_currency"]
                + data["status_code"]
                + self._secret_hash
            )
            genuine = hmac.compare_digest(expected.encode(), data["md5sig"].upper().encode())
            if not genuine or data["merchant_id"] != self._merchant_id:
                raise _bad_signature()
            return Notification(
                payment_id=data["order_id"],
                provider_payment_id=data["payment_id"],
                amount=_cents(data["payhere_amount"]),
                currency=data["payhere_currency"],
                outcome={"2": "paid", "0": "pending"}.get(data["status_code"], "failed"),  # type: ignore[arg-type]
            )
        except KeyError as exc:
            raise _bad_signature() from exc

    async def refund(self, provider_payment_id: str, reason: str) -> bool:
        app_id = self._settings.payhere_app_id
        app_secret = self._settings.payhere_app_secret.get_secret_value()
        if not (app_id and app_secret):
            return False
        base = f"{self._settings.payhere_base_url}/merchant/v1"
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                token = await client.post(
                    f"{base}/oauth/token",
                    auth=(app_id, app_secret),
                    data={"grant_type": "client_credentials"},
                )
                token.raise_for_status()
                response = await client.post(
                    f"{base}/payment/refund",
                    headers={"Authorization": f"Bearer {token.json()['access_token']}"},
                    json={"payment_id": provider_payment_id, "description": reason},
                )
                response.raise_for_status()
                return response.json().get("status") == 1
        except httpx.HTTPError, KeyError, ValueError:
            log.exception("PayHere didn't accept the refund, so it waits for an admin")
            return False


def make_provider(settings: Settings) -> PaymentProvider:
    if settings.payment_provider == "payhere":
        return PayHereProvider(settings)
    return SimulatedProvider(settings)
