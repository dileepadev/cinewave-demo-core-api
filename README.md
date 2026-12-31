# CineWave Core API

> The backend of CineWave, a demo cinema in Sri Lanka: accounts, movies, seat holds, payments and staff tools. Two people can never get the same seat, and a payment that arrives late is either honoured or refunded.

[![CI](https://github.com/dileepadev/cinewave-demo-core-api/actions/workflows/ci.yml/badge.svg)](https://github.com/dileepadev/cinewave-demo-core-api/actions/workflows/ci.yml)
[![CodeQL](https://github.com/dileepadev/cinewave-demo-core-api/actions/workflows/codeql.yml/badge.svg)](https://github.com/dileepadev/cinewave-demo-core-api/actions/workflows/codeql.yml)

**Demo project.** The cinema and its movies are made up, and payments run in test mode only.

**Stack:** Python 3.14 · FastAPI · Pydantic · MongoDB 8 · uv

## The four repositories

| Repository | What it does |
| --- | --- |
| **cinewave-demo-core-api** (this one) | Accounts, catalog, bookings, payments, admin |
| [cinewave-demo-agent-api](https://github.com/dileepadev/cinewave-demo-agent-api) | CineAgent, the assistant that finds movies and holds seats |
| [cinewave-demo-portal](https://github.com/dileepadev/cinewave-demo-portal) | The web app for customers and staff |
| [cinewave-demo-agent-cli](https://github.com/dileepadev/cinewave-demo-agent-cli) | CineAgent in the terminal |

## Features

- **Seat holds.** Seats are held for 10 minutes while the customer pays. A unique index and transactions decide who gets a seat, not a check that can race.
- **Payments.** The [PayHere](https://www.payhere.lk) sandbox, or a simulated provider that needs no account. Notifications are verified, and receiving one twice changes nothing.
- **Accounts.** Argon2id passwords, 15-minute Ed25519 access tokens, and refresh tokens that work once. Other services verify tokens from `/.well-known/jwks.json` alone.
- **Staff tools.** Movies with posters, halls, showtimes with overlap checks, a booking search and a sales summary. The public demo admin can look but not change anything.
- **Privacy.** Accounts that visitors create are deleted after 7 days. Deleting an account removes the person and keeps the sale without a name.

## Quickstart

### Everything, with Docker

Clone the four repositories side by side, then:

```bash
cd cinewave-demo-core-api
docker compose up --build
```

Open <http://localhost:3000> and choose **Use demo account**.

| Demo account | Email | Password |
| --- | --- | --- |
| Customer | `demo@cinewave.example` | `cinewave-demo` |
| Staff, read-only | `staff@cinewave.example` | `cinewave-staff` |

### Only this API

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
docker compose up --detach --wait mongo
cp .env.example .env
uv sync
uv run cinewave-core seed
uv run uvicorn cinewave_core.main:create_app --factory --reload
```

The interactive documentation is at <http://localhost:8000/docs>.

## Configuration

Every setting is in [.env.example](.env.example) with its default. In production you need at least:

| Variable | Why |
| --- | --- |
| `ENVIRONMENT=production` | Makes missing secrets an error at start-up |
| `MONGODB_URI`, `MONGODB_DBNAME` | A replica set (Atlas is one), and a **new** database. The API refuses to start on a database it didn't create |
| `JWT_PRIVATE_KEY` | From `uv run cinewave-core generate-key` |
| `PAYMENT_SECRET` | Any long random string |
| `PROXY_SECRET` | The same value as in the portal, so rate limits count visitors and not the portal |

## Commands

| Command | What it does |
| --- | --- |
| `cinewave-core seed` | Adds the demo accounts, movies, halls and two weeks of showtimes. Safe to repeat |
| `cinewave-core reset-demo --yes` | **Deletes everything** in the configured database, then seeds it |
| `cinewave-core generate-key` | Prints a new signing key |
| `cinewave-core openapi` | Prints the OpenAPI document |

## Development

```bash
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest
```

The tests run against a real MongoDB, because the rules they check live in its transactions. They use a database of their own and drop it afterwards. Set `TEST_MONGODB_URI` to use another server.

## Documentation

- [Architecture](docs/architecture.md): the parts, the booking lifecycle and the data
- [Payments](docs/payments.md): the flow, and how to test PayHere
- [Threat model](docs/threat-model.md): what is protected, how, and what isn't

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
