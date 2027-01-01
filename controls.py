"""The security controls under study.

The portal and the player always run with every control on. Only the security lab builds a throwaway
copy with one control left out, to measure what that control stops.
"""

CONTROLS = {
    "signature": "Ed25519 signature on every playlist",
    "version": "Playlist version may never go back",
    "expiry": "Playlist stops being valid after 6 hours",
    "screen_binding": "Playlist names the one board it is for",
    "file_hash": "SHA-256 of every ad file is in the signed playlist",
    "device_auth": "Each player signs its requests with its own key",
    "device_revocation": "A revoked player is refused at once",
    "play_replay": "Each play has an ID that counts once",
    "object_access": "Users only open ads that concern them",
    "approval_right": "Only the board owner or superadmin approves an ad",
    "reencode": "Uploads are decoded and written again as a clean JPEG",
    "csrf": "Every form carries a secret token",
    "login_limit": "5 wrong passwords lock sign-in for 5 minutes",
    "audit_chain": "Every log entry is chained to the one before with a keyed hash",
    "api_key_hash": "Only the SHA-256 of an API key is stored",
    "api_key_end": "A revoked or expired API key is refused at once",
    "api_scope": "An API key does only what its scopes allow",
    "api_rate_limit": "Each API key gets 60 requests a minute",
    "api_idempotency": "A booking request with the same Idempotency-Key books once",
    "api_fields": "The API refuses fields it did not ask for",
}

ALL = frozenset(CONTROLS)
