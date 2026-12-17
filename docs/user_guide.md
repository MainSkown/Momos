# Momos User Guide

Momos is a self-hosted, AI-assisted penetration testing platform. You run it
yourself, point it at models served by Ollama (local or remote), define the
scope you're authorized to test, and let an AI agent pentest it from inside
an isolated Kali container — pausing for your approval whenever it wants to
do something that reaches outside the agreed scope.

This guide walks through the dashboard task by task: creating a project,
authorizing it, choosing models, running the agent, reviewing what it found,
reading past runs, and the one opt-in setting that lets the agent act on
footholds it gains inside your network.

Report generation is not covered here — it's planned for a future release
and isn't in the dashboard yet.

## 1. Creating a project and defining its scope

Everything in Momos is organized into **projects**. The project bar at the
top of the dashboard lists your existing projects as tabs, plus a `+` button
that opens the **New Project** dialog.

In that dialog you:

- Name the project.
- Set its **scope**: a host range (a single IP, a CIDR block, or a
  comma-separated list of hosts) and a port range (`1`–`65535` by default).
  The host range is required — you can't create a project without it.
- Pick an **agent model** and a **parsing model** from the recommended lists
  (or expand "Show installed" to pick any other model you already have
  pulled). Both must already be installed locally before you can finish
  creating the project; if a model isn't installed yet, download it from the
  model picker first.

The scope you set here isn't just a label — every target you add to the
project, and later every port-access request the agent makes mid-run, is
checked against it. You can always revisit and tighten or widen this scope
later from the project's own settings (see the next section).

Once the project exists, add **targets** to it from the Overview page's
Targets panel ("Add new target"). Each target gets its own name, IPv4/IPv6
address, port list, run mode and duration — this is the thing you actually
point the agent at when you start a run. You can also discover hosts
automatically inside your scope (see the Authorization section below) rather
than typing them in by hand.

## 2. Acknowledging authorization

Before an agent can run against a project, scanning and attacking real hosts
and ports has to be explicitly authorized by a person — this is the gate
that stops Momos from being pointed at infrastructure nobody agreed to test.

Open it from the project's **Scope & Authorization** card in Project
Settings (or the same dialog reachable from there). It has three parts:

1. **Project Scope** — the same host range / port range editor as project
   creation. Saving a scope here re-validates it; a very large range (more
   than 254 hosts) shows a warning so you notice if you fat-fingered a CIDR
   mask.
2. **Authorization Acknowledgment** — a name ("Acknowledged by") and a free-
   text description of what's being authorized and why. Submitting this is
   what actually unlocks running an agent against the project; the dialog's
   status badge shows **Acknowledged** once it's in place, or **Needs
   re-acknowledgment** if it isn't (or no longer is).
3. **Discover Hosts** — runs a ping sweep across the current scope and lets
   you tick any in-scope host you find to add it as a target directly,
   instead of typing addresses by hand. A host outside the scope shows as
   out of scope and can't be selected.

What happens to your acknowledgment when you change the scope afterward
matters:

- **Widening** the scope (adding hosts or ports that weren't covered before)
  invalidates the existing acknowledgment. You'll see the badge flip back to
  "Needs re-acknowledgment," and you have to submit a fresh acknowledgment
  before you can run an agent again — the new scope has to be authorized on
  its own terms.
- **Narrowing** the scope never invalidates it. Shrinking what you're
  authorized to test is always safe with respect to an acknowledgment that
  already covers the larger range.

## 3. Choosing a pipeline mode and models

Project Settings is where you configure how the agent actually runs,
reachable from the "Project Settings" tab in the tools sidebar. Every change
here autosaves (you'll see "Saving…" / "Saved" in the page header) — there's
no separate Save button.

**Pipeline.** Momos runs projects in Multi Agent mode, which splits the work
across specialized roles instead of one generalist agent: an orchestrator
that directs the run, a scouting agent that enumerates attack vectors, a
pentesting agent that actually tests them, a reporting agent, and (if you
enable foothold pentesting — see section 7) a foothold-scouting and
foothold-pentesting pair that handle anything reached through a recovered
credential.

**Models.** The Models card lets you assign:

- A **base model** and **parsing model** (required for every project — the
  parsing model is what turns raw tool output into structured data).
- Per-role models for the orchestrator, scouting, pentesting, reporting,
  foothold-scouting and foothold-pentesting agents. Leaving a role's model
  blank is intentional — the button tells you so ("Using base model: …") and
  that role simply falls back to the base model at run time rather than
  needing its own pick.
- A **max context window** and, for Multi Agent mode, a **max concurrent
  agents** cap (which may be further capped by your global user setting).
- **Edit prompt** opens the starting-prompt editor for every pipeline role,
  with the placeholders each prompt supports (`{{name}}`, `{{description}}`,
  `{{ipv4}}`, `{{ipv6}}`, `{{ports}}`, plus `{{attack_vector}}` for the
  pentesting prompt, which expands to the vector's name, port and
  description, and the foothold-specific placeholders for the two
  foothold prompts) listed right below the editor.

Every model picker is disabled while a scan is actively running on the
project, and flags in red if a previously-selected model is no longer
installed.

**Connecting to a remote Ollama instead of local.** Open the Settings
dialog (gear icon) → **AI** tab → **Connection** card. It defaults to
**Local**; switch the radio to **Remote** to reveal a remote URL field and
an optional API key field. Click **Test Connection** to confirm Momos can
reach it (it reports latency, or the error, without requiring you to save
first), then **Save**. Saving a working remote connection refreshes the
installed-models list from that remote Ollama server, so the model pickers
throughout the app (project creation, Project Settings, the AI Settings
model browser) immediately reflect what's actually installed there instead
of on your local machine.

## 4. Running an agent and approving interrupts

Each target row on the Overview page's Targets panel has a play button. What
it does depends on the target's **run mode**, set in that target's own
settings dialog:

- **Fixed timer** — runs for a set `HH:MM` duration you configure; Start is
  disabled until a duration is set.
- **Until all vectors checked** — runs until every attack vector has been
  tested, with an optional safety-cap duration as a backstop; Start is
  always enabled in this mode.

Click **Start** (the play icon) to kick off a run. While the Kali container
for the run is being built you'll see a brief loading spinner with the build
stage; once the run is live the button turns into a countdown (or stopwatch,
in "until vectors checked" mode) that you can click to **pause** (a paused
run can be resumed the same way) or press and hold for about three seconds
to **finish** the run outright. While a run is active or paused, that
target's settings and delete buttons are disabled so you can't edit or
remove it out from under the run.

**Approving interrupts.** Whenever the agent wants to do something that
needs a human decision — most commonly, access a port outside the project's
current scope via its `request_port_access` tool — the run pauses and a
dialog pops up titled "Agent wants to run…" showing exactly what it's asking
for (port, protocol and the agent's stated reason for a port-access request;
the raw command for anything else). You approve or deny each request with
Yes/No. In Multi Agent mode, more than one sub-run (e.g. two concurrent
pentesting agents) can be interrupted at once — each gets its own entry in
the dialog and is approved or denied independently. Nothing proceeds on that
sub-run until you respond.

The Overview page also shows you what's happening while a run is live: the
**Attack Vectors** board (vectors organized into Pending / Testing / Tested
Vulnerable / Tested Not Vulnerable / Inconclusive columns; each card shows
the vector's name, and hovering it shows the port and full description),
**Agent Logs** (the live log stream, with a hoverable count of how many
agents are currently active and their context-window usage), and the
**User Console**
(a direct root/momos shell into the same Kali container the agent is using,
if you want to look around yourself).

## 5. Reviewing and editing discovered vulnerabilities

Open the **Vulnerabilities** tab in the tools sidebar to see every
vulnerability found across the whole project, independent of which run
found it. Filter by name, target, the model that found it, or a date range.

Each vulnerability card shows its name, which target and model found it, a
CVSS 4.0 score and severity badge, the CVSS vector string, and the recorded
proof of concept. From a card you can:

- **Edit** — opens a dialog where you can correct the name, the CVSS vector
  string, and the proof-of-concept text. Severity itself isn't directly
  editable; it's derived from the CVSS score and shown read-only (with a
  tooltip giving the underlying score) — to change severity, change the
  vector string the score comes from.
- **Delete** — with a yes/no confirmation.

## 6. Reading run history

The **History** tab lists every past and current test session for the
project, newest first (with a currently running session always pinned to
the top regardless of age). Filter the list by target or by outcome
(running, paused, finished, time expired, failed, aborted). Each card shows
the target name, outcome badge, when it started, and how long it was
actively running; non-running sessions can be deleted.

Click a session to open its detail view, which has three tabs:

- **Attack Vectors** — the same board used on the Overview page, but scoped
  to this one session's results (read-only). Hover a card for its port and
  description.
- **Footholds** — any internal systems the agent reached via a recovered
  credential during this session, each expandable to show the attack
  vectors tested against it.
- **Logs** — the full log stream for this session. Clicking a vector on the
  Attack Vectors tab jumps you straight to the log entries for the run that
  tested or discovered it.

The session header also shows a config snapshot — pipeline mode and, for
multi-agent sessions, the per-role models and concurrency cap that were
actually in effect for that run — plus result counts (how many vectors
ended up in each status, and how many vulnerabilities were recorded).

## 7. Enabling foothold session pentesting

In Project Settings' **Behavior** card, **Allow Foothold Pentesting** is off
by default. Turning it on lets the pipeline run real commands against an
internal system that a pentesting agent reached using a credential it
recovered during the test — in other words, it's what allows the agent to
pivot: not just reporting "I found a credential that gets into this other
host," but actually logging into that host and pentesting it too, through
its own dedicated foothold-scouting and foothold-pentesting agents (and
their own prompts, configurable the same way as the other pipeline roles).

The tradeoff to understand before enabling it: a foothold is, by
definition, a system the agent reaches *through* the target you authorized,
not necessarily one that was itself in your original scope. Allowing the
pipeline to actively run commands there means an agent action can extend
into infrastructure you didn't explicitly scope and acknowledge in section
2 — real commands run on a real internal host, based on credentials the
agent itself found. Only enable this if you're prepared for the test to
genuinely pivot into whatever that credential opens up, not just discover
and report that the path exists.
