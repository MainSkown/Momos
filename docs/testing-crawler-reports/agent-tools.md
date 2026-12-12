# Crawler report: `backend/src/core/agent/agent_tools.py`

Read: all of `/home/mainskown/Pulpit/Coding/Momos/backend/src/core/agent/agent_tools.py` (3830 lines, in full). Cross-checked: `src/services/target_service.py` (IP validation), `src/schemas/target_scheme.py` (plain `str` IP fields) — the unquoted host interpolations below are only safe if every write goes through that service's validation. Not read, but needed to finish some items: `src/core/tool_groups.py`, `src/core/kali_integration/kali_manager.py`/`kali_session.py`, `src/core/agent/roles/tools/*.py`.

Tier key: **PU** = pure unit (no mocks), **MD** = mocked dependency (fake manager/DB/Ollama/patched `_execute_one_shot`), **RIO** = needs real I/O (real Kali container/services).

## Likely bugs or gaps found while reading (a test on each would fail today)

1. **Trailing-newline bypass of all `^...$` validators.** Python's `$` matches before a final `\n`, so `PACKAGE_NAME_PATTERN`, `_SAFE_PORT_SPEC_PATTERN`, `_SAFE_PATH_PATTERN`, `_SAFE_EXTENSIONS_PATTERN`, `_SAFE_EDB_ID_PATTERN` and `_SAFE_FILENAME_PATTERN` all accept `"value\n"`. For `nmap_scan(ports="21\n")` this produces a multi-line `bash -c` string, so the host becomes its own shell line. The right check is `fullmatch` or `\Z`. The code comment on `PACKAGE_NAME_PATTERN` says this is an injection defense, so the gap matters.
2. **`_maybe_inject_nmap_pn`.** It splits only on the first `|`, not on `;` or `&&`, and checks `"-Pn" in tokens` across the whole token list. So `nmap -sV x; nmap -sS y` gets `-Pn` on the first nmap only. A second nmap after `;` gets nothing, and `echo hi && nmap x` gets nothing either. A quoted `|` inside an argument also splits the command wrongly.
3. **`_expand_port_spec` (used by `nmap_scan`'s scope check).** `"1-"` and `"-"` pass `_SAFE_PORT_SPEC_PATTERN`, then `int("")` raises an uncaught `ValueError`. A reversed range such as `"100-1"` expands to an empty set, so the authorized-ports check passes. A range like `"1-99999999"` builds a set of 10^8 ints.
4. **`nmap_scan` with `ports` omitted.** When `target.ports` is set, the scope check runs only if `ports` is given. Omitting it runs nmap's default port set with no authorization check. The `create_request_port_access_tool` docstring says nmap_scan "refuses out-of-scope ports outright", which is not true in this case.
5. **Scope enforcement is uneven.** `hydra_bruteforce(port=...)`, `gobuster_scan(port=...)` and `telnet_probe(port=...)` do no check against `target.ports` and rely only on the nftables allowlist. `telnet_probe` also has no 1-65535 check, unlike `request_port_access`.
6. **`_parse_nmap_output` drops the protocol.** `_proto` is captured and then ignored. A `53/udp` line is stored as key `"53"`, rendered by `_summarize_nmap_entries` as `53/tcp`, and collides with a `53/tcp` entry. The LLM path uses `<n>/tcp` keys, so the two paths are inconsistent.
7. **`_parse_nmap_output` treats `open|filtered` as open** (`startswith("open")`). Whether that belongs in the enumeration table is a product decision, but it is currently implicit.
8. **Hydra credential overwrite.** `hydra_bruteforce` keys `entries` by port. Two successful credentials on the same port (for example anonymous and an admin account) overwrite each other, so only the last one reaches the enumeration table. `port=0` is also falsy and silently falls back to the default port.
9. **Proof-of-testing gate is satisfied by refusals and lookups.** `searchsploit_run` calls `mark_tested()` on its refusal branches (missing path, metasploit-module detection, unknown extension, unparseable args), not only on real execution. `searchsploit_search` and `searchsploit_view` also call `mark_tested()`, so a pure lookup unlocks `report_vulnerability`. `_send_and_condense` deliberately avoids this for bare polls, so the inconsistency is worth a test.
10. **`_resolve_exploit_path` traversal check.** It uses `path.startswith("/usr/share/exploitdb/")`, so `/usr/share/exploitdb/../../../etc/passwd` passes and `cat` then reads `/etc/passwd`. The input comes from searchsploit's own output, so the severity is low, but the advertised defense is weaker than it claims.
11. **`read_local_file` truncation message.** A file of exactly 65536 bytes is reported as "truncated" even though nothing was cut (`>=` check). `_SAFE_PATH_PATTERN` also allows a leading `-` (option injection into `head`/`test`/`ls`) and any `..`, even though the docstring says "absolute path inside the sandbox".
12. **`ftp_command` allowlist bypass.** `quote` is kept as an escape hatch, but `quote USER ...`, `quote PORT ...`, `quote REIN`, `quote QUIT` and `quote EPSV ...` pass the allowlist. That defeats the stated exclusions for login, active-mode PORT and session lifecycle. Whether this is acceptable is a product call.
13. **Passive-mode toggle re-sent after a fallback.** `ftp_command`'s active-fallback branch sets `ftp_passive = False`, and the next `ftp_connect` re-sends `passive`. If the real client is still in passive mode, that toggle flips it back to active, which is exactly what `_send_ftp_passive`'s own docstring warns against. This needs a real ftp client (RIO) to confirm.
14. **`run()` ignores its documented `wait_seconds` bounds.** The docstring says 1-1800, but there is no `Field` constraint or runtime check. `0` and `99999` are both accepted.
15. **Exception escape despite "never breaks the tool" docstrings.** In `_parse_output`, `_verify_claim_against_evidence` and `_maybe_condense`, `_get_project_settings`, `ChatOllama(...)` construction, `with_structured_output`, and `_get_parsing_model_num_ctx` run outside any try. `_get_parsing_model_num_ctx` also indexes `capabilities["context_window"]` and clamps with `min(...)`, which raises if the value is `None` or missing. Only `ainvoke` is guarded. Compare `_suggest_command_fix`, which is covered by the outer broad except in `_maybe_help_with_usage`.
16. **`ssh_check_login` conflates failure modes.** `ok` only means exit code 0. A missing `sshpass` (exit 127) is reported as "Login failed (or a connection error)" with no way to tell it apart from a wrong password.
17. **`_usage_reference_cache` caches `None`.** A transient man/`--help` timeout is cached as `None` for the rest of the run and never retried.
18. **`metasploit_run` ignores `allow_shell`.** Tier-1 tools are always registered. msfconsole's own `irb`/`shell` commands would then give arbitrary command execution in a project with `allow_shell=False`. This needs verification against the Kali msfconsole (RIO).

## Function-by-function test targets

### Shell-escaping and argument helpers

**`_safe_shell_word` / `_safe_join_args`**
- `_safe_join_args("a 'b")` returns `None` (unbalanced quote), so the caller refuses rather than sending a broken command. (PU)
- `_safe_join_args("192.168.0.235 21; rm -rf /")` yields one shell-quoted token per shlex word, so `;` and `rm` become literal argv. (PU)
- `_safe_join_args("$(id)")` is quoted to a literal. (PU)
- Why: this is the injection defense for `searchsploit_run`, `searchsploit_search`, `metasploit_run` and the hydra credentials.

**`PACKAGE_NAME_PATTERN` and `_install_kali_package`**
- `"hydra\n"` must be rejected. It currently matches (finding 1). (PU)
- `"hydra;id"`, `"-y hydra"`, `"../x"`, `"Hydra"` must all be rejected. (PU)
- `_install_kali_package` must run apt as `KALI_USERS.root` and hold `command_lock` for the whole call. A concurrent second call must block until the first finishes. This is a policy test, so it is not tautological. (MD: fake manager with an asyncio.Event)
- Why: this is the only root-level command the agent can reach.

**`_expand_port_spec`**
- `"21,25,53"` gives `{21,25,53}`. `"1-3,5"` gives `{1,2,3,5}`. `"5-1"` must not silently return an empty set (finding 3). `"1-"` and `"-"` must not raise an uncaught `ValueError`. (PU)

**`nmap_scan` scope logic and command construction** (see Tier 1 below).

### Binary and command-line parsing

**`_find_binary_token`**
- `["sudo","-E","nmap","x"]` gives index 2. `["FOO=bar","hydra"]` gives 1. `["timeout","30","nmap"]` gives 2. `["timeout","5m","nmap"]` gives 2. `["sudo"]` gives `None`. `["timeout","--kill-after=5","nmap"]` should skip the flag and the duration, giving 2. (PU)
- Why: `timeout` takes its own positional duration, which the comment says would otherwise be misread as the binary.

**`_extract_binary_name`**
- `"/usr/bin/nmap -sV x"` gives `"nmap"` (basename). `"nmap;id"` gives `None`. `"$(rm -rf /) x"` gives `None`. `"a|b"` takes only the first segment. A quoted-pipe edge case should also be exercised. (PU)
- Why: its output is interpolated into `man {binary}` and `{binary} --help`. The charset regex is the only thing stopping injection there.

**`_is_network_facing`**
- Membership check against the allowlist. `"sqlmap"` and `"dig"` are network-facing. `"searchsploit"` and `"cat"` are not. `"sudo nmap"` is network-facing. (PU)
- Why: this gates whether parsed facts are allowed to enter the enumeration table.

**`_maybe_inject_nmap_pn`**
- `"nmap -sV x"` becomes `"nmap -Pn -sV x"` and returns `True`. `"nmap -Pn x"` is unchanged and returns `False`. `"sudo nmap x"` gets `-Pn` after `nmap`. `"nmap x | grep open"` rewrites only the first segment. `"echo hi | nmap x"` is unchanged. Unbalanced quotes are unchanged. (PU)
- Gap to test (finding 2): `"nmap -sV x; nmap -sS y"`. The second nmap is not rewritten. Expected behaviour should be decided before writing this test.

**`_clean_man_output`**
- `"N\x08NA\x08AM\x08ME"` becomes `"NAME"`. `"\x1b[1mBold\x1b[0m"` becomes `"Bold"`. (PU)

**`_fetch_usage_reference`**
- If `man` returns output containing "No manual entry", it falls through to `--help`, then `-h`. If all three raise `RuntimeError`, the result is `None`. The output is truncated to `USAGE_REFERENCE_MAX_CHARS` (8000). (MD: fake `manager.execute` that records commands)

### Output classification and condensation

**`_cap_raw_output`**
- A string of length exactly `RAW_OUTPUT_MAX_CHARS` (20000) is returned unchanged. At 20001 the result is head 12000 + marker + tail 6000, and the marker reports exactly `len - 18000` omitted characters. (PU)
- Why: boundary off-by-one, and the cap must apply before `_parse_output` as well as after.

**`_looks_like_open_prompt`**
- `"Password: "` and `"Name (host:momos): "` are true. `"Password: \n"` is true (`\s*$`). `"Last login: Mon"` is false. `"momos@host:~$ "` is false. A prompt followed by more text is false. (PU)
- Why: a false positive silently disables condensation for ordinary output; a false negative lets the parser paraphrase a live prompt.

**`_maybe_condense`**
- `raw == NO_OUTPUT_MESSAGE` with `session_command` returns the tool-aware note. Without `session_command` it returns the raw placeholder. `""` returns `""`. An open prompt returns raw. A non-network label returns capped output and never calls the parser. A network label calls `_parse_output`. (MD: patch `_parse_output` and assert call counts)
- Why: this is the single routing point for every tool result.

**`_render_activation_no_output_note`**
- `"nc 10.0.0.1 4444"` and `"/usr/bin/ncat x"` yield the "expected for a raw connection" text. `"python3"` yields the generic "may be a delayed banner" text. (PU)

**`_USAGE_ERROR_PATTERN`**
- True for `"command not found"`, `"Invalid option -x"`, `"unrecognized option"`, `"Usage: nmap"`, `"Try 'nmap --help'"`, `"requires an argument"`. False for `"Connection refused"`, `"No route to host"`, `"Connection timed out"`. The comment says the last three must never trigger it. (PU)

### LLM-backed helpers

**`_parse_output`**
- No parsing model configured returns `raw_output` unchanged and does not construct a `ChatOllama`. (MD)
- `ainvoke` raising returns `raw_output` (the explicit fallback). (MD)
- `facts` is only passed to `on_enumeration` when `_is_network_facing(command)` is true. A `searchsploit` command with facts in its output must not call `on_enumeration`. (MD: fake structured-output chain)
- The username scrub: `momos@host` in `raw_output` is replaced with `<local-shell-account>` in the prompt sent to the model, but the returned `raw_output` path is unchanged. (MD: capture the `HumanMessage` content)
- Empty `result.summary` returns `raw_output`. (MD)
- Gap: `facts[i].port` is not validated against the `<n>/tcp` form. A value like `"ftp"` is stored as an enumeration key. (MD)
- Gap (finding 15): exceptions from `ChatOllama` construction or `_get_project_settings` propagate out of `_parse_output`. Test whether `run()` surfaces them. (MD)

**`_verify_claim_against_evidence`**
- Empty or whitespace `raw_evidence` returns a rejection string that names `claim_label` and says to make a real `run()` call first. This is fail-closed. (PU)
- No parsing model configured returns `None` (fail-open, by design). (MD)
- Verifier raising returns `None` (fail-open, by design). Mark this as a design-sensitive characterization test, not a correctness assertion. (MD)
- `supported=False` returns a string that starts with `CLAIM_REJECTED_MARKER` and includes `reason`. `supported=True` returns `None`. (MD: fake verifier)
- Why: this is the only semantic check on whether a claimed vulnerability has evidence behind it. The fail-open paths matter most.

**`_get_parsing_model_num_ctx`**
- The result is `min(capabilities["context_window"], project_settings.max_context_window or settings.DEFAULT_MAX_CONTEXT_WINDOW)`. A `None` project override falls back to the default. (MD)
- Cache: a second call for the same model does not call `ollama_manager.get_model_capabilities` again. Tests must clear `_parsing_model_capabilities_cache` between cases. (MD)
- A capabilities lookup that raises returns `None` and is not cached. (MD)

**`_suggest_command_fix`**
- Empty `corrected_command` returns `None`. A non-empty one returns `"Suggested corrected command: ..."` with the explanation appended. An exception in `ainvoke` returns `None`. (MD)

### Deterministic output parsers (no LLM)

**`_parse_nmap_output`**
- `"21/tcp open  ftp     vsftpd 2.3.4"` gives `{"21": {"service":"ftp","version":"vsftpd 2.3.4","notes":""}}`. (PU)
- `"22/tcp filtered ssh"` produces no entry, and a following `|` line does not attach to it. (PU)
- `"80/tcp open http"` (no version) gives `version == ""`. `"80/tcp open"` alone (no service token) is skipped by the regex. (PU)
- An NSE block: `"| ftp-anon:\n|_  Anonymous FTP login allowed"` beneath an open port gives `notes` with both lines. A blank line resets `current_port`, so a `|` line after a blank line is dropped. (PU)
- Gap: a non-blank, non-port line (for example `"Service Info: OS: Unix"`) does not reset `current_port`, so a later `|` line attaches to the wrong port. (PU)
- Gap (finding 6): `"53/udp open domain"` must be distinguishable from `53/tcp`. (PU)

**`_summarize_nmap_entries`**
- Ports sorted numerically (`"9"` before `"10"`, not lexically). Header is `"21/tcp ftp vsftpd 2.3.4"`. Notes are indented two spaces under the header. (PU)
- A port with no version gives a header with no trailing space. (PU)
- Gap: the hardcoded `/tcp` suffix (finding 6). (PU)

**`_HYDRA_SUCCESS_LINE`**
- `"[21][ftp] host: 10.0.0.5   login: anonymous   password: "` gives login `"anonymous"` and password `""`. Because the separators are `[ \t]` rather than `\s`, the match does not run into the next line. (PU)
- `"[22][ssh] host: x   login: root   password: a b c"` gives password `"a b c"`. (PU)
- Gap (finding 8): two success lines on the same port collapse to one entry. (PU)

**`_GOBUSTER_LINE`**
- `"/admin (Status: 301) [Size: 315]"` gives path `/admin`, status `301`. `"/x (Status: 200)"` (no size) matches with size absent. `"Error: could not connect"` does not match. (PU)
- A large result set (for example rockyou-scale output) produces an `on_enumeration` notes string with no size cap (see Tier 1). (PU)

**`_SEARCHSPLOIT_PATH_LINE`**
- `"  Path: /usr/share/exploitdb/exploits/x.py"` captures the path. No `Path:` line gives `None`. (PU)

**`_summarize_exploit_source`**
- A header with `# Exploit Title: X` and `# CVE : CVE-2011-2523` produces a `Key: value` display list. A file with no header gives the "no recognizable header found" text with line count and extension. (PU)
- Why: this is the artifact shown to the human. The raw source is returned unchanged in `content` and must not be condensed.

**`_EXPLOIT_HEADER_FIELD`**
- Scanning is limited to the first 20 lines. A `# Date:` line at line 25 must not be captured. (PU)

**`_ftp_data_connection_stalled`**
- `"150 Opening data connection"` alone is true. Adding `"226 Transfer complete"` makes it false. `"1500 bytes"` does not match (`^150[ -]` requires a space or dash). `"426 Connection closed"` counts as done. (PU)

**`_ftp_active_mode_fallback`**
- `"500 Illegal PORT command."` and `"Can't bind for data connection"` are true. Ordinary `"226"` output is false. (PU)

**`_FTP_PASSIVE_CONFIRMED_PATTERN`**
- `"Passive mode on."` matches. `"Passive mode off."` must not match. (PU)
- Why: the confirmation decides whether `ftp_passive` is trusted, and the toggle flips.

### Tier 1 one-shot tools (`create_pentest_tools`)

**`nmap_scan`**
- Command shape: `nmap -Pn -sV [-sC] [-T<n>] [-p <ports>] <host>` in that order. `timing="paranoid"` gives `-T0`. (MD: patch `_execute_one_shot` to capture the command)
- `ports="21\n"` must be rejected (finding 1). `ports="abc"` is rejected by the regex. (MD)
- With `target.ports=[21,80]`, `ports="21,22"` returns an out-of-scope message naming `22`, and no command is executed. (MD)
- `_parse_nmap_output` succeeding fills `on_enumeration`. An empty parse returns the raw output as both content and artifact. (MD)
- Failure path (non-zero or timeout): `mark_tested()` is still called (a real attempt was made), `on_enumeration` is not called. Assert this exactly. (MD)
- Gaps (findings 3, 4): `ports="-"` with target ports set, and `ports` omitted with target ports set. (MD)
- Why: this is the only tool that refuses out-of-scope ports up front, so its scope logic must be right.

**`hydra_bruteforce`**
- Exactly one of `username` / `username_list` and exactly one of `password` / `password_list`. Both given, or neither given, must each be rejected. (MD)
- FTP with all four arguments omitted defaults to `anonymous` with a blank password. (MD)
- `password="$(id)"` produces `-p '$(id)'` in the command. (MD)
- `username_list="/x;rm"` is rejected by `_SAFE_PATH_PATTERN`. `username_list` pointing at a missing file is rejected by the existence check (via `_file_exists_in_container`). (MD)
- The success branch calls `on_enumeration` with one entry per matching port. The "No valid credentials found" branch does not call it. (MD)
- Gaps: findings 5 and 8. Also `port=0` falls back to the default (finding 8). (MD)
- RIO: "No valid credentials found" is also returned when hydra cannot connect, depending on hydra's exit code. That needs a real hydra against a real service to confirm.

**`gobuster_scan`**
- URL is `http://<host>:<port>/` by default, and `https://` when `use_tls=True`. Extensions produce `-x php,txt`. Empty `extensions` produces no `-x`. (MD)
- `extensions="php;id"` is rejected by `_SAFE_EXTENSIONS_PATTERN`. (MD)
- `wordlist=""` falls back to `DEFAULT_GOBUSTER_WORDLIST`. (MD)
- Matches are joined with `"; "` into one `on_enumeration` entry keyed by `str(port)`. (MD)
- Gap (finding 5): `port` is not checked against target ports.
- RIO: a real gobuster run against a real web server, to check the output format parsed by `_GOBUSTER_LINE`. Mocking the output would only test the regex.

**`searchsploit_search`**
- Query is quoted with `_safe_shell_word`. The command is `searchsploit --json '<query>'`. (MD)
- Invalid JSON returns the raw output. Empty `RESULTS_EXPLOIT` returns "No matching exploits found." (MD)
- Gap (finding 9): `mark_tested()` is called on a lookup. Decide whether lookups should count as testing, then assert it.

**`searchsploit_view`**
- Non-digit `edb_id` (for example `"49757;id"`) is rejected before any execution. (MD)
- Returns full source in `content` and the parsed summary in the artifact. (MD)
- Gaps: finding 9 (`mark_tested()` after a failed resolve) and finding 10 (`..` traversal). (MD)

**`_resolve_exploit_path`**
- `"Path: /usr/share/exploitdb/exploits/a.py"` resolves. A path outside the prefix is refused. `"..` traversal inside the prefix" should be refused, and currently is not (finding 10). (MD: patch `_execute_one_shot`)

**`searchsploit_run`**
- Interpreter by extension: `.py` gives `python3`, `.pl` gives `perl`, `.rb` gives `ruby`, `.sh` gives `bash`, `.c` is refused with "Don't know how to run". (MD)
- A `.rb` file whose head contains `msf/core` is refused with the metasploit guidance (`_looks_like_metasploit_module`). (MD)
- `exploit_args="192.168.0.235 21"` produces the tokens `192.168.0.235` and `21` (quoted). `exploit_args` with unbalanced quotes is rejected. (MD)
- Gap (finding 9): refusal branches call `mark_tested()`. Assert the intended behaviour once it is decided.

**`_looks_like_metasploit_module`**
- A head containing `class Metasploit3 < Msf::Exploit::Remote` is true. A standalone Ruby script with only `require 'socket'` is false. A marker that only appears after byte 4000 is not detected (a documented limitation, so test it as a known boundary). (MD)

**`metasploit_run`**
- `commands` is passed as one quoted argument with `; exit -y` appended. A command containing `'` is still a single argv word. (MD: capture command)
- Gap (finding 18): verify whether msfconsole `irb`/`shell` gives arbitrary execution despite `allow_shell=False`. (RIO)

### File tools (`create_file_tools`)

**`write_local_file`**
- Content over 65536 bytes is rejected by byte count (the test should use multibyte characters so bytes differ from characters). (PU, via the tool with `_execute_one_shot` patched)
- The shell command contains only base64 and quoted paths: content `"$(rm -rf /)"` must not appear raw in the command. (MD)
- `filename="../x"` and `filename="a/b"` are rejected. `filename=None` produces a path that is only the uuid prefix. (MD)
- Returned path format: `/tmp/momos-files/<12 hex>-<filename>`. Tests should match the pattern, since the uuid is random. (MD)
- RIO: content at exactly 65536 bytes produces base64 about 87 KB in a single argv string. This should be verified against the real exec path and `MAX_ARG_STRLEN`. (RIO)

**`read_local_file`**
- A file of exactly 65536 bytes must not be reported as truncated (finding 11). (MD)
- A path with leading `-` must be rejected (finding 11). Relative paths and `..` are currently accepted (design question). (MD)
- A missing path returns "does not exist" without calling `head`. (MD)

**`list_local_files`**
- Default directory is `/tmp/momos-files`. A directory with `..` passes the regex (design question). (MD)

### Tier 2 guided session tools (`create_guided_session_tools`)

**`_ensure_ftp_session`**
- An existing open session with the same name is switched to, not reopened (`freshly_opened=False`). A closed session of the same name is replaced (`freshly_opened=True`). No session at all opens one. (MD: fake `KaliManger` with `list_sessions`/`open_session`/`switch_session`)

**`_send_ftp_passive`**
- Sends the literal `"passive"` and passes `SESSION_OPEN_READ_SECONDS`. It must only ever be called on a freshly opened session (test the call site in `ftp_connect`, not the helper). (MD)

**`ftp_connect`**
- Newline in `username` or `password` is rejected before any session work (PU, since this check happens before I/O).
- Passive toggle output without "Passive mode on" leaves `ftp_passive=False` and adds the "could not be confirmed" warning to the prefix. (MD: scripted session outputs)
- Session already logged in and alive (`pwd` returns something without "Not connected.") returns "Already connected" and does not send `user`. (MD)
- Session logged in but dead (`pwd` returns "Not connected.") falls through to re-login. (MD)
- Login outcome from the reply code: `230` gives "Login successful.", `530` or `500`-series gives "Login failed.", anything else gives "unclear". Line-anchored, so an IP like `192.168.0.235` in the banner does not produce a 235 match. Test this with a banner containing `235`. (MD)
- "Not connected." on the first `user` triggers close, reopen, re-passive, retry, and returns the "service may be down" message if it persists. (MD)
- The password is only sent if `FTP_SESSION_NAME` is still current (promotion guard). (MD)
- Gap (finding 13): re-toggle of passive after an active-fallback flag reset. (RIO)

**`ftp_command`**
- Newline in `command` is rejected before any I/O. (PU)
- An empty command and a whitespace-only command are rejected with the "not an accepted ftp command" message. (PU)
- Case: `"LS -la"` is accepted (lowercased first word). `"ls;rm"` is rejected because the first word is `"ls;rm"`. (PU)
- Policy test: `_FTP_ALLOWED_COMMANDS` must not contain `"passive"`, `"user"`, `"open"`, `"close"`, `"bye"`, `"sendport"`, `"epsv4"`, `"$"`, `"macdef"`, `"nmap"`, `"!"`. This is a regression guard for each documented exclusion, so it is not tautological. (PU)
- Gap (finding 12): `quote USER x`, `quote PORT ...` pass the allowlist. (PU)
- Active-mode fallback sets `ftp_passive=False` and prepends the re-connect note. Stalled data connection (`150` with no `226`) prepends the "NOT confirmation of an empty result" note. (MD)

**`ssh_check_login`**
- Exit 0 gives "Login successful". A non-zero exit gives "Login failed". A `sshpass` missing (exit 127) is reported as login failed, which is finding 16. (MD)
- Password is `shlex.quote`d. (MD: capture command)

**`ssh_run`**
- Command is `shlex.quote`d as one remote argument and suffixed with `; true`. (MD)
- Output is condensed with label `"ssh <command>"` (network-facing). A `cat` of a file containing port-like numbers can therefore reach the enumeration path. Test whether that is intended. (MD)

**`telnet_probe`**
- Command is `bash -c 'echo | timeout 3 telnet <host> <port> || true'`. Port `0` and `70000` are accepted (finding 5). A host containing `'` would break out of the single quotes, which is only safe if `target_service` validation holds (see the validator note above). (MD, plus RIO for a real telnet banner)

### Proof-of-testing and claim gates

**`_require_tested`** (PU)
- Mode not `"exploiting"` returns the `start_attack_vector` message, checked before `has_tested`. Mode `"exploiting"` with `has_tested` False returns the "haven't actually run anything" message. Both true returns `None`. The order of checks matters and should be asserted.

**`report_vulnerability`**
- Gate failure returns before any verification or DB call. (MD)
- With `verify_evidence=True` and a rejection, `_save_vulnerability` is not called and `clear_tested` is not called. (MD)
- With `verify_evidence=False` (reporting role), `get_last_raw_output` is not consulted. (MD)
- Bad `cvss4_vector` (for example a v3.x `S:U` metric) returns the message containing `CVSS4_METRIC_REFERENCE`. (PU via `VulnerabilityBase`)
- `CVSS4_EXAMPLE_VECTOR` must itself validate. If it does not, the error message is lying. (PU)
- Success calls `clear_tested` after save, then `on_reported`, and returns severity text. Test that a failed save does not call `clear_tested`. (MD)
- The tool has no score parameter, so score must come from the vector. Assert that the saved `cvss4_score` equals the value derived from the vector. (MD)

**`log_attack_attempt`**
- Outcome normalisation: `"  VULNERABLE "` is accepted and stored as `"vulnerable"`. `"Vulnerable."` is rejected. (PU, with gate mocked)
- `"vulnerable"` with verifier rejection returns the rejection without calling `on_attempt` or `clear_tested`, so proof-of-testing is preserved. (MD)
- `"not_vulnerable"` and `"inconclusive"` skip verification and still call `clear_tested`. (MD)
- Only the `vector` string is verified, not `target` or `notes`. Test this as a known scope of the check. (MD)

**`finish_task`**
- With `unresolved > 0` it returns the "Cannot finish yet" message and does not call `on_finish`. With 0 it calls `on_finish(summary)`. (MD, pure with callbacks)

### Terminal tools (`create_terminal_tools`)

**`_resolve_current_session`**
- `has_current_session` False opens `DEFAULT_SESSION_NAME` and calls `on_session_change`. Returns `was_replaced=True`. (MD)
- `open_session` raising `KaliSessionError` propagates. (MD)

**`_send_and_condense`**
- `KaliSessionError` from `run_in_current_session` returns `(str(e), None)` and does not call `mark_tested` or `on_raw_output`. (MD)
- `input=None` (bare poll) does not call `mark_tested`. `input="x"` does. (MD)
- `confusion_streak >= 2` triggers `promote_stuck_session`, then `on_session_change(default)` and `on_prompt_state_change(True)`. A streak of 1 does not promote. (MD)
- `session_was_replaced=True` prefixes the "previous session was gone" message. A promoted name prefixes the "split off as a separate session" message. (MD)
- `classify_as` is `input` if given, otherwise the session's command. (MD)

**`run`**
- `nmap` injection gate: applied only when `command == "/bin/bash"` and `at_shell_prompt` is true. Inside ftp or msfconsole, `input` is not rewritten. (MD: patch `_maybe_inject_nmap_pn` and assert call or no call)
- Usage-help lookup runs only when `input` is not `None`. (MD)
- Prepended notes appear in order: nmap note, then session-replaced note, then promotion note. (MD)
- Gap (finding 14): `wait_seconds` bounds. (MD)

**`_maybe_help_with_usage`**
- No usage-error pattern in raw output: no `man` call. (MD: fake manager that records calls)
- Current session not at shell prompt (ftp, msfconsole): no `man` call. (MD)
- Cache is keyed per binary across calls (second call does not re-fetch). `None` is cached (finding 17). (MD)
- Exceptions inside are swallowed and return `None`. (MD)

**`new_session`**
- Opens the session, runs an initial read, calls `mark_tested` and `on_session_change`. `KaliSessionError` from `open_session` returns the error with no mark. (MD)
- Initial output goes through `_maybe_condense` with `session_command=command`, so an empty result gets the tool-aware note. (MD)

**`switch_session` / `list_sessions` / `close_session` / `interrupt_session`**
- `switch_session` to a missing name returns the error text with the "list_sessions" hint. (MD)
- `list_sessions` with none open returns "No open sessions.", and marks only the current session `(current)`. (MD)
- `close_session` on a missing name returns the "nothing to close" text and does not call `on_session_change`. (MD)
- `interrupt_session` routes the raw output through `_maybe_condense` with label `"(sending Ctrl-C)"`, which is not network-facing, so no parser call. (MD)

### Scope and authorization (`request_port_access`)

- Out-of-range port (0 or 65536) is rejected before any DB call. (PU)
- `target.ports` empty returns the "no port restriction" message. A port already in `target.ports` returns "already authorized". (MD: patch `_get_target_info`)
- Success: `update_target` is called before `prepare_nftables`. `on_ports_changed` is called with the sorted union. Returned message contains `reason`. (MD)
- `prepare_nftables` raising: `update_target` has already run, the message warns that DB and firewall may be out of sync, and `on_ports_changed` is NOT called. (MD)
- `update_target` raising is not caught here, so the exception escapes the tool. Test whether that is intended, since the other paths return strings. (MD)
- Re-check under the lock: two concurrent calls for the same port result in one update. (MD: two tasks with a real asyncio lock)

### Builders (`build_*`)

**`build_agent_tools`**
- `allow_shell=False` removes `run`, `new_session`, `switch_session`, `list_sessions`, `close_session`, `interrupt_session`. Keep `metasploit_run` in mind (finding 18). (MD or PU, since factories do no I/O at construction)
- `allow_install_packages=False` removes `install_kali_package`. (PU)
- Always present regardless of config: `request_port_access`, `write_local_file`, `read_local_file`, `list_local_files`, `report_vulnerability`, `log_attack_attempt`, `finish_task`, `propose_attack_vector`, `start_attack_vector`, `report_outcome`. Assert the exact name set. (PU)
- `enabled_tools` filtering removes grouped tools but never `nmap_scan`, `searchsploit_search`, `searchsploit_view`. This depends on `tool_groups.ALL_GROUPED_TOOL_NAMES`, which is outside this file, so this test needs that file read first. (PU)

**`build_scouting_agent_tools`**
- Pentest-only tools (`hydra_bruteforce`, `searchsploit_run`, `metasploit_run`, all ftp/ssh/telnet tools) are absent. `nmap_scan`, `gobuster_scan` and lookup tools are present, subject to `ALLOWED_PENTEST_TOOL_NAMES`. (PU)
- Exact name set: scouting has `propose_attack_vector` and `finish_scouting`, not `report_vulnerability`. (PU)

**`build_pentesting_agent_tools`**
- `nmap_scan` is absent (scouting only). All ftp/ssh/telnet guided tools are present. Exactly one terminal action, `report_outcome`. (PU)

**`build_reporting_agent_tools`**
- Exactly one tool, `report_vulnerability`, with `verify_evidence=False`. Calling it with `get_last_raw_output` returning `None` must not produce the "No recent real tool output" message. (MD)

**`build_orchestrator_agent_tools`**
- Exactly three tools: `run_scouting`, `dispatch_pentest_batch`, `request_report`. No target-touching tool. (PU)

## Testability blockers

1. **Tool functions are closures inside factories.** `nmap_scan`, `hydra_bruteforce`, `ftp_connect`, `run`, `report_vulnerability` and the others are defined inside `create_pentest_tools`, `create_guided_session_tools`, `create_terminal_tools`, `create_file_tools` and `create_vulnerability_tool`. They can only be reached through `.coroutine` or `.ainvoke`. Module-level extraction with explicit dependencies would make them directly testable.
2. **Hard-wired `ChatOllama` construction** in three places (`_suggest_command_fix`, `_parse_output`, `_verify_claim_against_evidence`), using `settings.ollama_url` directly. There is no factory or injection seam. Tests must patch the module attribute `agent_tools.ChatOllama`, and the structured-output chain must be faked as well.
3. **Global singletons used inside every tool:** `kali_registry.get_manager(project_id)` and `db_manager.*` (through `run_in_executor`). Tests must patch the module attributes. There is no per-call injection.
4. **Module-level mutable cache** `_parsing_model_capabilities_cache` is process-wide. It leaks between tests unless cleared explicitly.
5. **Random identifiers.** `write_local_file` uses `uuid.uuid4()` with no injection point, so tests must match the path shape rather than an exact value.
6. **Hard-coded paths and ports:** `LOCAL_FILES_DIR = "/tmp/momos-files"`, `DEFAULT_GOBUSTER_WORDLIST`, `SEARCHSPLOIT_EXPLOITDB_PREFIX`, `_HYDRA_DEFAULT_PORTS`. Constants are patchable but not parameterised.
7. **Real wall-clock waits** live in the session layer, not in this file: `SESSION_OPEN_READ_SECONDS` (3s), `FTP_COMMAND_READ_SECONDS` (20s), `run()`'s default 8s. The waits are passed through as arguments, but the actual sleeping happens in `kali_manager`. Testing the session-level waits honestly needs either a fake session clock or a real container.
8. **`print()` for failures** (`_parse_output`, `_verify_claim_against_evidence`, `_suggest_command_fix`, `_maybe_help_with_usage`). Tests can assert via `capsys`, but there is no logger to inject or silence.
9. **Eager module-level imports** of `langchain_ollama.ChatOllama`, `src.core` singletons (`db_manager`, `ollama_manager`, `settings`, `tool_groups`) and `kali_registry`. Importing the module pulls in these singletons. Their import-time side effects are outside this file and need checking.
10. **Lazy imports of `.roles.tools.*` inside the builder functions** are a deliberate cycle-breaker but make it harder to mock those modules before the builder runs.
11. **Positive note:** all shell I/O from Tier-1 and file tools funnels through `_execute_one_shot` and `_file_exists_in_container`, and all session I/O through `_send_and_condense`. Those two seams are good places to patch. No I/O happens at factory construction time.
