# 2GIS (optional, off by default)

This adapter is disabled until the owner has a contract that expressly permits
retention and use of the results in a lead database. A standard Places API key
alone is not authorization. Do not enable or buy a subscription automatically.

Once authorized, the operator may explicitly configure the following **in
Render**, not in Git or chat:
- LF_2GIS_ENABLED=1
- LF_2GIS_LICENSED=yes (only after confirming those rights)
- LF_2GIS_API_KEY (secret, with contact_groups permission)
- LF_2GIS_REGION_ID (licensed 2GIS region identifier, matching the selected city)
- LF_2GIS_CITY=tashkent (a city code already included in the Leadfinder search)

The adapter reserves at most one API request per Tashkent day and at most one
per niche/city/region per calendar month, even after a restart. It reads one
page of up to 20 organizations, never retries automatically or paginates, and
attempts at most 3 previously unseen public Telegram usernames. Raw 2GIS
responses, links, credentials and phone numbers are not logged or saved as a
separate database. The returned Telegram entity is admitted only through the
existing finder and enrichment/quality checks (not an automatic greeting).
Both the existing Telegram waits and the shared resource caps take precedence,
and the existing greeting cap and Telegram reservation safeguards are unchanged.
If a request/resolve fails or is ambiguous, the reservation stays consumed;
the adapter never retries by switching accounts. Daily audit reports include
only attempted calls and nonidentifying outcomes, when actually captured.

Official documentation: https://docs.2gis.com/api/search/places/overview
and https://docs.2gis.com/api/search/places/reference/3.0/items.
