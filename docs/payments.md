# Payments

Test mode only. No real money moves with either provider.

1. The customer holds seats. The server sets the price.
2. `POST /v1/bookings/{id}/checkout` creates a payment and returns form fields signed on the server.
3. The browser posts the form to the provider.
4. The provider tells this API the result. Only that signed message changes the booking, never the page the browser returns to.

| Situation | Result |
| --- | --- |
| Wrong signature, merchant, amount or currency | 400, and nothing changes |
| The same notification twice | The second one changes nothing |
| Payment failed | The seats stay held, and the customer can try again |
| Paid after the hold ended, seats still free | Confirmed |
| Paid after the hold ended, a seat was sold again | Refunded |
| Paid after the booking was cancelled | Refunded |

A refund is recorded as `refund_pending` before the provider is asked, so a crash can't lose it. If the provider can't refund by itself, it stays there and staff see it in the dashboard.

## Simulated provider

The default. The portal shows a page with **Pay** and **Fail** buttons in place of a bank. It needs no account.

## PayHere sandbox

> The signatures and every case above are covered by tests, following PayHere's documentation. It has **not** been tried against the live sandbox yet ([#8](https://github.com/dileepadev/cinewave-demo-core-api/issues/8)).

1. Create a free account at <https://sandbox.payhere.lk>, and add your domain under Integrations to get a merchant secret.
2. PayHere has to reach this API from the internet. For local work, a free tunnel does it:

   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```

3. Set `PAYMENT_PROVIDER=payhere`, `PAYHERE_MERCHANT_ID`, `PAYHERE_MERCHANT_SECRET`, and `PUBLIC_API_URL` to the tunnel's address.
4. For automatic refunds, create an API key in PayHere and set `PAYHERE_APP_ID` and `PAYHERE_APP_SECRET`.

CineWave doesn't ask for a phone number or address. PayHere requires both, so placeholders are sent.
