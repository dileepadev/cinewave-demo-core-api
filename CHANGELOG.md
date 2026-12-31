# Changelog

All notable changes to this project are documented in this file.

Changes are organized into the following categories:

- **Added:** New features or functionality introduced to the project.
- **Changed:** Modifications to existing functionality that do not add new features.
- **Fixed:** Bug fixes that resolve issues or correct unintended behavior.
- **Removed:** Features or components that have been removed from the project.

## [Unreleased]

- Changes for the next release are available in development branches.

## [0.1.0-beta.1] - 2026-12-31

The first tagged version: the original code, with only the fixes it needs to install and start.

### Added

- Read endpoints for movies, halls and showtimes, with the available and booked seats of each showtime.
- Bookings: create, list by user and delete, with checks for unknown seats and seats that are already booked.
- Interactive API docs at `/docs`.

### Fixed

- `MONGODB_DBNAME` now selects the database. The code read `MONGODB_DB`, which no document mentioned, so it silently used a database called `dev`.
- The license links point to this repository.

### Known issues

- There is no sign-in: anyone who can reach the API can read any user's bookings and delete any booking. Run it locally only.
- Two requests for the same seat at the same moment can both succeed.
- A malformed movie or showtime ID returns a 500, and a user without bookings gets a 404.
- Times are returned without a UTC offset.
- There is no seed data: the movies, halls and showtimes have to be added to MongoDB by hand.

<!-- e.g., -->
<!-- Unreleased -->
<!-- v2.0.0 -->
<!-- v1.1.0 -->
<!-- v1.0.0 -->
<!-- v0.0.1 -->

[Unreleased]: https://github.com/dileepadev/cinewave-demo-core-api/branches
[0.1.0-beta.1]: https://github.com/dileepadev/cinewave-demo-core-api/releases/tag/v0.1.0-beta.1
