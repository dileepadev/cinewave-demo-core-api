# Threat model

| Threat | What stops it |
| --- | --- |
| Reading or changing someone else's booking | Every query includes the signed-in user's ID. A miss is a 404, so IDs can't be probed |
| Buying one seat twice | A unique index, inside a transaction |
| Changing the price | The client never sends one |
| Faking a payment | Signed notifications, checked against the stored amount, currency and merchant |
| Guessing passwords | Argon2id, limits per address and per email, and one answer for every failed sign-in |
| Known passwords | New ones are checked against Have I Been Pwned. Only 5 characters of a hash are sent. If the service is down, the check is skipped |
| A stolen refresh token | Each works once. Using one again after 10 seconds ends the whole session |
| A stolen database | Refresh tokens are stored hashed, passwords with Argon2id |
| Forged access tokens | Ed25519 signatures with a fixed algorithm, issuer and audience |
| Scripts in uploads | Posters are recognised by their first bytes. SVG is refused |
| Avoiding limits with a fake address | The visitor's address is believed only from a caller that knows `PROXY_SECRET` |
| Wiping the wrong database | The API and its commands refuse a database without their own marker |
| Personal data in logs | Logs hold the route's pattern, status and time. No bodies, emails, addresses or IDs of people |

## Known limits

- An access token stays valid for up to 15 minutes after signing out. Deleting the account ends it at once.
- Registration says when an email is already in use. Hiding that needs email verification, which this demo doesn't have.
- Everyone who uses the demo customer sees the same bookings.
- Behind a hosting provider's proxy, set uvicorn's `--forwarded-allow-ips`, or direct calls share one limit.
