# Admin API

The `/admin` routes an operator uses to moderate the catalog and manage the ad scope lists. See [Moderation](moderation.md) for when to use each action.

## Authentication

Every `/admin` route needs `Authorization: Bearer <token>`. The token is the Worker secret `ADMIN_TOKEN`, at least 32 characters. A missing or wrong token is 401 `unauthorized`. There is no web UI.

[Back to the README](../README.md)
