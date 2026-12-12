# Security Policy

## Reporting a vulnerability in Momos

If you have found a security vulnerability in Momos itself (the software, its backend, dashboard, containers or configuration), please report it privately through GitHub's **"Report a vulnerability"** feature (Security Advisories) on this repository. This is the only supported reporting channel. Do not open a public issue or pull request for security problems.

The maintainer will acknowledge your report and keep you updated as it is investigated and fixed.

## What this policy covers

There are two different things that can look like a "security issue" when using Momos. Only the second one belongs here.

**Findings about your target are not reports to this repository.** While using Momos, the tool may discover a vulnerability on a system you are testing. That is normal product output: it is recorded as a `Vulnerability` finding in your Momos instance and included in the generated report. Do not file it here.

**Bugs in Momos itself are reports to this repository.** A security bug in the Momos application or codebase is something this policy is for. Examples include:

- authentication or authorization flaws in the backend API or dashboard,
- injection, cross-site scripting or request forgery in Momos's own endpoints or UI,
- sandbox escapes that let Momos's agents or tool containers affect the host beyond the intended isolation,
- exposed secrets, unsafe default configuration or insecure container setup shipped in this project.

## Authorized use only

Momos is intended for authorized security testing only. Only run it against systems, networks, or applications that you own or for which you have explicit, documented permission to test. Using this tool against any target without proper authorization may violate local, national, or international law. You are solely responsible for ensuring you have the legal right to test any target before use.
