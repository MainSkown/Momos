# Momos

Momos is a self-hosted, AI-assisted penetration testing platform. It coordinates LLM-driven agents (orchestrator, scouting, pentesting and reporting roles) that enumerate services on a target, test candidate attack vectors using real tools inside disposable Kali Linux containers, and turn confirmed findings into structured vulnerability reports with CVSS v4 scoring.

## Legal notice

Momos is intended for authorized security testing only. Only run it against systems, networks, or applications that you own or for which you have explicit, documented permission to test. Using this tool against any target without proper authorization may violate local, national, or international law.

The authors and contributors of this project accept no liability for misuse of this software. You are solely responsible for ensuring you have the legal right to test any target before use.

## Features

- **Project scope and authorization.** Every project has a mandatory, operator-declared scope (a host range and port range). A run cannot start until that scope has been explicitly acknowledged, and widening the scope later requires a fresh acknowledgment. Every target and every mid-run port-access request is checked against the scope.
- **Remote Ollama support.** The Settings dialog's **AI** tab has a **Connection** card that defaults to a local Ollama instance. Switch it to **Remote** to point Momos at another Ollama server (with an optional API key), test the connection, and save. The model pickers then reflect the models installed on that server.
- **Per-attack-vector tool access.** Each project has a tool ceiling (its enabled tool groups). The orchestrator can narrow the tools a specific attack vector's pentesting agent receives, but it can never exceed the project's ceiling on its own. Expanding a vector beyond the ceiling requires explicit human approval for each request.
- **Foothold session pentesting (opt-in).** When the pipeline recovers a verified credential and opens a session on an internal host, dedicated foothold agents can enumerate and test that host too. This is off by default. Enable **Allow Foothold Pentesting** in the project's Behavior settings (`allow_foothold_pentesting`) only if you accept that the test may pivot into systems beyond your original scope.

See [docs/architecture.md](docs/architecture.md) for how these pieces fit together and [docs/user_guide.md](docs/user_guide.md) for step-by-step instructions.

## Usage

Momos runs as a set of Docker containers: a dashboard, a backend API, a PostgreSQL database (with pgvector), and an Ollama instance for local LLM inference.

Requirements:

- Docker and Docker Compose
- (Optional, recommended) an NVIDIA GPU with the NVIDIA Container Toolkit installed, for faster local model inference via Ollama

Start the stack from the project root:

```bash
docker compose up
```

Once the containers are up, open the dashboard at `http://localhost:8080`. The dashboard talks to the backend API and websocket endpoints through its own nginx proxy, so no other ports need to be exposed for normal use.

If you have an NVIDIA GPU available, uncomment the GPU reservation block for the `ollama` service in `docker-compose.yml` before starting the stack to enable hardware acceleration.

Database credentials and the default Ollama connection are configured via a root `.env` file (gitignored). Copy `.env.example` to `.env` and adjust it before running `docker compose up`. You can switch the backend to a remote Ollama instance later from the Settings dialog's **AI** → **Connection** card, without editing `.env`.

To use local model weights, put `.gguf` files in `./data/models` on the host. The folder is mounted read-only into the backend at `/data/models`, and you can import the files from the dashboard's AI settings.

### Development

For local development, use the dev compose override instead. It adds hot-reloading for both the dashboard and the backend, and exposes the backend API and database ports directly:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --watch
```

- Dashboard (Vite dev server): `http://localhost:5173`
- Backend API: `http://localhost:8000`
- PostgreSQL: `localhost:5432`

The `backend` directory uses [uv](https://github.com/astral-sh/uv) for dependency management and the `dashboard` directory uses Yarn.

Contribution guidelines are in [CONTRIBUTING.md](CONTRIBUTING.md). To report a security issue in Momos itself, see [SECURITY.md](SECURITY.md).

## Documentation

- [User guide](docs/user_guide.md): walkthrough of the dashboard, from creating a project and acknowledging its scope to running agents, reviewing findings and enabling foothold pentesting.
- [Architecture](docs/architecture.md): how the agent roles, Kali sandboxing, attack-vector lifecycle, tool-access model, scope gate and foothold sessions work in the backend.
- [CONTRIBUTING.md](CONTRIBUTING.md): how to contribute code and documentation.
- [SECURITY.md](SECURITY.md): security policy and how to report vulnerabilities.

## Roadmap

Planned features that are **not yet implemented**:

- **Web pentesting agent.** A browser-based role that drives a headless browser in a sidecar container to test web applications (auth and session flaws, XSS, form-based injection, multi-step business logic). The design is documented in [docs/features/web-pentesting-agent.md](docs/features/web-pentesting-agent.md).
- **PDF report generation.** Rendering polished PDF write-ups from confirmed findings. Today, findings are stored as vulnerability records in the database and shown in the dashboard only.
