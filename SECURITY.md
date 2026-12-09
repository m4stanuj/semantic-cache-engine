# Security Policy — `semantic-cache-engine`

## Supported Versions

Security fixes are applied directly to the default branch of `m4stanuj/semantic-cache-engine`.

| Version / Branch | Supported |
| --- | --- |
| Default branch (`main`) | Yes |
| Older snapshots | No |

## Scope & Operational Safety

- Avoid caching unredacted PII, auth tokens, or tenant-private prompts in shared semantic cache namespaces.
- Report cache-key collisions or cross-tenant leakage privately.

## Reporting a Vulnerability

Please **do not** open a public GitHub Issue for sensitive security vulnerabilities, exposed credentials, or exploit paths.

Instead, report privately to:

- **Email:** `m4stanuj@gmail.com`
- **Subject:** `[SECURITY] m4stanuj/semantic-cache-engine - <short summary>`

Include steps to reproduce, affected files/commit, and potential impact. You will receive an acknowledgement as soon as possible.
