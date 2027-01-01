# Design and threat model

## Parts

```
 advertiser, owner, superadmin
            | browser
            v
  +------------------------+      signed playlist       +-----------------+
  | Portal (Flask)         | -------------------------> | Player          |--> screen
  |  SQLite, pictures      |      pictures              |  own key        |
  |  signing key           | <------------------------- |  verified cache |
  |  audit key             |  signed requests, plays    +-----------------+
  +------------------------+
```

**Why this stack.** One Python process, one SQLite file and one small player can be started, attacked and reset in
seconds on a laptop, so an examiner can repeat every experiment. It is not built for many users.

## What is protected

1. What the screen shows (integrity: the main asset)
2. Play counts, which advertisers would pay on
3. Unpublished ads
4. The record of who approved what

## Attackers considered

| Attacker | Can | Cannot |
|---|---|---|
| On the network | Read, change, block and replay all traffic between player and portal | Read keys on either machine |
| Ordinary user | Use their own account, send any request or file | Use another person's account |
| Program with an API key | Send any request with its own key, as often as it likes | Use a key it has not stolen |
| Player thief | Use a player's key until it is revoked | Read the platform's signing key |
| Database intruder | Change rows in the database | Read the key files beside it |

Out of scope: someone with root on the portal, someone who physically replaces the screen, and flooding the network itself (the API limits what one
key can ask, not traffic from many machines).

## Controls

| Control | How it works | Code |
|---|---|---|
| Playlist signature | Ed25519 over the exact bytes sent | `services.manifest`, `player.agent.verify` |
| Version | The player stores the highest version and refuses lower ones, or a different playlist with the same one | `verify` |
| Expiry | 6 hours; signed again after 3 | `verify`, `Agent.playable` |
| Board binding | The playlist names one board | `verify` |
| File hash | SHA-256 inside the signed playlist, checked on download and before every play | `Agent.sync`, `Agent.picture` |
| Player identity | The player makes its own key; each request signs method, path, time and body hash (±120 s) | `device_api.authenticate` |
| Revocation | Checked on every request | `device_api.authenticate` |
| Play IDs | Unique in the database; the ad must be booked on that board that day | `services.record_plays` |
| Access to ads | Advertiser, board owner and superadmin only; others get the same 404 as for a missing ad | `services.find_ad` |
| Approval right | Board owner or superadmin; nobody can book their own board | `services.decide` |
| Re-encoding | The upload is decoded and written again as JPEG, so appended data and metadata are lost | `media.store` |
| Form token | Random per session, on every form | `security.check_csrf` |
| Sign-in limit | 5 failures per name and address in 5 minutes | `security.locked` |
| Audit chain | HMAC-SHA-256 over each entry and the hash before it | `security.audit` |
| API key hash | The key is 256 random bits, shown once; the database keeps its SHA-256 | `keys.create`, `keys.find` |
| API key end | Revocation, expiry and the account's state are checked on every request | `keys.find` |
| API scopes | Four scopes; each address needs one | `api.need` |
| API rate limit | 60 requests in each clock minute per key, 5 working keys per person | `keys.count` |
| Idempotency | The first answer is saved in the same transaction as the booking and given again for 24 hours | `api.book` |
| API fields | A list of allowed fields; anything else is refused and nothing is saved | `api.body` |

**The API.** `/api/v1` calls the same functions as the pages (`services.py`), so a booking rule or a permission can't be
different there. A browser's sign-in never counts in the API, so it needs no form token. The superadmin can't make keys: a
leaked key can never run the whole platform. Everything a key changes is in the audit log with the first letters of that key.
`adsrent/openapi.json` describes it, and the guide at `/developer/docs` is drawn from that file.

**Pairing.** The owner gets a one-time code that lasts 10 minutes. Its second half is a 128-bit fingerprint of the
platform's signing key, so the player knows which platform to trust before it has talked to it.

**The door for real screens.** `./start.sh pi` listens on one private network address, port 5051, and passes on only
`/device/...`. The pages, with their public demo passwords, stay on 127.0.0.1.

**The secret link.** `./start.sh lan` also serves the pages on the private network, but only to browsers that opened a link
with a 64-bit random key. This keeps the public demo passwords from being enough. Plain HTTP means someone who can read
the Wi-Fi traffic could copy the key, so it is for a trusted home network, not for real use.

**Screen status.** Every 10 seconds a player reports its machine, temperature, playlist version, the ad on show and the
last thing it refused. A new refusal becomes an entry in the audit log and an alarm in the control room, so an attack on
the road to a screen is seen, not only stopped. An attacker who blocks all traffic also blocks the report; the screen
then shows as offline after a minute.

**Map and photos.** The map is OpenStreetMap, so a visitor's browser asks `tile.openstreetmap.org` for map pictures; that
is the one outside address the page policy allows, and without internet only the map stays empty. Board photos show a
kind of place, not the real board; sources and licences are on the credits page. The preview bends the picture to the
board's corners in the browser, and nothing is uploaded until the request is sent.

## Known limits

- **An API key that was stolen works until someone notices.** It is a bearer key: whoever holds it is the user, within its
  scopes. Scopes, expiry and the last-used time limit the harm. Binding a key to one machine would need signed requests, as
  the players use.
- **API keys travel in plain HTTP on the home network** with `./start.sh lan`. Real use needs TLS.
- **The rate limit counts clock minutes**, so 120 requests can pass in a few seconds around the change of a minute.

- **A pairing code can be used by whoever sends it first.** Someone listening on the Wi-Fi during pairing could race the
  real screen. The real one then fails to pair, which the owner sees, and revoking shuts the other one out.

- **A stolen, unrevoked player can report false plays** of ads booked on its own board. A signature proves who sent a
  report, not that a person could see the screen.
- **A blocked player shows a removed ad for up to 6 hours.** A shorter expiry cuts this but makes the screen go blank
  sooner in a real outage. This trade-off is worth measuring.
- **Traffic is not encrypted in the lab.** Signatures protect integrity, not secrecy. Real use needs TLS.
- **Cutting entries off the end of the audit log is not detected** unless the newest hash was written down elsewhere.
- **The signing key sits on the portal server.** Whoever controls that server can sign anything. A separate signer or a
  hardware key would be the next step.
- **Demo passwords are weak by design**, and signing out does not cancel a copied session cookie.
- **The expiry check relies on the player's clock.** Someone who can turn it back can keep an old playlist alive.
