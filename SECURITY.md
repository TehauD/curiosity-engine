# Security

Please report security problems privately, not in a public issue:
use **Report a vulnerability** on this repository's Security tab
(<https://github.com/TehauD/curiosity-engine/security/advisories/new>).
If that form is not available, open an issue that says only that you have a security report, and a private channel will be arranged.

## What is in scope

- The site at discover.the-daily.studio: a static site on Cloudflare Pages, with a strict Content Security Policy.
- The engine that runs on GitHub Actions and the code in this repository.

## How the project protects itself

- The only secrets are API keys held in GitHub Actions secrets; they are never written to the repository or the site.
- Workflows run with the least permissions they need, pin every action to a full commit, and pass inputs as data, never as script.
- Text from papers, feeds and APIs is escaped before it reaches a page, links must be http(s), and the browser's
  Content Security Policy refuses inline and third-party scripts.
- The engine reads only openly available pages, with time and size limits, and never fetches private or local network addresses.
- Only issues opened by the repository owner are read by the engine.
