# Architecture

```mermaid
flowchart LR
  browser([Browser]) --> portal[Portal<br>Next.js]
  terminal([Terminal]) --> cli[Agent CLI]
  cli --> agent
  cli -- sign-in --> core
  portal --> core[Core API<br>FastAPI]
  portal --> agent[Agent API<br>Pydantic AI]
  agent -- "the user's own token" --> core
  agent --> llm[(LLM provider)]
  core --> db[(MongoDB<br>cinewave)]
  agent --> adb[(MongoDB<br>cinewave_agent)]
  payhere[PayHere sandbox] -- notification --> core
```

The core API owns every rule. The portal and the agent are clients with no special rights: they act with the signed-in user's token, so a bug in either can't reach another user's data.

## Code

| Path | Contents |
| --- | --- |
| `routers/` | HTTP: paths, parameters and who may call them |
| `services/` | The rules, with the database passed in |
| `models.py` | What the API accepts and returns |
| `db.py` | The connection, every index, and the check that the database is ours |
| `security.py` | Passwords and tokens |
| `seed.py` | Demo data |

## A booking's life

```mermaid
stateDiagram-v2
  [*] --> held: seats chosen
  held --> confirmed: paid
  held --> cancelled: customer cancels
  held --> expired: 10 minutes pass
  expired --> confirmed: paid late, seats still free
  confirmed --> cancelled: up to 2 hours before the start
```

Each seat of an active booking has a row in `seat_reservations`, with a unique index on showtime and seat. A hold inserts all its rows in one transaction, so of two people after the same seat one gets it and the other gets a 409 naming the seat.

Rows of a hold carry an expiry, and MongoDB deletes them after it. That can take up to a minute, so every read ignores expired rows and every new hold removes the ones in its way first.

Two rules can't be expressed as an index: the limit on open holds, and showtimes that may not overlap in a hall. For those, the transaction also writes to the user or the hall. Two requests that could break the rule together then conflict, and MongoDB makes one retry after the other.

## Conventions

- Times are UTC with an offset. "A day" in a filter or a report is a day in Colombo.
- Money is in cents with its currency: `{"amount": 150000, "currency": "LKR"}` is 1,500 rupees.
- Errors are [problem details](https://www.rfc-editor.org/rfc/rfc9457) with a stable `code`.
- Somebody else's booking answers 404, exactly like one that doesn't exist.
