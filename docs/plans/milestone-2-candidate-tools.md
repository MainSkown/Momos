# Candidate new tools for Milestone 2 (research, not yet accepted)

> Research survey for human review, not an approved addition to the Milestone 2 implementation plan.

**Decision (recorded in the implementation plan's Part C):** accepted
everything below **except** `nuclei` (a generic vulnerability scanner) and
`chisel`/`proxychains4` (pivoting/tunneling beyond the one authorized
host). `commix` was kept despite its "high" rating here — see the
implementation plan's Scope note for why its risk profile was judged to
match `sqlmap_run` rather than the credential-harvesting/pivoting tools.
See [docs/plans/milestone-2-new-pentest-tools-and-tool-access-control.md](milestone-2-new-pentest-tools-and-tool-access-control.md#part-c--additional-tools-from-the-haiku-research-survey-new-scope-this-session-see-scope-note-above-and-docsplansmilestone-2-candidate-toolsmd)
for the accepted subtasks.

## Baseline already covered (do not re-suggest)

Planned in Milestone 2 already: `nikto_scan`, `whatweb_scan`, `smb_enum`, `sqlmap_run`, `mysql_connect`/`mysql_query`, `snmp_enum`, `run_python_script`. Wrapped today: `nmap`, `hydra`, `gobuster`, `searchsploit`, `metasploit`, `ftp`, `ssh`, `telnet`.

Observation: `BASELINE_KALI_PACKAGES` installs `dirb`, `traceroute`, `netcat-openbsd`, `whois`, and `bind9-dnsutils` (dig), but none has a wrapper tool. `dirb` duplicates `gobuster`, so it is not worth wrapping. `netcat`, `dig` and `whois` could be folded into small bounded tools (banner grab, DNS lookup) without any new package.

## Low-risk candidates (recon/enumeration)

Ranked by practical usefulness.

1. **`nuclei`** (apt: `nuclei`; package name medium confidence, verify on the Kali image)
   - What it does: template-driven vulnerability and misconfiguration scanner. The most common modern web/network "first pass" after nmap.
   - Wrapper shape: one-shot structured tool. Args: `target` (must match the authorized host), optional `tags` and `severity` filters, `timeout`. Restrict to `info,low,medium` and misconfig/exposure tags by default, and cap rate.
   - Risk: **low**, provided the wrapper forces a tag/severity allowlist. Exploit-tagged templates are the reason it is not "pure recon".

2. **`testssl.sh`** (apt: `testssl.sh`; also `sslscan` as a lighter alternative)
   - What it does: TLS/SSL protocol, cipher and certificate audit (weak ciphers, expired certs, Heartbleed-style checks).
   - Wrapper shape: one-shot. Args: `host`, `port`, optional `starttls` protocol. Fixed flags, JSON output saved as an artifact.
   - Risk: **low**. Only performs handshakes and reads the server's configuration.

3. **`wpscan`** (apt: `wpscan`)
   - What it does: WordPress enumeration (version, plugins, themes, users) and known-vuln lookup.
   - Wrapper shape: one-shot. Args: `url`. Only enumeration flags are exposed (`--enumerate vp,vt,u`). Do not expose `--passwords` or brute-force modes here. Those belong to `hydra`, which is already gated.
   - Risk: **low** in enumeration mode. Vulnerability lookup needs an optional API token, which should be a settings field and not a hardcoded value.

4. **`dnsrecon`** (apt: `dnsrecon`)
   - What it does: DNS enumeration, including zone transfer (AXFR) against the target's own nameserver, plus record brute-force.
   - Wrapper shape: one-shot. Args: `domain`, `nameserver` (optional, defaults to the target), `mode` (`axfr` or `std`). Brute-force mode should be off by default, since it generates third-party DNS traffic that is outside the authorized target.
   - Risk: **low** if the wrapper keeps queries to the target's own nameserver. Subdomain brute-force against public resolvers goes outside the one authorized host.

5. **`tshark`** (apt: `tshark`) for bounded packet capture
   - What it does: captures traffic for a fixed duration with a BPF filter, for example `host <target>`, and returns a summary or pcap artifact.
   - Wrapper shape: one-shot. Args: `duration` (capped), `bpf_filter` (must include the target IP, enforced by the wrapper), `max_packets`.
   - Risk: **low**, but only with the BPF filter enforced. An unfiltered capture would collect traffic from other hosts on the Docker network. Considered borderline and not in the top four.

## Higher-power candidates (should default off / be independently disableable in project settings)

Ranked by how often they appear in real engagements.

1. **`netexec` (`nxc`)** (apt: `netexec`)
   - What it does: successor to CrackMapExec. Password spraying and remote command execution over SMB, WinRM, SSH, MSSQL and LDAP.
   - Wrapper shape: one-shot per protocol. Args: `protocol`, `target`, `username`/`password` (or a hash), optional `command`. Prefer one-shot over a session because the agent should not hold a long-lived privileged shell.
   - Risk: **high**. It performs password spraying and remote command execution on the target, which is a step beyond probing and is the path to privilege escalation and lateral movement.

2. **Impacket scripts** (apt: `impacket-scripts`), for example `secretsdump.py`, `GetUserSPNs.py`, `psexec.py`, `wmiexec.py`
   - What it does: Windows/AD credential extraction (SAM/NTDS dumping, Kerberoasting) and remote execution.
   - Wrapper shape: one structured tool with an allowlisted `script` argument (not arbitrary script names) plus typed args for `target`, credentials and hashes. Kerberoasting-only (`GetUserSPNs.py`) is less dangerous than `secretsdump.py` or `psexec.py`, so consider splitting into two tools.
   - Risk: **high**. Credential dumping and remote execution are direct escalation and pivot primitives.

3. **`responder`** (apt: `responder`)
   - What it does: LLMNR/NBT-NS/mDNS poisoning that captures NTLM hashes from the local network.
   - Wrapper shape: guided session (start, read captured hashes, stop), not one-shot, because it runs continuously.
   - Risk: **high**. It poisons the whole broadcast domain, not only the one authorized target, so it crosses the one-host scope boundary by design. Strongly recommend keeping it off by default and requiring explicit opt-in.

4. **`hashcat` / `john`** (apt: `hashcat`, `john`)
   - What it does: offline cracking of hashes captured or extracted during the run (NTLM, Kerberos TGS, shadow, etc.).
   - Wrapper shape: one-shot. Args: `hash_file` (must be a file created by an earlier tool in the same run), `hash_mode`, `wordlist` (from an allowlist), `max_runtime`. Cap runtime and CPU/GPU usage.
   - Risk: **high**. No target contact, but recovered credentials feed directly into escalation and lateral movement. It is also resource-heavy, which is a separate reason to keep it opt-in.

5. **`chisel` + `proxychains4`** (apt: `chisel`, `proxychains4`)
   - What it does: TCP/SOCKS tunneling to reach internal networks behind the target. Standard pivoting toolkit.
   - Wrapper shape: guided session. Start a reverse tunnel, then route tools through the tunnel. Its only real use is reaching hosts other than the authorized one.
   - Risk: **high**. Pivoting beyond the one authorized host is exactly the capability the one-host scope is meant to prevent. Should be its own independently disableable group.

6. **`commix`** (apt: `commix`)
   - What it does: automated OS command injection detection and exploitation, the command-level sibling of `sqlmap_run`.
   - Wrapper shape: one-shot. Args: `url`, `data`, `parameter`, plus a fixed technique set. Expose only detection by default, with exploitation behind an explicit flag.
   - Risk: **high**. It executes OS commands on the target as an exploitation step, not a probe. Detection-only mode is closer to low risk, which is why it sits at the boundary.

## Considered and not proposed

- `masscan`: redundant with `nmap`, and its speed is a rate-limiting concern on a single target.
- `enum4linux-ng`: overlaps the planned `smb_enum`. Better used as an implementation backend for that tool than as a separate tool.
- `bloodhound-python`: useful once credentials exist, so it depends on `netexec` or `impacket` being accepted first. Defer.
- Wireless tools (`aircrack-ng`, `reaver`): the sandbox has no wireless interface, so they cannot run.
- `hping3`: packet crafting with a real DoS risk and little value on a single web or service target.
