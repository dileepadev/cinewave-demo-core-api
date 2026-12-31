# Changelog

All notable changes to this project are documented in this file.

Changes are organized into the following categories:

- **Added:** New features or functionality introduced to the project.
- **Changed:** Modifications to existing functionality that do not add new features.
- **Fixed:** Bug fixes that resolve issues or correct unintended behavior.
- **Removed:** Features or components that have been removed from the project.

## [Unreleased]

- Changes for the next release are available in development branches.

## [v0.1.0] - 2026-12-31

A rewrite. The API, its data and its settings all changed, so it needs a new database.

### Added - v0.1.0

- Accounts: register, sign in, refresh, sign out, change and delete, with Argon2id passwords and Ed25519 access tokens that other services verify from `/.well-known/jwks.json` (#3).
- Roles for customers, admins and a read-only demo admin, and an audit log (#3).
- Seat holds of 10 minutes, a seat map, cancellation until 2 hours before the start, and limits on seats and open holds (#4).
- Payments through the PayHere sandbox or a simulated provider, with verified notifications and refunds (#5).
- Staff endpoints for movies, posters, halls, showtimes, bookings and sales (#6).
- `cinewave-core` with `seed`, `reset-demo`, `generate-key` and `openapi` (#6).
- `/health`, `/ready`, JSON logs with request IDs, and pagination (#2).
- 63 tests against a real MongoDB, CI, CodeQL, Dependabot, a Dockerfile, and a Compose file for all of CineWave (#2).

### Changed - v0.1.0

- Python 3.14, uv, and the newest FastAPI, Pydantic and PyMongo (#2).
- Resources have `id` in place of `_id`, times have an offset, money is in cents with a currency, and errors are problem details with a `code` (#2).
- Showtimes set the price. Clients no longer send one, or a user ID (#4).

### Fixed - v0.1.0

- Two requests at the same moment could book the same seat (#4).
- Anyone could read any user's bookings and delete any booking (#3).
- A malformed ID returned a 500, and a user without bookings got a 404 (#2, #4).
- Movie posters pointed to a storage account that refuses access (#6).

### Removed - v0.1.0

- `GET /v1/bookings/user/{user_id}`, `DELETE /v1/bookings/{id}`, and the separate available and booked seat endpoints. Use `GET /v1/bookings`, `POST /v1/bookings/{id}/cancel` and `GET /v1/showtimes/{id}/seats`.

## [v0.1.0-beta.1] - 2026-12-31

The first tagged version: the original code, with only the fixes it needs to install and start.

Known issues:

- There is no sign-in: anyone who can reach the API can read any user's bookings and delete any booking. Run it locally only.
- Two requests for the same seat at the same moment can both succeed.
- A malformed movie or showtime ID returns a 500, and a user without bookings gets a 404.
- Times are returned without a UTC offset.
- There is no seed data: the movies, halls and showtimes have to be added to MongoDB by hand.

### Added - v0.1.0-beta.1

- Read endpoints for movies, halls and showtimes, with the available and booked seats of each showtime.
- Bookings: create, list by user and delete, with checks for unknown seats and seats that are already booked.
- Interactive API docs at `/docs`.

### Fixed - v0.1.0-beta.1

- `MONGODB_DBNAME` now selects the database. The code read `MONGODB_DB`, which no document mentioned, so it silently used a database called `dev`.
- The license links point to this repository.

<!-- e.g., -->
<!-- Unreleased -->
<!-- v2.0.0 -->
<!-- v0.1.0 -->
<!-- v0.1.0-beta.1 -->
<!-- v0.0.1 -->

[Unreleased]: https://github.com/dileepadev/cinewave-demo-core-api/branches
[v0.1.0-beta.1]: https://github.com/dileepadev/cinewave-demo-core-api/releases/tag/v0.1.0-beta.1
[v0.1.0]: https://github.com/dileepadev/cinewave-demo-core-api/releases/tag/v0.1.0
