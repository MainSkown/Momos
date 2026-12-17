# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Attack vector name, port and description

- Attack vectors and foothold attack vectors have a short `name`, an optional `port` and a `description` for the evidence and the next test, replacing the single free-text description.
- Agents record the command run, its key output and the next test in the description, so the agent testing a vector does not repeat the enumeration.
- Proposals are validated strictly: one invalid item rejects the whole call. Duplicates are detected by name and port.
- The dashboard shows only the name on vector cards; hovering a card shows its port and full description.
- Existing vectors are migrated automatically at backend start; `name` is taken from the first 80 characters of the old description.

## [1.0.0] - 2026-12-12

### Project scope & authorization

- Projects have an explicit scope: a host range (single IP, CIDR or host list) and a port range.
- A run cannot start until the current scope is acknowledged. Widening the scope requires re-acknowledgment.
- Host discovery (`nmap -sn`) proposes in-scope hosts as targets. Out-of-scope hosts are rejected and never added.

### New pentest tools & tool-access control

- New tools: `nikto_scan`, `whatweb_scan`, `smb_enum`, `sqlmap_run`, `mysql_connect`/`mysql_query`, `snmp_enum`.
- The orchestrator can give each dispatched sub-agent a per-attack-vector tool list.
- A tool outside the project's `enabled_tools` can be requested per attack vector, subject to human approval.

### Remote Ollama connection

- The backend can use a remote `https://` Ollama endpoint with an optional bearer API key.
- Local and Remote are switchable at runtime from a Settings tab, without editing `.env`.

### Foothold session pentesting

- A verified credential and connection are stored as a persistent Foothold.
- Foothold scouting and foothold pentesting roles enumerate and escalate on the compromised host. Off by default.

### User Options settings

- Desktop notifications for agent and vulnerability events.
- Accent color presets.
- A live global agent concurrency cap, stored in the backend.

### Release hardening

- Backend and dashboard test suites run in CI.
- Docker Compose credentials are read from a gitignored `.env` file.
- `docs/` is tracked in git; `docs/history` stays ignored.
- Licensed under GPL-3.0; added `SECURITY.md` (GitHub Security Advisories),
  `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1) and `CONTRIBUTING.md`.
- Added `docs/architecture.md` and `docs/user_guide.md`.
- `docker-compose.yml` services restart automatically and `momos-backend`
  waits for `db`/`ollama` to report healthy before starting.
