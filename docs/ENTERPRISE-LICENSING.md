# Mewlith Enterprise Licensing

Mewlith Enterprise licences are Ed25519-signed tokens that can be verified offline.
Only the **public** verification key ships in the app. The private signing key stays
with Yasin and is never committed or bundled.

## Where it appears

Nothing Enterprise is shown on the main screen, sidebar or header. The only entry
point is **Settings > More > Enterprise Licence**, which has a licence key box, an
**Activate** button, the local **Machine ID** with a **Copy** button, and a link to
<https://ymmiah.com> for commercial licences. After a licence is activated and
verified, the section shows the organisation, licence ID, expiry, seats,
machine-bound status and unlocked entitlements, plus **Deactivate**.

No existing free / AGPL feature is locked by this system.

## Token format

```
MEWLITH-ENT-1.<base64url payload JSON>.<base64url Ed25519 signature>
```

The signature covers the ASCII bytes of the base64url payload segment exactly as it
appears in the token.

Payload claims:

| Claim | Meaning |
| --- | --- |
| `v` | `1` |
| `lic_id` | Unique licence ID (checked against `REVOKED_LICENSE_IDS`) |
| `org` | Organisation name |
| `tier` | `enterprise` |
| `issued_at`, `not_before`, `expires_at` | ISO-8601 UTC timestamps |
| `seats` | Integer >= 1 |
| `entitlements` | List of feature IDs |
| `machine_fingerprint` | Optional. SHA-256 hex fingerprint from **Copy Machine ID** |

Every status or entitlement check re-reads the stored token and re-verifies the
signature and all claims. There is no bypass flag and no unsigned licence path.
The activated token is stored in Mewlith's data folder as
`enterprise-license.token` with `0600` permissions, and is never returned by the
API or written to logs (diagnostics use a masked form).

## Issuing licences (private, run on your own machine)

```bash
# 1. One-time: create your production keypair (keep the private key offline)
python tools/mewlith_license_issuer.py keygen --out-dir ~/mewlith-licence-keys

# 2. Put the public key (contents of mewlith-enterprise-public.txt) into
#    EMBEDDED_PUBLIC_KEY in mewlith/enterprise_license.py, then ship a release.

# 3. Mint a licence
python tools/mewlith_license_issuer.py issue \
  --private-key ~/mewlith-licence-keys/mewlith-enterprise-private.pem \
  --org "Example Ltd" --days 365 --seats 10 \
  --entitlements enterprise.audit_export,enterprise.sso \
  [--machine-id <fingerprint from Copy Machine ID>]

# 4. Check a licence
python tools/mewlith_license_issuer.py verify \
  --public-key ~/mewlith-licence-keys/mewlith-enterprise-public.txt --token MEWLITH-ENT-1...
```

`keygen --password-env VAR` encrypts the private key with the password stored in
environment variable `VAR`; pass the same `--password-env` to `issue`.

The production public key embedded in this release is
`kqKsUFqlP7I0XrM59aN700Rk5jK4nsa4o3zRW-QnTAg`.

Deployments and tests may trust a different public key by setting
`MEWLITH_ENTERPRISE_PUBLIC_KEY` (a real environment variable or Mewlith's own
`~/.mewlith/.env`, never a repository `.env`). This only changes which key is
trusted; signatures are always verified.

## Gating features later

`ENTITLEMENT_CATALOG` in `mewlith/enterprise_license.py` lists ready capability IDs:

- `enterprise.policy_lock`
- `enterprise.audit_export`
- `enterprise.sso`
- `enterprise.team_connectors`
- `enterprise.priority_routing`

To make a feature Enterprise-only, call `require_entitlement("<id>")` on the
server (it raises `EntitlementRequired`, which carries an HTTP 403 detail), or in
the UI show the panel only when `window.mewlithEnterpriseHas("<id>")` is true.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/enterprise/status` | Verified status, never the raw token |
| GET | `/api/enterprise/machine-id` | Local machine fingerprint |
| POST | `/api/enterprise/activate` | Body `{"token": "MEWLITH-ENT-1..."}`; 400 with `reason` if invalid |
| POST | `/api/enterprise/deactivate` | Remove the stored licence |

All routes use the normal Mewlith session authorisation; activate and deactivate
are local-only.
