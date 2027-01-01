# Thesis working draft

**Working title:** AdsRentCyber: keeping unapproved content off public advertising screens

Text here describes what the prototype really does. Parts marked **To write** need your own reading and words. No
sources are cited yet, and none should be added that you have not read.

## 1. Problem

Digital billboards are networked computers in public places. If someone can change what a player fetches, or act as a
player or an approver, they decide what the public sees. Marketplaces make this harder: many strangers upload files,
many owners approve them, and the screens stand where nobody is watching.

**To write:** two or three documented billboard or signage incidents, and why this matters in Nepal.

## 2. Questions

1. Which attacks let unapproved content reach a screen, or falsify the record of what was shown?
2. Does each chosen control stop its attack, and is it really that control that stops it?
3. What do the controls cost in time?
4. When other programs get an API, which of the OWASP API risks appear, and which control stops each?

## 3. Related work (to write)

Topics to search: digital signage security; signed software updates and rollback, freeze and mix-and-match attacks (The
Update Framework is the closest design); STRIDE; OWASP Top 10 and API Security Top 10; tamper-evident logging; device
identity and mutual TLS; proof of play and advertising fraud.

## 4. Method

Design and build a prototype, model its threats with STRIDE, then run an **ablation experiment**. For each control *c*:

1. Build a fresh copy of the system with every control **except** *c*, and run the attack made for *c*.
2. Build another fresh copy with **every** control, and run the same attack.
3. Judge by effect (what the player would show, what the database holds), not by error messages.

The control counts as effective only if the attack works in step 1 and fails in step 2. Step 1 matters: without it, an
attack that never worked would look like a successful defence.

The player under attack is the same code that drives the screen. The network attacker is simulated by changing the
messages between player and portal.

## 5. Design

See [DESIGN.md](DESIGN.md): architecture, attackers, 20 controls and known limits.

## 6. Results

### 6.1 Attacks (`results/attacks.csv`)

21 attacks against 20 controls. All 21 worked without their control and were stopped with every control on. (Access to
ads is attacked twice: through a page and through the API.)

| Attack | STRIDE class | Control removed | Without it | With every control |
|---|---|---|---|---|
| Forge a playlist | Tampering | Ed25519 signature on every playlist | player accepted it | player refused: signature is not the platform's |
| Replay an old playlist | Tampering | Playlist version may never go back | after take-down, player accepted it | after take-down, player refused: playlist is older than the last one |
| Block updates to keep a removed ad on | Denial of service | Playlist stops being valid after 6 hours | taken-down ad still on screen 6 hours after updates were blocked | taken-down ad gone 6 hours after updates were blocked |
| Send one board's playlist to another | Spoofing | Playlist names the one board it is for | player accepted it | player refused: playlist is for another board |
| Swap the picture on its way | Tampering | SHA-256 of every ad file is in the signed playlist | player stored the attacker's file | player refused: an ad file is not the approved one |
| Invent plays without a player key | Spoofing | Each player signs its requests with its own key | server answered 200, 50 fake plays counted | server answered 401, 0 fake plays counted |
| Use a stolen player after it was revoked | Spoofing | A revoked player is refused at once | revoked player still got the playlist | server answered 401: Unknown or revoked player. |
| Send a real play report again | Tampering | Each play has an ID that counts once | 1 real play sent 21 times, counted 21 | 1 real play sent 21 times, counted 1 |
| Open another user's unpublished ad | Information disclosure | Users only open ads that concern them | server answered 200, ad details shown | server answered 404, ad details hidden |
| Approve your own ad | Elevation of privilege | Only the board owner or superadmin approves an ad | ad is approved | ad is pending |
| Hide a script inside a picture | Tampering | Uploads are decoded and written again as a clean JPEG | script still inside the stored picture | script gone from the stored picture |
| Cancel an ad from another website | Spoofing | Every form carries a secret token | victim's ad is cancelled | victim's ad is approved |
| Guess a password | Spoofing | 5 wrong passwords lock sign-in for 5 minutes | signed in on guess 9 | 9 guesses, including the right one, and still out |
| Rewrite who approved an ad | Repudiation | Every log entry is chained to the one before with a keyed hash | nobody noticed | check points at entry 4 |
| Read another user's booking through the API | Information disclosure | Users only open ads that concern them | server answered 200, booking shown | server answered 404, booking hidden |
| Use API keys copied from the database | Spoofing | Only the SHA-256 of an API key is stored | server answered 200 to the value copied from the database | server answered 401 to the value copied from the database |
| Use a stolen API key after it was revoked | Spoofing | A revoked or expired API key is refused at once | server answered 200 to the revoked key | server answered 401 to the revoked key |
| Set your own price and approval | Elevation of privilege | The API refuses fields it did not ask for | booked as approved for NPR 1 | server answered 422, nothing booked |
| Flood the API with one key | Denial of service | Each API key gets 60 requests a minute | 130 of 130 requests in a row were served | 60 of 130 requests in a row were served |
| Cancel an ad with a read-only key | Elevation of privilege | An API key does only what its scopes allow | with a key that may only read boards, the victim's ad is cancelled | with a key that may only read boards, the victim's ad is approved |
| Send a booking request again and again | Tampering | A booking request with the same Idempotency-Key books once | 1 booking request sent 4 times, booked 4 | 1 booking request sent 4 times, booked 1 |

### 6.2 The API against the OWASP API Security Top 10 (2023)

| OWASP risk | Attack | Control | Without it | With every control |
|---|---|---|---|---|
| API1 Broken object level authorization | Read another user's booking through the API | Users only open ads that concern them | server answered 200, booking shown | server answered 404, booking hidden |
| API2 Broken authentication | Use API keys copied from the database | Only the SHA-256 of an API key is stored | server answered 200 to the value copied from the database | server answered 401 to the value copied from the database |
| API2 Broken authentication | Use a stolen API key after it was revoked | A revoked or expired API key is refused at once | server answered 200 to the revoked key | server answered 401 to the revoked key |
| API3 Broken object property level authorization | Set your own price and approval | The API refuses fields it did not ask for | booked as approved for NPR 1 | server answered 422, nothing booked |
| API4 Unrestricted resource consumption | Flood the API with one key | Each API key gets 60 requests a minute | 130 of 130 requests in a row were served | 60 of 130 requests in a row were served |
| API5 Broken function level authorization | Cancel an ad with a read-only key | An API key does only what its scopes allow | with a key that may only read boards, the victim's ad is cancelled | with a key that may only read boards, the victim's ad is approved |
| API6 Unrestricted access to sensitive business flows | Send a booking request again and again | A booking request with the same Idempotency-Key books once | 1 booking request sent 4 times, booked 4 | 1 booking request sent 4 times, booked 1 |

Not every risk has an attack here:

- **API6** is the closest match for repeated bookings, not an exact one. OWASP describes automated abuse of a business
  flow; the experiment shows only one captured request being sent again. A person who sends *new* requests is limited by
  other rules (5 unanswered ads per person, 60 requests a minute), which were not attacked in the lab.
- **API7** (server side request forgery) does not apply: the API never opens an address that a user gives it.
- **API8** (misconfiguration), **API9** (inventory) and **API10** (unsafe use of other APIs) were not attacked. A test
  checks that the OpenAPI file lists exactly the addresses that exist, which is the part of API9 a program can check.

### 6.3 Cost (`results/timings.csv`)

1,000 runs each on one laptop (Intel Core i5-1135G7, Python 3.12).

| Operation | Median (ms) | 95th percentile (ms) |
|---|---|---|
| Sign a playlist | 0.03 | 0.03 |
| Player checks a playlist | 0.11 | 0.12 |
| Player hashes a 200 KB picture | 0.12 | 0.13 |
| Portal checks a player's request signature | 0.10 | 0.10 |
| Look up an API key | 0.01 | 0.01 |
| Count a request against its limit (with disk) | 9.76 | 11.12 |
| Write one audit entry (with disk) | 1.90 | 11.11 |

Checking a playlist costs the player about a tenth of a millisecond, once every 10 seconds. Looking up an API key is
faster still. What costs time is saving to disk: counting a request and writing an audit entry both wait for it. These two
change a lot between runs on the same laptop (an audit entry took 9.75 ms in an earlier run), so read them as "a few
milliseconds", not as exact values. The count also means that all API keys together share one writer.

## 7. What the results do not show

- The attacks were written by the same person as the defences. They show that each control does its job, not that the
  system has no other holes. An independent test (a classmate, or a scanner such as OWASP ZAP) would strengthen this.
- Each attack has one version and gives the same result every time, so a success rate would say nothing more.
- For 19 of the 20 controls, leaving one out means skipping a step. "The API refuses fields it did not ask for" is
  different: the weakness behind it (copying a request straight into a database row) had to be written for the lab,
  because this code never did that. It is a common mistake in frameworks that do it automatically.
- The API was attacked from inside the same program, not over a network, and by one key at a time.
- Everything ran on one computer. Real networks, a Raspberry Pi and many screens were not measured.
- The limits listed in DESIGN.md remain.

## 8. Next experiments

1. Expiry trade-off: for 1, 3, 6 and 12 hours, compare how long a removed ad can stay up with how long a screen
   survives an outage.
2. Repeat the timings on a Raspberry Pi with `.venv-player/bin/python -m player.timing`, and compare with the laptop.
3. Independent penetration test of the portal, with findings and fixes.
4. Move the signing key to a separate process and attack the portal again.

## 9. Before you submit (to write)

Abstract, conclusion, references, and the declaration your college asks for, including earlier code of your own that
this builds on and the use of AI tools.
